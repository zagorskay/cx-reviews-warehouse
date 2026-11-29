"""Качество тональности по ручной разметке (dwh.review_check): accuracy, precision, recall, F1, матрица ошибок.
Запуск: python -m scripts.metrics
Перед этим заполните human_label (положительная/нейтральная/отрицательная) для проверенных отзывов."""
from collections import Counter

from src.config import get_conn

CLASSES = ["положительная", "нейтральная", "отрицательная"]

cur = get_conn("loader").cursor()
cur.execute("SELECT model_label, human_label FROM dwh.review_check WHERE human_label IS NOT NULL AND aspect_fact_id IS NULL")
pairs = cur.fetchall()
if not pairs:
    raise SystemExit("Нет размеченных строк: заполните human_label в dwh.review_check.")
cm = Counter(pairs)
defined = [(m, h) for m, h in pairs if m in CLASSES]
print(f"Размечено: {len(pairs)}; модель определила тональность у {len(defined)} ({len(defined) / len(pairs):.1%}), "
      f"остальные ушли на ручную проверку (уверенность < порога)")
print(f"accuracy по всем (неопределённые = ошибка): {sum(v for (m, h), v in cm.items() if m == h) / len(pairs):.3f}")
print(f"accuracy по определённым: {sum(1 for m, h in defined if m == h) / len(defined):.3f}\n")
print("Матрица ошибок (строки - эталон, столбцы - модель):")
print(f"{'':16s}" + "".join(f"{c[:6]:>10s}" for c in CLASSES) + f"{'не опр.':>10s}")
for h in CLASSES:
    print(f"{h:16s}" + "".join(f"{cm[(m, h)]:10d}" for m in CLASSES) + f"{cm[('не определена', h)]:10d}")
print("\nКласс            precision  recall     F1")
f1s = []
for c in CLASSES:
    tp = cm[(c, c)]
    pred = sum(v for (m, h), v in cm.items() if m == c)
    true = sum(v for (m, h), v in cm.items() if h == c)
    p, r = (tp / pred if pred else 0), (tp / true if true else 0)
    f = 2 * p * r / (p + r) if p + r else 0
    f1s.append(f)
    print(f"{c:16s} {p:9.3f} {r:7.3f} {f:7.3f}")
print(f"\nmacro-F1 = {sum(f1s) / len(f1s):.3f}")
