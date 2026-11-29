"""Дашборд и админ-интерфейс хранилища отзывов.

Запуск из корня проекта:  streamlit run app/dashboard.py

Разделы:
  1. Дашборд            - динамика тональности, тепловая карта «аспект x заведение», очередь негатива
                          (читает витрины схемы mart от имени роли cx_reader);
  2. Загрузка файла     - приём CSV/XLSX и запуск конвейера ETL + NLP;
  3. Справочник аспектов - ключевые слова и базовые приоритеты аспектов;
  4. Ручная проверка    - отзывы, у которых модель не уверена в тональности.
Разделы 2-4 пишут в хранилище от имени роли cx_loader.
"""
import contextlib
import io
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # чтобы работал импорт src.*

import altair as alt
import pandas as pd
import streamlit as st

from src.config import get_conn

st.set_page_config(page_title="Клиентский опыт: отзывы", layout="wide")

LABELS = ["положительная", "нейтральная", "отрицательная"]
LABEL_KEY = {"положительная": 1, "нейтральная": 2, "отрицательная": 3}
LABEL_COLORS = ["#2e7d32", "#9e9e9e", "#c62828"]


# ---------------------------------------------------------------- доступ к БД
def connect(role: str):
    """Для чтения витрин пробуем cx_reader; если роль не настроена, работаем от cx_loader."""
    if role == "reader":
        try:
            return get_conn("reader")
        except Exception:
            st.session_state["reader_failed"] = True
    return get_conn("loader")


def query(sql: str, params=None, role: str = "reader") -> pd.DataFrame:
    conn = connect(role)
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    finally:
        conn.close()
    df = pd.DataFrame(rows, columns=cols)
    for c in df.columns:                       # numeric из PostgreSQL приходит как Decimal
        if df[c].map(lambda x: isinstance(x, Decimal)).any():
            df[c] = df[c].astype(float)
    return df


def execute(statements: list[tuple[str, tuple]]) -> None:
    """Выполняет несколько запросов записи в одной транзакции от имени cx_loader."""
    conn = get_conn("loader")
    try:
        cur = conn.cursor()
        for sql, params in statements:
            cur.execute(sql, params)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    st.cache_data.clear()


@st.cache_data(ttl=60)
def load_monthly() -> pd.DataFrame:
    return query("SELECT * FROM mart.v_review_monthly ORDER BY month_start")


@st.cache_data(ttl=60)
def load_heatmap() -> pd.DataFrame:
    return query("SELECT * FROM mart.v_aspect_heatmap")


@st.cache_data(ttl=60)
def load_queue() -> pd.DataFrame:
    return query("SELECT * FROM mart.v_negative_queue")


# ---------------------------------------------------------------- 1. дашборд
def add_period(df: pd.DataFrame, grain: str) -> pd.DataFrame:
    d = pd.to_datetime(df["month_start"])
    if grain == "Месяц":
        p = d.dt.strftime("%Y-%m")
    elif grain == "Квартал":
        p = d.dt.year.astype(str) + "-Q" + d.dt.quarter.astype(str)
    else:
        p = d.dt.year.astype(str)
    return df.assign(period=p)


def page_dashboard():
    st.title("Аналитика отзывов клиентов")
    monthly, heat, queue = load_monthly(), load_heatmap(), load_queue()
    if monthly.empty:
        st.info("В хранилище пока нет отзывов. Загрузите файл в разделе «Загрузка файла».")
        return

    venues = sorted(monthly["venue_name"].unique())
    chosen = st.sidebar.multiselect("Заведения", venues, default=venues)
    if not chosen:
        st.warning("Выберите хотя бы одно заведение.")
        return
    m = monthly[monthly["venue_name"].isin(chosen)]
    h = heat[heat["venue_name"].isin(chosen)]
    q = queue[queue["venue_name"].isin(chosen)]

    # --- показатели ---
    total = int(m["reviews_cnt"].sum())
    pos, neu, neg = (int(m[c].sum()) for c in ("positive_cnt", "neutral_cnt", "negative_cnt"))
    rated = m.dropna(subset=["avg_rating"])
    avg_rating = (rated["avg_rating"] * rated["reviews_cnt"]).sum() / rated["reviews_cnt"].sum() if len(rated) else None
    index = (pos - neg) / (pos + neu + neg) if (pos + neu + neg) else None
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Отзывов", total)
    c2.metric("Средняя оценка", f"{avg_rating:.2f}".replace(".", ",") if avg_rating else "–")
    c3.metric("Индекс тональности", f"{index:.2f}".replace(".", ",") if index is not None else "–",
              help="(положительные − отрицательные) / все отзывы с определённой тональностью; от −1 до +1")
    c4.metric("Негативных в работе", len(q))

    # --- динамика ---
    st.subheader("Динамика тональности")
    col_a, col_b = st.columns([1, 1])
    grain = col_a.radio("Период", ["Месяц", "Квартал", "Год"], index=1, horizontal=True)
    by_venue = col_b.checkbox("Показывать заведения отдельно", value=False)

    d = add_period(m, grain)
    keys = ["period", "venue_name"] if by_venue else ["period"]
    agg = d.groupby(keys, as_index=False)[["reviews_cnt", "positive_cnt", "neutral_cnt", "negative_cnt"]].sum()
    den = agg[["positive_cnt", "neutral_cnt", "negative_cnt"]].sum(axis=1).replace(0, float("nan"))
    agg["sent_index"] = ((agg["positive_cnt"] - agg["negative_cnt"]) / den).round(3)
    agg = agg.sort_values("period")

    tab_idx, tab_cnt = st.tabs(["Индекс тональности", "Число отзывов"])
    with tab_idx:
        enc = dict(
            x=alt.X("period:N", title=None),
            y=alt.Y("sent_index:Q", title="Индекс тональности", scale=alt.Scale(domain=[-1, 1])),
            tooltip=[alt.Tooltip("period:N", title="Период"),
                     alt.Tooltip("sent_index:Q", title="Индекс"),
                     alt.Tooltip("reviews_cnt:Q", title="Отзывов")],
        )
        if by_venue:
            enc["color"] = alt.Color("venue_name:N", title="Заведение")
        line = alt.Chart(agg).mark_line(point=True).encode(**enc)
        zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[4, 4], color="gray").encode(y="y:Q")
        st.altair_chart(zero + line)
        st.caption("Значения по периодам с малым числом отзывов нестабильны: ориентируйтесь на подсказку с числом отзывов.")
    with tab_cnt:
        counts = (d.groupby("period", as_index=False)[["positive_cnt", "neutral_cnt", "negative_cnt"]].sum()
                  .rename(columns={"positive_cnt": "положительная", "neutral_cnt": "нейтральная",
                                   "negative_cnt": "отрицательная"})
                  .melt("period", var_name="Тональность", value_name="Отзывов"))
        bars = alt.Chart(counts).mark_bar().encode(
            x=alt.X("period:N", title=None), y=alt.Y("Отзывов:Q"),
            color=alt.Color("Тональность:N", scale=alt.Scale(domain=LABELS, range=LABEL_COLORS)),
            tooltip=["period", "Тональность", "Отзывов"])
        st.altair_chart(bars)

    # --- тепловая карта ---
    st.subheader("Тепловая карта: аспект × заведение")
    if h.empty:
        st.info("Аспекты пока не найдены ни в одном отзыве.")
    else:
        rect = alt.Chart(h).mark_rect().encode(
            x=alt.X("venue_name:N", title=None), y=alt.Y("aspect_name:N", title=None),
            color=alt.Color("negative_share:Q", title="Доля отрицательных",
                            scale=alt.Scale(domain=[0, 1], scheme="orangered")),
            tooltip=[alt.Tooltip("venue_name:N", title="Заведение"), alt.Tooltip("aspect_name:N", title="Аспект"),
                     alt.Tooltip("mentions:Q", title="Упоминаний"),
                     alt.Tooltip("negative_cnt:Q", title="Отрицательных"),
                     alt.Tooltip("negative_share:Q", title="Доля отрицательных")])
        text = alt.Chart(h).mark_text().encode(
            x="venue_name:N", y="aspect_name:N", text="mentions:Q",
            color=alt.condition("datum.negative_share > 0.5", alt.value("white"), alt.value("black")))
        st.altair_chart(rect + text)
        st.caption("Число в клетке – упоминаний аспекта; цвет – доля отрицательных упоминаний.")

        top = (h.groupby("aspect_name", as_index=False)[["mentions", "negative_cnt"]].sum()
               .assign(negative_share=lambda x: (x["negative_cnt"] / x["mentions"]).round(3))
               .sort_values(["negative_cnt", "negative_share"], ascending=False)
               .rename(columns={"aspect_name": "Аспект", "mentions": "Упоминаний",
                                "negative_cnt": "Отрицательных", "negative_share": "Доля отрицательных"}))
        st.markdown("**Аспекты по числу отрицательных упоминаний**")
        st.dataframe(top, hide_index=True)

    # --- очередь негатива ---
    st.subheader("Очередь негативных отзывов")
    if q.empty:
        st.success("Необработанных негативных отзывов нет.")
        return
    prios = list(q["priority_name"].unique())
    pick = st.multiselect("Приоритет", prios, default=prios)
    view = q[q["priority_name"].isin(pick)].rename(columns={
        "review_id": "№", "review_date": "Дата", "venue_name": "Заведение", "source_name": "Источник",
        "priority_name": "Приоритет", "reaction_hours": "Реакция, ч", "rating": "Оценка",
        "handling_status": "Статус", "review_text": "Текст отзыва"})
    st.dataframe(view[["№", "Дата", "Заведение", "Источник", "Приоритет", "Реакция, ч", "Оценка", "Статус",
                       "Текст отзыва"]], hide_index=True,
                 column_config={"Текст отзыва": st.column_config.TextColumn(width="large")})


# ---------------------------------------------------------------- 2. загрузка файла
def page_upload():
    st.title("Загрузка файла с отзывами")
    st.markdown("Файл **.csv** (разделитель `;`, кодировка UTF-8) или **.xlsx** со столбцами "
                "`source; venue; date; rating; text; owner_reply`. Повторная загрузка тех же отзывов "
                "безопасна: дубликаты отсекаются по хэшу.")
    f = st.file_uploader("Файл с отзывами", type=["csv", "xlsx"])
    if f is not None and st.button("Загрузить в хранилище", type="primary"):
        from src.etl.run import run            # тяжёлые библиотеки подгружаем только здесь
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / Path(f.name).name       # исходное имя попадёт в журнал load_log
            path.write_bytes(f.getbuffer())
            try:
                with st.spinner("Идёт обработка: очистка, аспекты, тональность…"), contextlib.redirect_stdout(out):
                    run(str(path))
                st.success(out.getvalue().strip() or "Загрузка завершена.")
            except Exception as e:                      # показываем причину, а не трассировку
                st.error(f"Загрузка не выполнена: {e}")
        st.cache_data.clear()

    st.subheader("Последние загрузки")
    log = query("""SELECT load_id AS "№", started_at AS "Время", file_name AS "Файл", rows_total AS "Строк",
                          rows_accepted AS "Принято", rows_rejected AS "Отклонено"
                   FROM dwh.load_log ORDER BY load_id DESC LIMIT 10""", role="loader")
    st.dataframe(log, hide_index=True)


# ---------------------------------------------------------------- 3. справочник аспектов
def page_dictionary():
    st.title("Справочник аспектов")
    st.info("Изменения применяются к отзывам, которые будут загружены после правки: уже загруженные "
            "отзывы не пересчитываются.")
    aspects = query("""SELECT aspect_key, name, aspect_group, priority_base
                       FROM dwh.dim_aspect WHERE aspect_key > 0 ORDER BY aspect_key""", role="loader")
    st.dataframe(aspects.rename(columns={"aspect_key": "Код", "name": "Аспект", "aspect_group": "Группа",
                                         "priority_base": "Базовый приоритет"}), hide_index=True)

    names = dict(zip(aspects["name"], aspects["aspect_key"]))
    name = st.selectbox("Аспект", list(names))
    akey = int(names[name])
    kws = query("SELECT keyword_id, keyword FROM dwh.dir_aspect_keyword WHERE aspect_key = %s ORDER BY keyword",
                (akey,), role="loader")
    st.markdown("**Ключевые слова (в начальной форме):** " + (", ".join(kws["keyword"]) if len(kws) else "нет"))

    with st.form("add_kw", clear_on_submit=True):
        word = st.text_input("Новое слово (можно в любой форме, будет приведено к начальной)")
        if st.form_submit_button("Добавить") and word.strip():
            from src.nlp.aspects import lemma
            lem = lemma(word.strip().split()[0])
            other = query("""SELECT a.name FROM dwh.dir_aspect_keyword k JOIN dwh.dim_aspect a USING (aspect_key)
                             WHERE k.keyword = %s""", (lem,), role="loader")
            if len(other):
                st.error(f"Слово «{lem}» уже закреплено за аспектом «{other['name'].iloc[0]}».")
            else:
                execute([("INSERT INTO dwh.dir_aspect_keyword(aspect_key, keyword) VALUES (%s,%s)", (akey, lem))])
                st.success(f"Добавлено: «{lem}».")
                st.rerun()

    if len(kws):
        drop = st.multiselect("Удалить слова", list(kws["keyword"]))
        if drop and st.button("Удалить выбранные"):
            ids = [int(i) for i in kws.loc[kws["keyword"].isin(drop), "keyword_id"]]
            execute([("DELETE FROM dwh.dir_aspect_keyword WHERE keyword_id = ANY(%s)", (ids,))])
            st.rerun()

    with st.expander("Базовый приоритет аспекта"):
        cur_p = int(aspects.loc[aspects["aspect_key"] == akey, "priority_base"].iloc[0])
        new_p = st.slider("Приоритет (1 – низкий, 3 – высокий)", 1, 3, min(max(cur_p, 1), 3))
        if st.button("Сохранить приоритет"):
            execute([("UPDATE dwh.dim_aspect SET priority_base = %s WHERE aspect_key = %s", (new_p, akey))])
            st.rerun()


# ---------------------------------------------------------------- 4. ручная проверка
def page_check():
    st.title("Ручная проверка отзывов")
    st.caption("Здесь отзывы, по которым уверенность модели ниже порога. Ваша метка заменяет тональность "
               "в хранилище и сохраняется как эталон.")
    who = st.sidebar.text_input("Кто проверяет", value="аналитик")
    df = query("""SELECT c.check_id, c.review_id, c.aspect_fact_id, c.model_label, a.aspect_key,
                         a.name AS aspect, r.rating, r.review_text, v.name AS venue
                  FROM dwh.review_check c
                  JOIN dwh.fact_review r              ON r.review_id = c.review_id
                  JOIN dwh.fact_aspect_sentiment fa   ON fa.aspect_fact_id = c.aspect_fact_id
                  JOIN dwh.dim_aspect a               ON a.aspect_key = fa.aspect_key
                  JOIN dwh.dim_venue v                ON v.venue_key = r.venue_key
                  WHERE c.human_label IS NULL
                  ORDER BY c.check_id LIMIT 100""", role="loader")
    if df.empty:
        st.success("Отзывов, ожидающих проверки, нет.")
        return
    st.write(f"Ожидают проверки: {len(df)}")
    idx = st.selectbox("Отзыв", df.index,
                       format_func=lambda i: f"№{df.at[i, 'review_id']} – {df.at[i, 'review_text'][:70]}…")
    row = df.loc[idx]
    st.markdown(f"**Заведение:** {row['venue']}  \n**Оценка:** {row['rating'] if pd.notna(row['rating']) else '–'}  \n"
                f"**Аспект:** {row['aspect']}  \n**Ответ модели:** {row['model_label']}")
    st.text_area("Текст отзыва", row["review_text"], height=160, disabled=True)
    label = st.radio("Тональность по вашему мнению", LABELS, index=None, horizontal=True)
    if st.button("Сохранить", type="primary", disabled=label is None):
        k = LABEL_KEY[label]
        stmts = [
            ("UPDATE dwh.review_check SET human_label=%s, checked_by=%s, checked_at=now() WHERE check_id=%s",
             (label, who, int(row["check_id"]))),
            ("UPDATE dwh.fact_aspect_sentiment SET sentiment_key=%s WHERE aspect_fact_id=%s",
             (k, int(row["aspect_fact_id"]))),
        ]
        if int(row["aspect_key"]) == 0:      # аспектов в отзыве нет: тональность относится ко всему отзыву
            stmts.append(("UPDATE dwh.fact_review SET sentiment_key=%s WHERE review_id=%s",
                          (k, int(row["review_id"]))))
        execute(stmts)
        st.rerun()


# ---------------------------------------------------------------- навигация
PAGES = {"Дашборд": page_dashboard, "Загрузка файла": page_upload,
         "Справочник аспектов": page_dictionary, "Ручная проверка": page_check}
choice = st.sidebar.radio("Раздел", list(PAGES))
try:
    PAGES[choice]()
except Exception as e:
    st.error(f"Не удалось выполнить запрос к базе данных: {e}")
    st.caption("Проверьте, что PostgreSQL запущен и в файле .env указаны верные параметры подключения.")
if st.session_state.get("reader_failed"):
    st.sidebar.warning("Роль cx_reader недоступна, чтение выполняется от cx_loader. Проверьте DB_READER_* в .env.")
