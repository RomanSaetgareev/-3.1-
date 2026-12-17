"""Параметры подключения к PostgreSQL.

Значения по умолчанию можно изменить здесь либо задать переменными
окружения DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD.
"""

import os

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "dbname": os.getenv("DB_NAME", "cyberlab3"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", "postgres"),
    "connect_timeout": 5,
    "client_encoding": "UTF8",
}
