# AccuKnox Assignment 1 — Python & SQLite

Three Python scripts covering REST API ingestion, data validation, Matplotlib visualization, and SQLite persistence.

## Structure

- `src/task1_books_api.py` — Fetches book metadata from the Open Library Search API and stores unique rows in `data/books.db`.
- `src/task2_student_scores.py` — Fetches student test scores from a local sample REST endpoint (`data/sample_student_scores.json`), filters invalid scores, computes averages with Pandas, and saves `output/student_averages.png`.
- `src/task3_csv_to_sqlite.py` — Validates `data/users_sample.csv` (`name`, `email`) and inserts unique users into `data/users.db`.
- `tests/` — Unit tests for all three tasks.

## Setup

```powershell
pip install -r requirements.txt
```

## Run Commands

```powershell
python -m src.task1_books_api
python -m src.task2_student_scores
python -m src.task3_csv_to_sqlite
python -m unittest discover -s tests -v
```

## Assumptions & Notes

- **Task 1:** Uses the public Open Library Search API (`openlibrary.org/search.json`). Missing authors default to `"Unknown Author"`, missing years are stored as `NULL`, and a `dedup_key` prevents duplicate rows even when `publication_year` is `NULL`.
- **Task 2:** Standard public placeholder APIs do not provide student exam scores, so Task 2 serves `data/sample_student_scores.json` over a temporary local HTTP server (`127.0.0.1`) rather than claiming sample data came from an external service.
- **Task 3:** Emails are normalized to lowercase before checking the `UNIQUE` constraint in SQLite.
