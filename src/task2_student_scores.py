"""Task 2: Student score API retrieval, validation, average calculation, and Matplotlib chart.

Honesty & Dataset Notice:
- Public placeholder APIs (such as JSONPlaceholder or DummyJSON) do not provide
  student exam score endpoints.
- Therefore, when no external ``--api-url`` is supplied, this program starts a
  local sample HTTP REST endpoint (``GET /api/students/scores``) backed by the
  clearly documented sample dataset ``data/sample_student_scores.json`` and
  fetches the JSON payload over HTTP using ``requests``.
- The sample dataset deliberately contains missing values (``null``),
  out-of-range scores (e.g., ``-5``, ``108``), non-numeric strings (``"N/A"``),
  and booleans so data-validation and error-handling logic are exercised end to end.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse

# Ensure Matplotlib uses a writable cache directory when HOME is read-only.
os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "matplotlib-cache"))

import matplotlib

# Select non-interactive backend before importing pyplot so chart export works headless.
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import requests

from src.common import configure_logging, format_table

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SAMPLE_JSON = PROJECT_ROOT / "data" / "sample_student_scores.json"
DEFAULT_CHART_PATH = PROJECT_ROOT / "output" / "student_averages.png"


class SampleStudentAPIServer:
    """Context-managed local HTTP server serving sample student scores over REST."""

    def __init__(self, json_path: Path = DEFAULT_SAMPLE_JSON) -> None:
        self.json_path = json_path
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """Return full HTTP URL for the local sample scores endpoint."""
        if self._server is None:
            raise RuntimeError("Sample API server has not been started.")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/api/students/scores"

    def __enter__(self) -> "SampleStudentAPIServer":
        payload_bytes = self.json_path.read_bytes()

        class _ScoresHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path.rstrip("/") != "/api/students/scores":
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error": "Endpoint not found"}')
                    return

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload_bytes)))
                self.end_headers()
                self.wfile.write(payload_bytes)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                logger.debug("Sample API HTTP: " + format, *args)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _ScoresHandler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        logger.info("Started local sample REST API at %s (source: %s)", self.url, self.json_path.name)
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


def fetch_student_scores_from_api(
    api_url: str,
    timeout: int = 10,
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """Fetch student score records from an HTTP REST API endpoint."""
    http_client = session or requests.Session()
    close_session = session is None
    # Bypass system HTTP_PROXY for local loopback requests so local endpoints connect directly.
    if urlparse(api_url).hostname in {"127.0.0.1", "localhost", "::1"}:
        http_client.trust_env = False
    try:
        logger.info("Fetching student score data from %s", api_url)
        response = http_client.get(api_url, headers={"Accept": "application/json"}, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.exceptions.Timeout as exc:
        raise RuntimeError(f"Student API request timed out after {timeout}s: {exc}") from exc
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        raise RuntimeError(f"Student API returned HTTP error ({status}): {exc}") from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"Network error fetching student scores: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"Student API returned invalid JSON: {exc}") from exc
    finally:
        if close_session:
            http_client.close()

    if isinstance(payload, dict) and isinstance(payload.get("students"), list):
        raw_students = payload["students"]
    elif isinstance(payload, list):
        raw_students = payload
    else:
        raise ValueError("Unexpected JSON payload: expected list or object with 'students' list.")

    return [item for item in raw_students if isinstance(item, dict)]


def _parse_valid_score(raw_value: Any) -> float | None:
    """Validate that a score is a finite number in [0.0, 100.0] (excluding booleans)."""
    # bool is a subclass of int in Python, so reject it explicitly.
    if isinstance(raw_value, bool) or raw_value is None:
        return None
    try:
        score = float(raw_value)
    except (TypeError, ValueError):
        return None
    if math.isnan(score) or math.isinf(score) or not (0.0 <= score <= 100.0):
        return None
    return score


def process_student_scores(
    raw_students: Sequence[dict[str, Any]],
) -> tuple[pd.DataFrame, float, float, int]:
    """Validate scores, compute per-student averages, and compute overall class average.

    Returns:
        (dataframe_of_valid_students, class_average_of_student_means,
         weighted_score_average, total_invalid_scores_skipped)
    """
    processed_rows: list[dict[str, Any]] = []
    all_valid_scores: list[float] = []
    total_invalid_scores = 0

    for idx, entry in enumerate(raw_students, start=1):
        student_id = str(entry.get("student_id") or f"S{idx:03d}").strip()
        raw_name = entry.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            logger.warning("Skipping student record #%d (%s): missing or blank name.", idx, student_id)
            continue
        name = " ".join(raw_name.split())

        raw_scores = entry.get("scores")
        valid_scores: list[float] = []

        if isinstance(raw_scores, dict):
            score_items = list(raw_scores.items())
        elif isinstance(raw_scores, list):
            score_items = [(f"test_{i + 1}", val) for i, val in enumerate(raw_scores)]
        else:
            logger.warning("Student %s (%s) has missing/invalid 'scores' container.", name, student_id)
            score_items = []

        for subject, raw_val in score_items:
            parsed = _parse_valid_score(raw_val)
            if parsed is None:
                total_invalid_scores += 1
                logger.warning(
                    "Invalid/missing score ignored for %s (%s) [%s=%r].",
                    name,
                    student_id,
                    subject,
                    raw_val,
                )
            else:
                valid_scores.append(parsed)

        if not valid_scores:
            logger.warning(
                "Excluding student %s (%s) from averages: zero valid scores available.",
                name,
                student_id,
            )
            continue

        student_avg = sum(valid_scores) / len(valid_scores)
        all_valid_scores.extend(valid_scores)
        processed_rows.append(
            {
                "student_id": student_id,
                "name": name,
                "valid_scores": len(valid_scores),
                "average_score": round(student_avg, 2),
            }
        )

    if not processed_rows:
        raise ValueError("No valid student score records remain after validation.")

    df = pd.DataFrame(processed_rows)
    df = df.sort_values(by="average_score", ascending=False).reset_index(drop=True)

    class_avg_student_means = round(float(df["average_score"].mean()), 2)
    weighted_class_avg = round(sum(all_valid_scores) / len(all_valid_scores), 2)

    return df, class_avg_student_means, weighted_class_avg, total_invalid_scores


def generate_scores_chart(
    df: pd.DataFrame,
    class_average: float,
    output_path: Path = DEFAULT_CHART_PATH,
    source_label: str = "Local Sample REST API (/api/students/scores)",
) -> Path:
    """Create and save a clean bar chart of student average scores vs. class average."""
    if df.empty:
        raise ValueError("Cannot generate chart from an empty student DataFrame.")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(10.5, 6.0), dpi=300)
    names = df["name"].tolist()
    averages = df["average_score"].tolist()

    colors = ["#1f6feb" if score >= class_average else "#6e7781" for score in averages]
    bars = ax.bar(names, averages, color=colors, edgecolor="#1b1f23", linewidth=0.7, width=0.62)

    ax.axhline(
        class_average,
        color="#cf222e",
        linestyle="--",
        linewidth=1.8,
        label=f"Class Average ({class_average:.2f})",
    )

    for bar, score in zip(bars, averages):
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            bar.get_height() + 1.5,
            f"{score:.1f}",
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
            color="#24292f",
            bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none", "alpha": 0.9},
            zorder=5,
        )

    fig.suptitle(
        "Student Average Test Scores vs. Class Average",
        fontsize=14,
        fontweight="bold",
        y=0.97,
    )
    ax.set_title(
        f"Source: {source_label} | Validated Students: {len(df)}",
        fontsize=9.5,
        color="#57606a",
        pad=12,
    )
    ax.set_xlabel("Student", fontsize=11, labelpad=10)
    ax.set_ylabel("Average Score (0 - 100)", fontsize=11, labelpad=10)
    ax.set_ylim(0, 108)
    ax.grid(axis="y", linestyle=":", alpha=0.55)
    ax.set_axisbelow(True)
    plt.xticks(rotation=25, ha="right", fontsize=9.5)
    ax.legend(loc="upper right", frameon=True)

    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(output_path, dpi=300)
    plt.close(fig)

    logger.info("Saved student average chart to %s", output_path)
    return output_path


def run_student_scores_pipeline(
    api_url: str | None = None,
    sample_json_path: Path = DEFAULT_SAMPLE_JSON,
    chart_path: Path = DEFAULT_CHART_PATH,
) -> dict[str, Any]:
    """Execute end-to-end student score API fetch, validation, stats, and PNG export."""
    if api_url:
        raw_students = fetch_student_scores_from_api(api_url)
        source_label = f"External API ({api_url})"
    else:
        with SampleStudentAPIServer(sample_json_path) as server:
            raw_students = fetch_student_scores_from_api(server.url)
        source_label = f"Local Sample REST API ({sample_json_path.name})"

    df, class_avg, weighted_avg, invalid_skipped = process_student_scores(raw_students)
    saved_chart = generate_scores_chart(df, class_avg, chart_path, source_label=source_label)

    table_rows = [
        [row["student_id"], row["name"], int(row["valid_scores"]), f"{row['average_score']:.2f}"]
        for _, row in df.iterrows()
    ]

    print("\n=== Task 2: Student Score Processing & Visualization ===")
    print(f"Data Source: {source_label}")
    print(
        f"Total API records: {len(raw_students)} | Valid students plotted: {len(df)} | "
        f"Invalid/missing scores ignored: {invalid_skipped}"
    )
    print(
        f"Overall Class Average (mean of student averages): {class_avg:.2f} | "
        f"Weighted Score Average: {weighted_avg:.2f}"
    )
    print(format_table(["ID", "Student Name", "Valid Tests", "Average Score"], table_rows))
    print(f"Chart saved to: {saved_chart}")

    return {
        "total_records": len(raw_students),
        "valid_students": len(df),
        "invalid_scores_ignored": invalid_skipped,
        "class_average": class_avg,
        "weighted_average": weighted_avg,
        "chart_path": str(saved_chart),
        "source_label": source_label,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for Task 2."""
    parser = argparse.ArgumentParser(
        description="Fetch student scores from an API, compute averages, and export a bar chart."
    )
    parser.add_argument(
        "--api-url",
        default=None,
        help="Optional external student scores API URL. Defaults to built-in local sample REST API.",
    )
    parser.add_argument(
        "--sample-json",
        type=Path,
        default=DEFAULT_SAMPLE_JSON,
        help="Sample dataset served by the built-in local REST API when --api-url is omitted.",
    )
    parser.add_argument(
        "--chart-path",
        type=Path,
        default=DEFAULT_CHART_PATH,
        help="Destination path for the generated PNG bar chart.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for Task 2."""
    configure_logging()
    args = build_arg_parser().parse_args(argv)
    try:
        run_student_scores_pipeline(
            api_url=args.api_url,
            sample_json_path=args.sample_json,
            chart_path=args.chart_path,
        )
        return 0
    except Exception as exc:
        logger.error("Task 2 failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
