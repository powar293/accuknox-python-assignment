"""Task 3: Validate CSV user records (name, email) and import into SQLite safely.

Features:
- Streams rows via ``csv.DictReader`` using ``utf-8-sig`` to handle UTF-8 BOMs.
- Validates required columns (``name``, ``email``), cleans whitespace, and
  rejects missing names, non-alphanumeric names, and malformed emails.
- Normalizes email addresses to lowercase before deduplication so
  ``Alice@Example.com`` and ``alice@example.com`` are treated as the same user.
- Enforces uniqueness at the database layer via ``UNIQUE`` constraint plus
  parameterized ``INSERT OR IGNORE`` statements.
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from src.common import configure_logging, format_table, get_sqlite_connection

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV_PATH = PROJECT_ROOT / "data" / "users_sample.csv"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "users.db"

# Practical RFC-style email pattern rejecting whitespace and consecutive/trailing dots.
EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)


@dataclass(frozen=True)
class UserRecord:
    """Validated user record ready for SQLite insertion."""

    name: str
    email: str


def is_valid_email(email: str) -> bool:
    """Validate email syntax and reasonable length limits."""
    if not email or len(email) > 254 or ".." in email:
        return False
    return bool(EMAIL_PATTERN.match(email))


def is_valid_name(name: str) -> bool:
    """Ensure name is non-empty and contains at least one alphanumeric character."""
    if not name or len(name) > 120:
        return False
    return any(ch.isalnum() for ch in name)


def init_users_db(conn: sqlite3.Connection) -> None:
    """Create the users table with a UNIQUE email constraint."""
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


def load_and_validate_csv(csv_path: Path) -> tuple[list[UserRecord], list[tuple[int, str]]]:
    """Read and validate user rows from CSV.

    Returns ``(valid_records, invalid_row_errors)`` where each error entry is
    ``(csv_line_number, reason)``.
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    valid_records: list[UserRecord] = []
    invalid_rows: list[tuple[int, str]] = []

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV file {csv_path} is empty or missing a header row.")

        normalized_fields = {col.strip().lower(): col for col in reader.fieldnames if col}
        if "name" not in normalized_fields or "email" not in normalized_fields:
            raise ValueError(
                f"CSV header must include 'name' and 'email' columns (found: {reader.fieldnames})."
            )

        name_col = normalized_fields["name"]
        email_col = normalized_fields["email"]

        for line_num, row in enumerate(reader, start=2):
            # DictReader places extra unheaded column values under key None.
            if None in row:
                reason = "Malformed CSV row with extra unheaded columns"
                logger.warning("CSV line %d skipped: %s", line_num, reason)
                invalid_rows.append((line_num, reason))
                continue

            raw_name = row.get(name_col)
            raw_email = row.get(email_col)
            if raw_name is None or raw_email is None:
                reason = "Missing name or email column value"
                logger.warning("CSV line %d skipped: %s", line_num, reason)
                invalid_rows.append((line_num, reason))
                continue

            clean_name = " ".join(str(raw_name).strip().split())
            clean_email = str(raw_email).strip().lower()

            if not is_valid_name(clean_name):
                reason = f"Invalid or empty name ({raw_name!r})"
                logger.warning("CSV line %d skipped: %s", line_num, reason)
                invalid_rows.append((line_num, reason))
                continue

            if not is_valid_email(clean_email):
                reason = f"Invalid email format ({raw_email!r})"
                logger.warning("CSV line %d skipped: %s", line_num, reason)
                invalid_rows.append((line_num, reason))
                continue

            valid_records.append(UserRecord(name=clean_name, email=clean_email))

    return valid_records, invalid_rows


def insert_users(conn: sqlite3.Connection, users: Sequence[UserRecord]) -> tuple[int, int]:
    """Insert validated users into SQLite, preventing duplicate email entries.

    Returns ``(inserted_count, duplicates_skipped)``.
    """
    inserted = 0
    duplicates_skipped = 0

    with conn:
        for user in users:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO users (name, email)
                VALUES (?, ?);
                """,
                (user.name, user.email),
            )
            if cursor.rowcount == 1:
                inserted += 1
            else:
                duplicates_skipped += 1
                logger.info("Duplicate email skipped: %s", user.email)

    return inserted, duplicates_skipped


def fetch_stored_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Retrieve all stored user rows ordered by ID."""
    cursor = conn.execute(
        """
        SELECT id, name, email, created_at
        FROM users
        ORDER BY id ASC;
        """
    )
    return cursor.fetchall()


def run_csv_import_pipeline(
    csv_path: Path = DEFAULT_CSV_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Execute end-to-end CSV validation, SQLite import, deduplication, and display."""
    valid_records, invalid_rows = load_and_validate_csv(csv_path)

    conn = get_sqlite_connection(db_path)
    try:
        init_users_db(conn)
        inserted, duplicates_skipped = insert_users(conn, valid_records)
        stored_rows = fetch_stored_users(conn)
    finally:
        conn.close()

    table_rows = [
        [row["id"], row["name"], row["email"], row["created_at"]] for row in stored_rows
    ]

    summary = {
        "csv_path": str(csv_path),
        "db_path": str(db_path),
        "total_data_rows": len(valid_records) + len(invalid_rows),
        "valid_rows": len(valid_records),
        "invalid_rows": len(invalid_rows),
        "inserted": inserted,
        "duplicates_skipped": duplicates_skipped,
        "total_in_db": len(stored_rows),
    }

    print("\n=== Task 3: CSV User Import to SQLite ===")
    print(
        f"Total CSV rows: {summary['total_data_rows']} | Valid: {summary['valid_rows']} | "
        f"Invalid skipped: {summary['invalid_rows']} | Inserted: {summary['inserted']} | "
        f"Duplicates skipped: {summary['duplicates_skipped']} | Total in DB: {summary['total_in_db']}"
    )
    print(format_table(["ID", "Name", "Email", "Created At"], table_rows))
    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for Task 3."""
    parser = argparse.ArgumentParser(
        description="Validate users from a CSV file and import unique emails into SQLite."
    )
    parser.add_argument("--csv-path", type=Path, default=DEFAULT_CSV_PATH, help="Input CSV file path.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH, help="SQLite database file path.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Task 3."""
    configure_logging()
    args = build_arg_parser().parse_args(argv)
    try:
        run_csv_import_pipeline(csv_path=args.csv_path, db_path=args.db_path)
        return 0
    except Exception as exc:
        logger.error("Task 3 failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
