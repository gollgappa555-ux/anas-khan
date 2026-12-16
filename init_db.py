"""Create the DocuVault database in MySQL (XAMPP).

Usage:
    python init_db.py
"""

import sys

import pymysql

from db import DB_CONFIG, init_database


def main():
    target = f"{DB_CONFIG['user']}@{DB_CONFIG['host']}:{DB_CONFIG['port']}"
    try:
        init_database()
    except pymysql.err.OperationalError as exc:
        message = exc.args[1] if len(exc.args) > 1 else str(exc)
        print(f"Could not connect to MySQL at {target}: {message}")
        print("1. Open the XAMPP Control Panel and start MySQL.")
        print("2. Check DB_HOST, DB_PORT, DB_USER and DB_PASSWORD in .env.")
        sys.exit(1)
    except Exception as exc:
        print(f"Database setup failed: {exc}")
        sys.exit(1)

    print(f"Database '{DB_CONFIG['database']}' is ready at {target}.")
    print("Tables: categories, documents, activity_log. Starter categories added.")


if __name__ == "__main__":
    main()
