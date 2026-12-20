"""Task 1: Fetch books from the Open Library REST API and save them to SQLite."""

import logging
from pathlib import Path

import requests

from src.common import get_db_connection, setup_logging

API_URL = "https://openlibrary.org/search.json"
DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "books.db"
HEADERS = {"Accept": "application/json", "User-Agent": "AccuKnox-BooksFetcher/1.0"}


def fetch_books(query="python security", limit=15, session=None, api_url=API_URL):
    client = session or requests.Session()
    try:
        resp = client.get(
            api_url,
            params={"q": query, "fields": "key,title,author_name,first_publish_year", "limit": limit},
            headers=HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.RequestException as err:
        raise RuntimeError(f"Books API request failed: {err}") from err
    except ValueError as err:
        raise ValueError(f"Invalid JSON from Books API: {err}") from err
    finally:
        if session is None:
            client.close()

    if not isinstance(data, dict) or not isinstance(data.get("docs"), list):
        raise ValueError("Unexpected API response: missing 'docs' list.")
    return [doc for doc in data["docs"] if isinstance(doc, dict)]


def clean_book(doc):
    title = doc.get("title")
    if not isinstance(title, str) or not title.strip():
        return None

    clean_title = " ".join(title.split())
    raw_authors = doc.get("author_name")
    if isinstance(raw_authors, list):
        names = [a.strip() for a in raw_authors if isinstance(a, str) and a.strip()]
        author = ", ".join(names) if names else "Unknown Author"
    elif isinstance(raw_authors, str) and raw_authors.strip():
        author = raw_authors.strip()
    else:
        author = "Unknown Author"

    raw_year = doc.get("first_publish_year")
    year = None
    if not isinstance(raw_year, bool) and raw_year is not None:
        try:
            parsed = int(raw_year)
            if 1000 <= parsed <= 2100:
                year = parsed
        except (TypeError, ValueError):
            year = None

    # SQLite UNIQUE treats NULLs as distinct, so we build a single dedup_key.
    dedup_key = f"{clean_title.casefold()}|{author.casefold()}|{year if year is not None else 'unknown'}"
    return clean_title, author, year, dedup_key


def init_db(conn):
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                publication_year INTEGER,
                dedup_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )


def save_books(conn, raw_docs):
    inserted, duplicates, skipped = 0, 0, 0
    with conn:
        for doc in raw_docs:
            parsed = clean_book(doc)
            if parsed is None:
                logging.warning("Skipping book with missing title.")
                skipped += 1
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO books (title, author, publication_year, dedup_key) VALUES (?, ?, ?, ?);",
                parsed,
            )
            if cur.rowcount == 1:
                inserted += 1
            else:
                duplicates += 1
    return inserted, duplicates, skipped


def show_books(conn):
    rows = conn.execute("SELECT id, title, author, publication_year FROM books ORDER BY id ASC;").fetchall()
    print(f"\n{'ID':<4} {'Title':<48} {'Author':<28} {'Year':<6}")
    print("-" * 90)
    for r in rows:
        t = (r["title"][:45] + "...") if len(r["title"]) > 48 else r["title"]
        a = (r["author"][:25] + "...") if len(r["author"]) > 28 else r["author"]
        y = r["publication_year"] if r["publication_year"] is not None else "N/A"
        print(f"{r['id']:<4} {t:<48} {a:<28} {y:<6}")
    return rows


def main():
    setup_logging()
    try:
        docs = fetch_books()
        conn = get_db_connection(DEFAULT_DB)
        try:
            init_db(conn)
            inserted, duplicates, skipped = save_books(conn, docs)
            print(f"\nFetched: {len(docs)} | Inserted: {inserted} | Duplicates skipped: {duplicates} | Invalid: {skipped}")
            show_books(conn)
        finally:
            conn.close()
        return 0
    except Exception as err:
        logging.error("Task 1 failed: %s", err)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
