"""Загрузка ручной разметки в dwh.review_check: python -m scripts.import_labels [файл]
В столбце human_label допустимы: положительная / нейтральная / отрицательная (или п / н / о)."""
import csv
import sys
from pathlib import Path

from src.config import ROOT, get_conn

LABELS = {"положительная": "положительная", "п": "положительная", "нейтральная": "нейтральная", "н": "нейтральная",
          "отрицательная": "отрицательная", "о": "отрицательная"}
SK = {1: "положительная", 2: "нейтральная", 3: "отрицательная", 0: "не определена"}

path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "labeled" / "to_label.csv"
conn = get_conn("loader")
cur = conn.cursor()
cur.execute("SELECT review_id, sentiment_key FROM dwh.fact_review")
model = {rid: SK[k] for rid, k in cur.fetchall()}
done = bad = 0
with open(path, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f, delimiter=";"):
        raw = (r.get("human_label") or "").strip().lower()
        if not raw:
            continue
        rid = int(r["review_id"])
        if raw not in LABELS or rid not in model:
            print(f"Пропущена строка review_id={r['review_id']}: метка {raw!r}")
            bad += 1
            continue
        cur.execute("DELETE FROM dwh.review_check WHERE review_id=%s AND aspect_fact_id IS NULL", (rid,))
        cur.execute("""INSERT INTO dwh.review_check(review_id, aspect_fact_id, model_label, human_label, checked_by, checked_at)
                       VALUES (%s, NULL, %s, %s, 'автор', now())""", (rid, model[rid], LABELS[raw]))
        done += 1
conn.commit()
print(f"Загружено меток: {done}, пропущено: {bad}")
