"""Unit tests for Task 1: Book API retrieval, parsing, and SQLite deduplication."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import requests

from src.common import get_sqlite_connection
from src.task1_books_api import (
    BookRecord,
    fetch_books_from_api,
    fetch_stored_books,
    init_books_db,
    parse_book_records,
    run_books_pipeline,
    store_books,
)


class TestTask1BooksAPI(unittest.TestCase):
    """Test API handling, edge-case parsing, and SQLite duplicate prevention."""

    def test_fetch_books_success_parses_docs(self) -> None:
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {
            "docs": [
                {
                    "key": "/works/OL1W",
                    "title": "Black Hat Python",
                    "author_name": ["Justin Seitz", "Tim Arnold"],
                    "first_publish_year": 2021,
                }
            ]
        }
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = mock_response

        docs = fetch_books_from_api(query="python security", limit=5, session=mock_session)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["title"], "Black Hat Python")

    def test_fetch_books_http_error_raises_runtime_error(self) -> None:
        mock_response = MagicMock()
        mock_response.status_code = 503
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError(
            "Service Unavailable", response=mock_response
        )
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = mock_response

        with self.assertRaises(RuntimeError):
            fetch_books_from_api(session=mock_session)

    def test_fetch_books_invalid_json_raises_value_error(self) -> None:
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.side_effect = ValueError("Expecting value")
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = mock_response

        with self.assertRaises(ValueError):
            fetch_books_from_api(session=mock_session)

    def test_parse_book_records_handles_missing_and_invalid_fields(self) -> None:
        raw_docs = [
            {"key": "/works/OL1W", "title": "  Clean   Python  ", "author_name": ["Jane Doe"], "first_publish_year": 2022},
            {"key": "/works/OL2W", "title": "Missing Author & Year"},
            {"key": "/works/OL3W", "title": "   ", "author_name": ["No Title"]},
            {"key": "/works/OL4W", "title": "Bad Year", "author_name": ["Bob"], "first_publish_year": True},
        ]
        records, skipped = parse_book_records(raw_docs)
        self.assertEqual(skipped, 1)
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0].title, "Clean Python")
        self.assertEqual(records[1].author, "Unknown Author")
        self.assertIsNone(records[1].publication_year)
        self.assertIsNone(records[2].publication_year)

    def test_store_books_deduplicates_including_null_years(self) -> None:
        conn = get_sqlite_connection(":memory:")
        try:
            init_books_db(conn)
            books = [
                BookRecord("/works/OL1W", "AI Security", "Alice", None),
                BookRecord("/works/OL1W", "ai security", "alice", None),
                BookRecord("/works/OL2W", "Zero Trust", "Bob", 2024),
            ]
            inserted_1, dupes_1 = store_books(conn, books)
            self.assertEqual((inserted_1, dupes_1), (2, 1))

            # Second run with identical books should insert zero new rows.
            inserted_2, dupes_2 = store_books(conn, books)
            self.assertEqual((inserted_2, dupes_2), (0, 3))

            rows = fetch_stored_books(conn)
            self.assertEqual(len(rows), 2)
        finally:
            conn.close()

    def test_end_to_end_offline_json_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            json_path = tmp_path / "books.json"
            db_path = tmp_path / "books.db"
            json_path.write_text(
                json.dumps(
                    {
                        "docs": [
                            {
                                "key": "/works/OL10W",
                                "title": "Designing Secure AI",
                                "author_name": ["Author One"],
                                "first_publish_year": 2025,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            summary = run_books_pipeline(db_path=db_path, input_json=json_path)
            self.assertEqual(summary["inserted"], 1)
            self.assertEqual(summary["total_in_db"], 1)


if __name__ == "__main__":
    unittest.main()
