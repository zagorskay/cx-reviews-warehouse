"""Выгрузка отзывов для ручной разметки: python -m scripts.export_sample
Создаёт data/labeled/to_label.csv (review_id; text; human_label). Оценка и ответ модели НЕ показываются,
чтобы разметка не зависела от них."""
import csv
import random
from pathlib import Path

from src.config import ROOT, get_conn

cur = get_conn("loader").cursor()
cur.execute("SELECT review_id, review_text FROM dwh.fact_review ORDER BY review_id")
rows = cur.fetchall()
random.Random(42).shuffle(rows)            # фиксированное перемешивание, чтобы порядок не повторял заведения
out = Path(ROOT / "data" / "labeled" / "to_label.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f, delimiter=";")
    w.writerow(["review_id", "text", "human_label"])
    for rid, text in rows:
        w.writerow([rid, text, ""])
print(f"Выгружено {len(rows)} отзывов: {out}")
