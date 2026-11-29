"""Тональность: RuBERT (основной режим) или словарный режим для отладки."""
from dataclasses import dataclass

POS, NEU, NEG = 1, 2, 3   # sentiment_key в dwh.dim_sentiment


@dataclass
class Result:
    key: int           # 1/2/3
    score: float       # P(pos) - P(neg), от -1 до 1
    confidence: float  # вероятность выбранного класса


class RubertBackend:
    name, version = "blanchefort/rubert-base-cased-sentiment", "1.0"

    def __init__(self):
        from transformers import pipeline
        self.pipe = pipeline("text-classification", model=self.name, top_k=None,
                             truncation=True, max_length=256)

    def predict(self, texts: list[str]) -> list[Result]:
        out = []
        for res in self.pipe(texts, batch_size=16):
            p = {r["label"].upper(): r["score"] for r in res}
            pos, neu, neg = p.get("POSITIVE", 0.0), p.get("NEUTRAL", 0.0), p.get("NEGATIVE", 0.0)
            key = max(((pos, POS), (neu, NEU), (neg, NEG)))[1]
            out.append(Result(key, round(pos - neg, 3), round(max(pos, neu, neg), 3)))
        return out


class LexiconBackend:
    """Упрощённый режим БЕЗ нейросети - только для проверки конвейера. В работе не использовать."""
    name, version = "lexicon-baseline", "1.0"
    _pos = ("отлично", "хорош", "супер", "прекрасн", "доволен", "довольна", "чисто", "уютн", "рекомендую", "вежлив", "профессионал")
    _neg = ("плох", "ужас", "грубо", "груб", "грязно", "долго", "ждал", "дорого", "хам", "не рекомендую", "разочаров", "обман")

    def predict(self, texts: list[str]) -> list[Result]:
        out = []
        for t in texts:
            t = t.lower()
            p, n = sum(w in t for w in self._pos), sum(w in t for w in self._neg)
            if p == n:
                out.append(Result(NEU, 0.0, 0.5 if p == 0 else 0.6))
            else:
                s = round((p - n) / (p + n), 3)
                out.append(Result(POS if s > 0 else NEG, s, round(min(0.95, 0.6 + 0.1 * abs(p - n)), 3)))
        return out


def get_backend(name: str):
    return LexiconBackend() if name == "lexicon" else RubertBackend()
