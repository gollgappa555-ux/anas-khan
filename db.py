"""Database helpers for DocuVault.

The app talks to MySQL through PyMySQL. The default settings match a
standard XAMPP install (host 127.0.0.1, user root, empty password).
Change them in a .env file if your setup is different.
"""

import os
from pathlib import Path

import pymysql
from pymysql.constants import CLIENT
from pymysql.cursors import DictCursor
from dotenv import load_dotenv
from flask import g

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "docuvault"),
    "charset": "utf8mb4",
    "cursorclass": DictCursor,
    "autocommit": False,
    "connect_timeout": 5,
}


def connect(with_database=True):
    """Open a new connection to MySQL.

    The session uses UTC so NOW() and CURRENT_TIMESTAMP match the UTC times
    that the API sends to the browser.
    """
    options = dict(DB_CONFIG)
    if not with_database:
        options.pop("database", None)
    connection = pymysql.connect(**options)
    with connection.cursor() as cursor:
        cursor.execute("SET time_zone = '+00:00'")
    return connection


def get_db():
    """Return the connection for the current request."""
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exception=None):
    """Close the request connection."""
    db = g.pop("db", None)
    if db is not None:
        try:
            db.close()
        except Exception:
            pass


def init_database():
    """Create the database, tables and starter categories from schema.sql."""
    schema_path = BASE_DIR / "database" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")

    options = dict(DB_CONFIG)
    options.pop("database", None)
    options["client_flag"] = CLIENT.MULTI_STATEMENTS
    options["autocommit"] = True
    options["init_command"] = "SET time_zone = '+00:00'"

    connection = pymysql.connect(**options)
    try:
        with connection.cursor() as cursor:
            cursor.execute(schema)
            while cursor.nextset():
                pass
    finally:
        connection.close()
