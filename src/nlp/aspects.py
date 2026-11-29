"""Выделение аспектов: лемматизация (pymorphy3) и поиск по словарю лемм из БД."""
import re
from functools import lru_cache

_WORD = re.compile(r"[а-яёa-z]+", re.IGNORECASE)
_SENT = re.compile(r"(?<=[.!?…])\s+|\n+")


@lru_cache(maxsize=1)
def _morph():
    import pymorphy3
    return pymorphy3.MorphAnalyzer()


@lru_cache(maxsize=50000)
def lemma(word: str) -> str:
    return _morph().parse(word.lower().replace("ё", "е"))[0].normal_form


def norm(word: str) -> str:
    return word.lower().replace("ё", "е")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if s and s.strip()]


def sentence_lemmas(sentence: str) -> set[str]:
    return {lemma(w) for w in _WORD.findall(sentence)}


class AspectDetector:
    """keywords: {лемма: aspect_key}. Слова словаря тоже приводятся к норме."""

    def __init__(self, keywords: dict[str, int]):
        self.kw = {norm(lemma(k)): a for k, a in keywords.items()}

    def detect(self, sentence: str) -> set[int]:
        return {self.kw[l] for l in (norm(x) for x in sentence_lemmas(sentence)) if l in self.kw}
