"""Проверка подключения и числа строк в ключевых таблицах: python scripts/check_db.py"""
from src.config import get_conn

TABLES = ["dwh.dim_aspect", "dwh.dir_aspect_keyword", "dwh.dim_venue", "stg.review_raw", "stg.review_clean",
          "dwh.fact_review", "dwh.fact_aspect_sentiment", "dwh.review_check", "dwh.review_handling", "dwh.dq_log"]

conn = get_conn("loader")
cur = conn.cursor()
for t in TABLES:
    cur.execute(f"SELECT count(*) FROM {t}")
    print(f"{t:32s} {cur.fetchone()[0]}")
conn.close()
