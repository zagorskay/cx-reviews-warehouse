"""Конвейер: файл отзывов -> stg -> очистка -> NLP -> dwh.

Запуск:  python -m src.etl.run data/raw/reviews.csv
Столбцы файла: source;venue;date;rating;text;owner_reply  (CSV с ';' или XLSX)
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

from psycopg2.extras import execute_values

from src.config import CONFIDENCE_THRESHOLD, SENTIMENT_BACKEND, get_conn
from src.etl import clean
from src.nlp.aspects import AspectDetector, split_sentences
from src.nlp.priority import choose_priority, load_rules
from src.nlp.sentiment import NEG, NEU, POS, get_backend

COLUMNS = ["source", "venue", "date", "rating", "text", "owner_reply"]
LABELS = {0: "не определена", POS: "положительная", NEU: "нейтральная", NEG: "отрицательная"}


def read_rows(path: Path) -> list[dict]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True, data_only=True).active
        it = ws.iter_rows(values_only=True)
        header = [str(h).strip().lower() if h else "" for h in next(it)]
        return [{h: ("" if v is None else str(v)) for h, v in zip(header, row)} for row in it]
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip().lower(): (v or "") for k, v in r.items()} for r in csv.DictReader(f, delimiter=";")]


def aggregate(results):
    """Итог по аспекту из результатов предложений: среднее score, порог +-0,25."""
    if len(results) == 1:
        r = results[0]
        return r.key, r.score, r.confidence
    score = sum(r.score for r in results) / len(results)
    conf = sum(r.confidence for r in results) / len(results)
    return (POS if score > 0.25 else NEG if score < -0.25 else NEU), round(score, 3), round(conf, 3)


def run(path: str) -> None:
    path = Path(path)
    rows = read_rows(path)
    conn = get_conn("loader")
    cur = conn.cursor()
    try:
        # --- журнал загрузки и сырой слой ---
        cur.execute("INSERT INTO dwh.load_log(source_name, file_name, rows_total) VALUES (%s,%s,%s) RETURNING load_id",
                    ("file", path.name, len(rows)))
        load_id = cur.fetchone()[0]
        raw_ids = execute_values(cur, """INSERT INTO stg.review_raw(load_id, source_name, venue_name, review_date,
                                         rating, review_text, owner_reply) VALUES %s RETURNING raw_id""",
                                 [(load_id, r.get("source"), r.get("venue"), r.get("date"), r.get("rating"),
                                   r.get("text"), r.get("owner_reply")) for r in rows], fetch=True)
        raw_ids = [x[0] for x in raw_ids]

        def dq(raw_id, rule, details=""):
            cur.execute("INSERT INTO dwh.dq_log(load_id, raw_id, rule_name, details) VALUES (%s,%s,%s,%s)",
                        (load_id, raw_id, rule, details))

        # --- очистка и дедупликация ---
        cur.execute("SELECT review_hash FROM stg.review_clean")
        seen = {h.strip() for (h,) in cur.fetchall()}
        accepted = []
        for raw_id, r in zip(raw_ids, rows):
            text = clean.anonymize(clean.normalize_text(r.get("text", "")))
            d = clean.parse_date(r.get("date", ""))
            source, venue = clean.normalize_text(r.get("source", "")), clean.normalize_text(r.get("venue", ""))
            if not text:
                dq(raw_id, "empty_text"); continue
            if d is None:
                dq(raw_id, "bad_date", r.get("date", "")); continue
            if not venue:
                dq(raw_id, "empty_venue"); continue
            rating = clean.parse_rating(r.get("rating", ""))
            if rating is None:
                dq(raw_id, "bad_rating", f"оценка не распознана: {r.get('rating', '')!r} (загружено без оценки)")
            h = clean.review_hash(source, venue, d, text)
            if h in seen:
                dq(raw_id, "duplicate"); continue
            seen.add(h)
            reply = clean.normalize_text(r.get("owner_reply", ""))
            accepted.append(dict(raw_id=raw_id, hash=h, source=source or "не определено", venue=venue, date=d,
                                 rating=rating, text=text, reply=reply or None))
        for a in accepted:
            cur.execute("""INSERT INTO stg.review_clean(raw_id, review_hash, source_name, venue_name, review_date,
                           rating, review_text, owner_reply, has_owner_reply)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING clean_id""",
                        (a["raw_id"], a["hash"], a["source"], a["venue"], a["date"], a["rating"], a["text"],
                         a["reply"], a["reply"] is not None))
            a["clean_id"] = cur.fetchone()[0]

        # --- справочники ---
        cur.execute("SELECT lower(name), source_key FROM dwh.dim_source")
        sources = dict(cur.fetchall())
        cur.execute("SELECT name, venue_key FROM dwh.dim_venue WHERE is_current AND venue_id > 0")
        venues = dict(cur.fetchall())
        cur.execute("SELECT date_key FROM dwh.dim_date")
        date_keys = {k for (k,) in cur.fetchall()}
        cur.execute("SELECT aspect_key, priority_base, stage_key FROM dwh.dim_aspect")
        aspects = {k: (p, s) for k, p, s in cur.fetchall()}
        cur.execute("SELECT keyword, aspect_key FROM dwh.dir_aspect_keyword")
        detector = AspectDetector(dict(cur.fetchall()))
        rules = load_rules(cur)

        backend = get_backend(SENTIMENT_BACKEND)
        cur.execute("""INSERT INTO dwh.dim_model(name, version) VALUES (%s,%s)
                       ON CONFLICT (name, version) DO UPDATE SET name = EXCLUDED.name RETURNING model_key""",
                    (backend.name, backend.version))
        model_key = cur.fetchone()[0]

        # --- NLP: аспекты по предложениям, тональность пакетом ---
        jobs = []                      # (индекс отзыва, аспекты или None для всего текста, текст)
        for i, a in enumerate(accepted):
            jobs.append((i, None, a["text"]))
            for s in split_sentences(a["text"]):
                for asp in detector.detect(s):
                    jobs.append((i, asp, s))
        preds = backend.predict([j[2] for j in jobs]) if jobs else []
        whole, per_aspect = {}, defaultdict(lambda: defaultdict(list))
        for (i, asp, _), p in zip(jobs, preds):
            if asp is None:
                whole[i] = p
            else:
                per_aspect[i][asp].append(p)

        # --- загрузка в dwh ---
        n_check = n_handling = 0
        for i, a in enumerate(accepted):
            vkey = venues.get(a["venue"])
            if vkey is None:
                cur.execute("SELECT coalesce(max(venue_id),0)+1 FROM dwh.dim_venue")
                cur.execute("INSERT INTO dwh.dim_venue(venue_id, name) VALUES (%s,%s) RETURNING venue_key",
                            (cur.fetchone()[0], a["venue"]))
                vkey = venues[a["venue"]] = cur.fetchone()[0]
                dq(a["raw_id"], "venue_created", a["venue"])
            skey = sources.get(a["source"].lower(), 0)
            if skey == 0:
                dq(a["raw_id"], "unknown_source", a["source"])
            dkey = int(a["date"].strftime("%Y%m%d"))
            dkey = dkey if dkey in date_keys else 0

            w = whole[i]
            w_key = w.key if w.confidence >= CONFIDENCE_THRESHOLD else 0

            facts = []                 # строки fact_aspect_sentiment
            if per_aspect[i]:
                for asp, res in per_aspect[i].items():
                    k, sc, cf = aggregate(res)
                    k = k if cf >= CONFIDENCE_THRESHOLD else 0
                    facts.append((asp, k, sc, cf, len(res)))
            else:
                facts.append((0, w_key, w.score, w.confidence, 1))

            prios = [choose_priority(rules, k, aspects[asp][0], a["rating"]) for asp, k, *_ in facts]
            prio = max(prios)
            main = max((f[0] for f in facts), key=lambda x: aspects[x][0])
            stage = aspects[main][1] if main else 0

            cur.execute("""INSERT INTO dwh.fact_review(review_hash, clean_id, date_key, venue_key, source_key,
                           stage_key, sentiment_key, priority_key, model_key, rating, sentiment_score, confidence,
                           text_length, has_owner_reply, review_text)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING review_id""",
                        (a["hash"], a["clean_id"], dkey, vkey, skey, stage, w_key, prio, model_key, a["rating"],
                         w.score, w.confidence, len(a["text"]), a["reply"] is not None, a["text"]))
            rid = cur.fetchone()[0]

            for (asp, k, sc, cf, cnt), p in zip(facts, prios):
                cur.execute("""INSERT INTO dwh.fact_aspect_sentiment(review_id, date_key, venue_key, source_key,
                               aspect_key, stage_key, sentiment_key, priority_key, model_key, sentiment_score,
                               confidence, mention_count) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                               RETURNING aspect_fact_id""",
                            (rid, dkey, vkey, skey, asp, aspects[asp][1], k, p, model_key, sc, cf, cnt))
                fid = cur.fetchone()[0]
                if k == 0:             # низкая уверенность -> на ручную проверку
                    best = max(per_aspect[i][asp], key=lambda r: r.confidence) if asp in per_aspect[i] else w
                    cur.execute("""INSERT INTO dwh.review_check(review_id, aspect_fact_id, model_label)
                                   VALUES (%s,%s,%s)""", (rid, fid, LABELS[best.key]))
                    n_check += 1
            if prio >= 2:              # обычный и выше -> очередь обработки
                cur.execute("INSERT INTO dwh.review_handling(review_id) VALUES (%s)", (rid,))
                n_handling += 1

        cur.execute("UPDATE dwh.load_log SET rows_accepted=%s, rows_rejected=%s WHERE load_id=%s",
                    (len(accepted), len(rows) - len(accepted), load_id))
        conn.commit()
        print(f"Загрузка {load_id}: принято {len(accepted)} из {len(rows)}, отклонено {len(rows) - len(accepted)}; "
              f"на ручную проверку {n_check}; в очередь обработки {n_handling}. Модель: {backend.name}.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Использование: python -m src.etl.run <файл.csv|файл.xlsx>")
    run(sys.argv[1])
