"""Task 1: Fetch book data from the Open Library REST API and persist to SQLite.

Assumptions & API Limitations (documented per assignment requirements):
1. Public API used: Open Library Search API (https://openlibrary.org/search.json).
   It is unauthenticated and returns JSON with a top-level ``docs`` array.
2. Field mappings:
   - ``title`` -> book title (string; records without a valid title are skipped).
   - ``author_name`` -> Open Library returns a list of author strings. Multiple
     authors are joined with ``", "``; missing/empty values become ``"Unknown Author"``.
   - ``first_publish_year`` -> integer publication year; omitted or non-integer
     values are stored as ``NULL`` in SQLite.
3. Deduplication: Because SQLite ``UNIQUE`` constraints treat ``NULL`` values
   as distinct (two records with ``publication_year IS NULL`` would not collide),
   this module computes a deterministic ``dedup_key`` combining normalized
   title, normalized author, and year (or ``"unknown"``) so duplicate insertions
   are reliably ignored across repeated runs.
4. Rate limits & availability: Open Library recommends a descriptive
   ``User-Agent`` header and modest ``limit`` values (default 15). Network
   errors, HTTP 4xx/5xx responses, and malformed JSON raise explicit exceptions
   logged by the CLI runner.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import requests

from src.common import configure_logging, format_table, get_sqlite_connection

logger = logging.getLogger(__name__)

DEFAULT_API_URL = "https://openlibrary.org/search.json"
DEFAULT_QUERY = "python security"
DEFAULT_LIMIT = 15
DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "books.db"
USER_AGENT = "AccuKnox-Assignment-BooksFetcher/1.0 (https://github.com/powar293)"


@dataclass(frozen=True)
class BookRecord:
    """Normalized representation of a book record ready for SQLite storage."""

    work_key: str | None
    title: str
    author: str
    publication_year: int | None

    @property
    def dedup_key(self) -> str:
        """Deterministic key so NULL publication years still deduplicate in SQLite."""
        year_part = str(self.publication_year) if self.publication_year is not None else "unknown"
        return f"{self.title.casefold()}|{self.author.casefold()}|{year_part}"


def fetch_books_from_api(
    query: str = DEFAULT_QUERY,
    limit: int = DEFAULT_LIMIT,
    timeout: int = 15,
    session: requests.Session | None = None,
    api_url: str = DEFAULT_API_URL,
) -> list[dict[str, Any]]:
    """Fetch raw book documents from the Open Library Search REST API."""
    if not query or not query.strip():
        raise ValueError("Search query must be a non-empty string.")
    if limit <= 0:
        raise ValueError("Result limit must be a positive integer.")

    params = {
        "q": query.strip(),
        "fields": "key,title,author_name,first_publish_year",
        "limit": limit,
    }
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }

    http_client = session or requests.Session()
    close_session = session is None
    try:
        logger.info("Fetching up to %d books from %s (query=%r)", limit, api_url, query.strip())
        response = http_client.get(api_url, params=params, headers=headers, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.exceptions.Timeout as exc:
        raise RuntimeError(f"API request timed out after {timeout}s: {exc}") from exc
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        raise RuntimeError(f"API returned HTTP error ({status}): {exc}") from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"Network error while querying books API: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"Books API returned invalid JSON: {exc}") from exc
    finally:
        if close_session:
            http_client.close()

    if not isinstance(payload, dict) or not isinstance(payload.get("docs"), list):
        raise ValueError("Unexpected API response structure: expected JSON object with 'docs' list.")

    docs = [item for item in payload["docs"] if isinstance(item, dict)]
    logger.info("Received %d raw document(s) from API.", len(docs))
    return docs


def _normalize_author(raw_author: Any) -> str:
    """Normalize author field (usually a list of strings in Open Library) to a single string."""
    if isinstance(raw_author, list):
        names = [str(name).strip() for name in raw_author if isinstance(name, str) and name.strip()]
        return ", ".join(names) if names else "Unknown Author"
    if isinstance(raw_author, str) and raw_author.strip():
        return raw_author.strip()
    return "Unknown Author"


def _normalize_year(raw_year: Any) -> int | None:
    """Validate and convert publication year to an integer in [1000, 2100], else None."""
    if isinstance(raw_year, bool) or raw_year is None:
        return None
    try:
        year = int(raw_year)
    except (TypeError, ValueError):
        return None
    return year if 1000 <= year <= 2100 else None


def parse_book_records(raw_docs: Sequence[dict[str, Any]]) -> tuple[list[BookRecord], int]:
    """Parse raw API documents into validated BookRecord objects.

    Returns a tuple of ``(valid_records, skipped_count)``.
    """
    records: list[BookRecord] = []
    skipped = 0

    for idx, doc in enumerate(raw_docs, start=1):
        raw_title = doc.get("title")
        if not isinstance(raw_title, str) or not raw_title.strip():
            logger.warning("Skipping API record #%d: missing or empty 'title'.", idx)
            skipped += 1
            continue

        title = " ".join(raw_title.split())
        author = _normalize_author(doc.get("author_name"))
        publication_year = _normalize_year(doc.get("first_publish_year"))
        raw_key = doc.get("key")
        work_key = raw_key.strip() if isinstance(raw_key, str) and raw_key.strip() else None

        records.append(
            BookRecord(
                work_key=work_key,
                title=title,
                author=author,
                publication_year=publication_year,
            )
        )

    return records, skipped


def init_books_db(conn: sqlite3.Connection) -> None:
    """Create the books table if it does not already exist."""
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                work_key TEXT,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                publication_year INTEGER,
                dedup_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )


def store_books(conn: sqlite3.Connection, books: Sequence[BookRecord]) -> tuple[int, int]:
    """Insert books into SQLite using parameterized queries, ignoring duplicates.

    Returns ``(inserted_count, duplicates_skipped)``.
    """
    inserted = 0
    duplicates_skipped = 0

    with conn:
        for book in books:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO books (work_key, title, author, publication_year, dedup_key)
                VALUES (?, ?, ?, ?, ?);
                """,
                (book.work_key, book.title, book.author, book.publication_year, book.dedup_key),
            )
            if cursor.rowcount == 1:
                inserted += 1
            else:
                duplicates_skipped += 1

    return inserted, duplicates_skipped


def fetch_stored_books(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Retrieve all stored book rows ordered by insertion ID."""
    cursor = conn.execute(
        """
        SELECT id, title, author, publication_year, work_key, created_at
        FROM books
        ORDER BY id ASC;
        """
    )
    return cursor.fetchall()


def load_books_from_json_file(json_path: Path) -> list[dict[str, Any]]:
    """Load raw Open Library style JSON payload from disk (explicit offline mode)."""
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("docs"), list):
        return [item for item in payload["docs"] if isinstance(item, dict)]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    raise ValueError(f"Invalid JSON structure in {json_path}")


def run_books_pipeline(
    query: str = DEFAULT_QUERY,
    limit: int = DEFAULT_LIMIT,
    db_path: Path = DEFAULT_DB_PATH,
    input_json: Path | None = None,
) -> dict[str, Any]:
    """Execute end-to-end book retrieval, validation, SQLite storage, and display."""
    if input_json is not None:
        logger.info("Loading books from explicit offline JSON snapshot: %s", input_json)
        raw_docs = load_books_from_json_file(input_json)
    else:
        raw_docs = fetch_books_from_api(query=query, limit=limit)

    records, skipped_invalid = parse_book_records(raw_docs)

    conn = get_sqlite_connection(db_path)
    try:
        init_books_db(conn)
        inserted, duplicates_skipped = store_books(conn, records)
        stored_rows = fetch_stored_books(conn)
    finally:
        conn.close()

    table_rows = [
        [
            row["id"],
            row["title"][:48] + ("..." if len(row["title"]) > 48 else ""),
            row["author"][:32] + ("..." if len(row["author"]) > 32 else ""),
            row["publication_year"] if row["publication_year"] is not None else "N/A",
            row["work_key"] or "N/A",
        ]
        for row in stored_rows
    ]

    summary = {
        "fetched": len(raw_docs),
        "parsed": len(records),
        "skipped_invalid": skipped_invalid,
        "inserted": inserted,
        "duplicates_skipped": duplicates_skipped,
        "total_in_db": len(stored_rows),
        "db_path": str(db_path),
    }

    print("\n=== Task 1: Book API Retrieval & SQLite Storage ===")
    print(
        f"Fetched: {summary['fetched']} | Valid: {summary['parsed']} | "
        f"Invalid skipped: {summary['skipped_invalid']} | Inserted: {summary['inserted']} | "
        f"Duplicates skipped: {summary['duplicates_skipped']} | Total in DB: {summary['total_in_db']}"
    )
    print(format_table(["ID", "Title", "Author", "Year", "Work Key"], table_rows))
    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for Task 1."""
    parser = argparse.ArgumentParser(
        description="Fetch books from Open Library REST API and store them in SQLite."
    )
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Search query string for Open Library.")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Maximum books to request.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH, help="SQLite database file path.")
    parser.add_argument(
        "--input-json",
        type=Path,
        default=None,
        help="Optional local JSON snapshot for offline testing (bypasses live HTTP call).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Task 1."""
    configure_logging()
    args = build_arg_parser().parse_args(argv)
    try:
        run_books_pipeline(
            query=args.query,
            limit=args.limit,
            db_path=args.db_path,
            input_json=args.input_json,
        )
        return 0
    except Exception as exc:
        logger.error("Task 1 failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
