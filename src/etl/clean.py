"""Очистка, обезличивание и хэш-идентификатор отзыва."""
import hashlib
import re
from datetime import date, datetime

_PHONE = re.compile(r"(?:\+?\d[\d\-\s()]{8,}\d)")
_EMAIL = re.compile(r"[\w.\-+]+@[\w\-]+\.[\w.\-]+")
_URL = re.compile(r"https?://\S+|www\.\S+")
_HANDLE = re.compile(r"(?<!\w)@\w{3,}")
_SPACES = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    return _SPACES.sub(" ", (text or "").replace(" ", " ")).strip()


def anonymize(text: str) -> str:
    """Заменяет телефоны, e-mail, ссылки и @-имена маркерами."""
    text = _EMAIL.sub("[email]", text)
    text = _URL.sub("[ссылка]", text)
    text = _HANDLE.sub("[имя]", text)
    return _PHONE.sub("[телефон]", text)


def parse_date(value: str) -> date | None:
    value = (value or "").strip()[:19]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def parse_rating(value: str) -> int | None:
    try:
        r = int(float(str(value).replace(",", ".").strip()))
    except ValueError:
        return None
    return r if 1 <= r <= 5 else None


def review_hash(source: str, venue: str, review_date: date, text: str) -> str:
    key = "|".join([source.strip().lower(), venue.strip().lower(), review_date.isoformat(), text.lower()])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()
