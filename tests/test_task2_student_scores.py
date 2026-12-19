"""Unit tests for Task 2: Student score API, validation, averages, and Matplotlib chart."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.task2_student_scores import (
    SampleStudentAPIServer,
    fetch_student_scores_from_api,
    process_student_scores,
    run_student_scores_pipeline,
)


class TestTask2StudentScores(unittest.TestCase):
    """Verify student score HTTP retrieval, validation, stats, and PNG export."""

    def test_process_student_scores_filters_invalid_and_calculates_averages(self) -> None:
        raw_students = [
            {"student_id": "S1", "name": "Alice", "scores": {"M1": 80, "M2": 100, "M3": None}},
            {"student_id": "S2", "name": "Bob", "scores": {"M1": 60, "M2": -5, "M3": "N/A", "M4": True}},
            {"student_id": "S3", "name": "NoValid", "scores": {"M1": 150, "M2": None}},
            {"student_id": "S4", "name": "   ", "scores": {"M1": 90}},
        ]

        df, class_avg, weighted_avg, invalid_skipped = process_student_scores(raw_students)
        self.assertEqual(len(df), 2)
        self.assertEqual(invalid_skipped, 6)
        self.assertEqual(df.iloc[0]["name"], "Alice")
        self.assertEqual(df.iloc[0]["average_score"], 90.0)
        self.assertEqual(df.iloc[1]["name"], "Bob")
        self.assertEqual(df.iloc[1]["average_score"], 60.0)
        self.assertEqual(class_avg, 75.0)
        self.assertEqual(weighted_avg, 80.0)

    def test_process_student_scores_raises_when_all_invalid(self) -> None:
        with self.assertRaises(ValueError):
            process_student_scores([{"student_id": "S1", "name": "Nobody", "scores": [None, -1]}])

    def test_local_sample_api_and_chart_generation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            sample_json = tmp_path / "scores.json"
            chart_path = tmp_path / "chart.png"
            sample_json.write_text(
                json.dumps(
                    {
                        "students": [
                            {"student_id": "S1", "name": "Student One", "scores": [80, 90]},
                            {"student_id": "S2", "name": "Student Two", "scores": [70, None, 80]},
                        ]
                    }
                ),
                encoding="utf-8",
            )

            with SampleStudentAPIServer(sample_json) as server:
                fetched = fetch_student_scores_from_api(server.url)
                self.assertEqual(len(fetched), 2)

            result = run_student_scores_pipeline(sample_json_path=sample_json, chart_path=chart_path)
            self.assertEqual(result["valid_students"], 2)
            self.assertEqual(result["invalid_scores_ignored"], 1)
            self.assertEqual(result["class_average"], 80.0)
            self.assertTrue(chart_path.exists())
            self.assertGreater(chart_path.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
