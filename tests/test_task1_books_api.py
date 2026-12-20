"""Unit tests for Task 1."""

import unittest
from unittest.mock import MagicMock

import requests

from src.common import get_db_connection
from src.task1_books_api import clean_book, fetch_books, init_db, save_books


class TestTask1Books(unittest.TestCase):
    def test_fetch_books_http_error(self):
        resp = MagicMock()
        resp.raise_for_status.side_effect = requests.exceptions.HTTPError("503")
        session = MagicMock(spec=requests.Session)
        session.get.return_value = resp
        with self.assertRaises(RuntimeError):
            fetch_books(session=session)

    def test_clean_book_handles_missing_fields(self):
        self.assertIsNone(clean_book({"title": "   "}))
        title, author, year, _ = clean_book({"title": "AI Security"})
        self.assertEqual(title, "AI Security")
        self.assertEqual(author, "Unknown Author")
        self.assertIsNone(year)

    def test_save_books_prevents_duplicates_with_null_year(self):
        conn = get_db_connection(":memory:")
        try:
            init_db(conn)
            docs = [
                {"title": "Zero Trust", "author_name": ["Alice"]},
                {"title": "zero trust", "author_name": ["alice"]},
                {"title": "Python Security", "author_name": ["Bob"], "first_publish_year": 2023},
            ]
            inserted, dupes, skipped = save_books(conn, docs)
            self.assertEqual((inserted, dupes, skipped), (2, 1, 0))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
