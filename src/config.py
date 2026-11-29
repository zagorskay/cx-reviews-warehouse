"""Настройки подключения к БД и параметры NLP (читаются из .env)."""
import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

SENTIMENT_BACKEND = os.getenv("SENTIMENT_BACKEND", "rubert")
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))


def get_conn(role: str = "loader"):
    """Соединение с cx_dwh. role: 'loader' (запись) или 'reader' (только mart)."""
    prefix = "DB_LOADER" if role == "loader" else "DB_READER"
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "cx_dwh"),
        user=os.getenv(f"{prefix}_USER"),
        password=os.getenv(f"{prefix}_PASSWORD"),
    )
