"""Shared utilities for logging, SQLite database connections, and table formatting."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Sequence


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure root logger once with a consistent timestamped format."""
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)
    root_logger.setLevel(level)
    return root_logger


def get_sqlite_connection(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection, creating parent directories if needed."""
    path = Path(db_path)
    if str(db_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def format_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Format tabular data into a clean ASCII table without external dependencies."""
    str_headers = [str(h) for h in headers]
    str_rows = [["" if cell is None else str(cell) for cell in row] for row in rows]

    widths = [len(h) for h in str_headers]
    for row in str_rows:
        for idx, cell in enumerate(row):
            if idx < len(widths):
                widths[idx] = max(widths[idx], len(cell))

    def _format_row(cells: Sequence[str]) -> str:
        padded = [
            (cells[i] if i < len(cells) else "").ljust(widths[i])
            for i in range(len(widths))
        ]
        return "| " + " | ".join(padded) + " |"

    separator = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    lines = [separator, _format_row(str_headers), separator]
    if str_rows:
        lines.extend(_format_row(row) for row in str_rows)
    else:
        empty_msg = "(no records)"
        total_inner = sum(widths) + 3 * max(len(widths) - 1, 0)
        lines.append("| " + empty_msg.ljust(total_inner) + " |")
    lines.append(separator)
    return "\n".join(lines)
