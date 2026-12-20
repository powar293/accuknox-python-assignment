"""Unit tests for Task 3."""

import tempfile
import unittest
from pathlib import Path

from src.common import get_db_connection
from src.task3_csv_to_sqlite import import_csv, init_db, is_valid_email, is_valid_name


class TestTask3CSV(unittest.TestCase):
    def test_validators(self):
        self.assertTrue(is_valid_email("user@example.com"))
        self.assertFalse(is_valid_email("bad-email"))
        self.assertFalse(is_valid_email("a..b@example.com"))
        self.assertTrue(is_valid_name("Prathmesh"))
        self.assertFalse(is_valid_name("---"))

    def test_import_csv_deduplicates_emails(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "users.csv"
            csv_path.write_text(
                "name,email\nAlice,Alice@Example.com\nAlice2,alice@example.com\n,bad@example.com\nBob,bad\n",
                encoding="utf-8",
            )
            conn = get_db_connection(":memory:")
            try:
                init_db(conn)
                inserted, dupes, invalid = import_csv(csv_path, conn)
                self.assertEqual((inserted, dupes, invalid), (1, 1, 2))
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
