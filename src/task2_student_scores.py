"""Task 2: Fetch student scores over HTTP, compute averages, and save a bar chart."""

import logging
import math
import os
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "matplotlib-cache"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import requests

from src.common import setup_logging

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_JSON = ROOT / "data" / "sample_student_scores.json"
CHART_PATH = ROOT / "output" / "student_averages.png"


@contextmanager
def local_sample_api(json_path=SAMPLE_JSON):
    """Serve sample_student_scores.json over a local HTTP endpoint for testing."""
    payload = Path(json_path).read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/api/students/scores":
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/api/students/scores"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def fetch_scores(api_url, session=None):
    client = session or requests.Session()
    if urlparse(api_url).hostname in {"127.0.0.1", "localhost"}:
        client.trust_env = False  # Avoid proxy interference on local loopback calls.
    try:
        resp = client.get(api_url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    finally:
        if session is None:
            client.close()
    return data["students"] if isinstance(data, dict) else data


def clean_score(val):
    """Return float score in [0, 100], rejecting None, text, and bool values."""
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if not (math.isnan(num) or math.isinf(num)) and 0 <= num <= 100 else None


def calculate_averages(students):
    rows = []
    invalid_count = 0

    for entry in students:
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        raw_scores = entry.get("scores", {})
        items = raw_scores.items() if isinstance(raw_scores, dict) else enumerate(raw_scores)

        valid = []
        for _, raw_val in items:
            score = clean_score(raw_val)
            if score is None:
                invalid_count += 1
            else:
                valid.append(score)

        if not valid:
            logging.warning("Skipping %s: no valid scores.", name.strip())
            continue

        rows.append({"name": name.strip(), "tests": len(valid), "average": round(sum(valid) / len(valid), 2)})

    if not rows:
        raise ValueError("No valid student records found.")

    df = pd.DataFrame(rows).sort_values("average", ascending=False).reset_index(drop=True)
    class_avg = round(float(df["average"].mean()), 2)
    return df, class_avg, invalid_count


def save_bar_chart(df, class_avg, out_path=CHART_PATH):
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(10, 5.8), dpi=300)

    bar_colors = ["#1f6feb" if avg >= class_avg else "#6e7781" for avg in df["average"]]
    bars = ax.bar(df["name"], df["average"], color=bar_colors, edgecolor="#1b1f23", width=0.6)
    ax.axhline(class_avg, color="#cf222e", linestyle="--", linewidth=1.8, label=f"Class Average ({class_avg:.2f})")

    for bar, avg in zip(bars, df["average"]):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 1.5,
            f"{avg:.1f}",
            ha="center",
            fontsize=9,
            fontweight="bold",
            bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none", "alpha": 0.9},
        )

    ax.set_title("Student Average Test Scores vs. Class Average", fontsize=13, fontweight="bold", pad=12)
    ax.set_xlabel("Student")
    ax.set_ylabel("Average Score (0 - 100)")
    ax.set_ylim(0, 108)
    ax.grid(axis="y", linestyle=":", alpha=0.5)
    plt.xticks(rotation=25, ha="right")
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def main():
    setup_logging()
    try:
        with local_sample_api() as url:
            students = fetch_scores(url)
        df, class_avg, invalid_count = calculate_averages(students)
        save_bar_chart(df, class_avg)

        print(f"\nStudents plotted: {len(df)} | Invalid scores ignored: {invalid_count} | Class Average: {class_avg:.2f}")
        print(df.to_string(index=False))
        print(f"Saved chart -> {CHART_PATH}")
        return 0
    except Exception as err:
        logging.error("Task 2 failed: %s", err)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
