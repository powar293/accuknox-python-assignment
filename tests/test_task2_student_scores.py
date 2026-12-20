"""Unit tests for Task 2."""

import tempfile
import unittest
from pathlib import Path

from src.task2_student_scores import calculate_averages, clean_score, fetch_scores, local_sample_api, save_bar_chart


class TestTask2Scores(unittest.TestCase):
    def test_clean_score_rejects_invalid_values(self):
        self.assertEqual(clean_score(88.5), 88.5)
        self.assertIsNone(clean_score(None))
        self.assertIsNone(clean_score(True))
        self.assertIsNone(clean_score(-1))
        self.assertIsNone(clean_score(105))
        self.assertIsNone(clean_score("N/A"))

    def test_calculate_averages_and_chart(self):
        students = [
            {"name": "Alice", "scores": {"M1": 80, "M2": 100, "M3": None}},
            {"name": "Bob", "scores": {"M1": 60, "M2": "bad"}},
            {"name": "NoValid", "scores": {"M1": -5}},
        ]
        df, class_avg, invalid = calculate_averages(students)
        self.assertEqual(len(df), 2)
        self.assertEqual(invalid, 3)
        self.assertEqual(class_avg, 75.0)

        with tempfile.TemporaryDirectory() as tmp:
            chart = Path(tmp) / "chart.png"
            save_bar_chart(df, class_avg, chart)
            self.assertTrue(chart.exists())

    def test_local_sample_api_fetches_students(self):
        with local_sample_api() as url:
            data = fetch_scores(url)
        self.assertGreater(len(data), 0)


if __name__ == "__main__":
    unittest.main()
