"""Task 3: Validate user records from CSV and import unique emails into SQLite."""

import csv
import logging
import re
from pathlib import Path

from src.common import get_db_connection, setup_logging

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "data" / "users_sample.csv"
DEFAULT_DB = ROOT / "data" / "users.db"

EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


def is_valid_email(email):
    return bool(email) and len(email) <= 254 and ".." not in email and bool(EMAIL_RE.match(email))


def is_valid_name(name):
    return bool(name) and len(name) <= 120 and any(c.isalnum() for c in name)


def init_db(conn):
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )


def import_csv(csv_path, conn):
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")

    inserted, duplicates, invalid = 0, 0, 0
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or {"name", "email"} - {c.strip().lower() for c in reader.fieldnames if c}:
            raise ValueError("CSV must contain 'name' and 'email' columns.")

        with conn:
            for line_no, row in enumerate(reader, start=2):
                if None in row:
                    logging.warning("Line %d skipped: extra columns.", line_no)
                    invalid += 1
                    continue

                name = " ".join(str(row.get("name") or "").strip().split())
                email = str(row.get("email") or "").strip().lower()

                if not is_valid_name(name) or not is_valid_email(email):
                    logging.warning("Line %d skipped: invalid name or email (%r, %r).", line_no, name, email)
                    invalid += 1
                    continue

                cur = conn.execute("INSERT OR IGNORE INTO users (name, email) VALUES (?, ?);", (name, email))
                if cur.rowcount == 1:
                    inserted += 1
                else:
                    duplicates += 1

    return inserted, duplicates, invalid


def show_users(conn):
    rows = conn.execute("SELECT id, name, email FROM users ORDER BY id ASC;").fetchall()
    print(f"\n{'ID':<4} {'Name':<20} {'Email':<32}")
    print("-" * 58)
    for r in rows:
        print(f"{r['id']:<4} {r['name']:<20} {r['email']:<32}")
    return rows


def main():
    setup_logging()
    try:
        conn = get_db_connection(DEFAULT_DB)
        try:
            init_db(conn)
            inserted, duplicates, invalid = import_csv(DEFAULT_CSV, conn)
            print(f"\nInserted: {inserted} | Duplicates skipped: {duplicates} | Invalid rows: {invalid}")
            show_users(conn)
        finally:
            conn.close()
        return 0
    except Exception as err:
        logging.error("Task 3 failed: %s", err)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
