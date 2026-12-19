"""Unit tests for Task 3: CSV validation, deduplication, and SQLite import."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.common import get_sqlite_connection
from src.task3_csv_to_sqlite import (
    fetch_stored_users,
    is_valid_email,
    is_valid_name,
    load_and_validate_csv,
    run_csv_import_pipeline,
)


class TestTask3CSVToSQLite(unittest.TestCase):
    """Verify CSV parsing, validation rules, and duplicate email prevention."""

    def test_validation_helpers(self) -> None:
        self.assertTrue(is_valid_email("user.name+tag@example.co.in"))
        self.assertFalse(is_valid_email("bad..dots@example.com"))
        self.assertFalse(is_valid_email("missing-tld@localhost"))
        self.assertFalse(is_valid_email("@domain.com"))

        self.assertTrue(is_valid_name("Prathmesh Powar"))
        self.assertFalse(is_valid_name(""))
        self.assertFalse(is_valid_name("---"))

    def test_csv_import_rejects_invalid_and_prevents_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            csv_path = tmp_path / "users.csv"
            db_path = tmp_path / "users.db"
            csv_path.write_text(
                "\n".join(
                    [
                        "name,email",
                        "Alice,Alice@Example.com",
                        "Alice Duplicate,alice@example.com",
                        ",no.name@example.com",
                        "Bad Email,not-valid",
                        "Bob,bob@example.org",
                    ]
                ),
                encoding="utf-8",
            )

            valid, invalid = load_and_validate_csv(csv_path)
            self.assertEqual(len(valid), 3)
            self.assertEqual(len(invalid), 2)

            summary_1 = run_csv_import_pipeline(csv_path=csv_path, db_path=db_path)
            self.assertEqual(summary_1["inserted"], 2)
            self.assertEqual(summary_1["duplicates_skipped"], 1)
            self.assertEqual(summary_1["invalid_rows"], 2)
            self.assertEqual(summary_1["total_in_db"], 2)

            # Re-running against the same DB must prevent duplicate email insertions.
            summary_2 = run_csv_import_pipeline(csv_path=csv_path, db_path=db_path)
            self.assertEqual(summary_2["inserted"], 0)
            self.assertEqual(summary_2["duplicates_skipped"], 3)

            conn = get_sqlite_connection(db_path)
            try:
                rows = fetch_stored_users(conn)
                self.assertEqual([r["email"] for r in rows], ["alice@example.com", "bob@example.org"])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
