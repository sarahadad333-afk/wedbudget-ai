"""
בסיס הנתונים של WedBudget AI (SQLite).

למה בסיס נתונים ולא קבצי CSV:
  - אילוצים: בסיס הנתונים עצמו דוחה שורה לא תקינה (מחיר שלילי, ספק שלא קיים, סטטוס לא מוכר).
  - הרשאות: הכלים שרק קוראים פותחים חיבור לקריאה בלבד (mode=ro), כך שגם אם יהיה באג
    או הוראה זדונית, בסיס הנתונים ידחה כל ניסיון כתיבה מהם.
  - כתיבה אחת בלבד: record_expense_decision, ורק אחרי לחיצה על "אשר" בממשק.

קבצי ה-CSV ב-data/ הם נתוני הזרע (seed) שנוצרים ב-data/generate.py.
הקובץ data/wedbudget.db נבנה מהם אוטומטית בפעם הראשונה שצריך אותו (או עם python db.py --reset).
הוא לא נכנס ל-git, כי הוא תוצר ולא מקור.

באפליקציה לכל מבקר יש בסיס נתונים משלו (visitor_dir), שנבנה מאותם קבצי CSV בתיקייה זמנית.
כך הוצאה שמבקר אחד אישר לא מופיעה אצל אחרים.

מבנה הטבלאות מופיע ב-SCHEMA למטה, וגם ב-CLAUDE.md.
"""
from __future__ import annotations

import csv
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

DB_NAME = "wedbudget.db"
# bump when SCHEMA changes: an older database file is rebuilt from the seed CSV files
SCHEMA_VERSION = 4

SCHEMA = """
CREATE TABLE budget_plan (
    category        TEXT PRIMARY KEY,
    planned_amount  INTEGER NOT NULL CHECK (planned_amount > 0)
);

CREATE TABLE vendors (
    vendor_id         TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    category          TEXT NOT NULL REFERENCES budget_plan(category),
    region            TEXT NOT NULL CHECK (region IN ('north','haifa','center','jerusalem','south')),
    price             REAL NOT NULL CHECK (price > 0),
    price_type        TEXT NOT NULL CHECK (price_type IN ('fixed','per_guest')),
    review_count      INTEGER NOT NULL CHECK (review_count >= 0),
    positive_reviews  INTEGER NOT NULL CHECK (positive_reviews >= 0 AND positive_reviews <= review_count),
    package_desc      TEXT,
    avg_rating        REAL NOT NULL CHECK (avg_rating BETWEEN 1 AND 5),
    years_experience  INTEGER NOT NULL CHECK (years_experience >= 0),
    style             TEXT NOT NULL CHECK (style IN ('classic','modern','boho','rustic','luxury','minimalist','mediterranean','not_relevant')),
    kosher            TEXT NOT NULL CHECK (kosher IN ('none','regular','mehadrin','not_relevant')),
    max_guests        INTEGER CHECK (max_guests IS NULL OR max_guests > 0),
    deposit_pct       INTEGER NOT NULL CHECK (deposit_pct BETWEEN 0 AND 100),
    cancellation      TEXT NOT NULL CHECK (cancellation IN ('flexible','moderate','strict')),
    includes          TEXT,
    highlight         TEXT
);

CREATE TABLE expenses (
    expense_id       TEXT PRIMARY KEY,
    category         TEXT NOT NULL REFERENCES budget_plan(category),
    vendor_id        TEXT REFERENCES vendors(vendor_id),       -- a vendor from the market data, or
    external_vendor  TEXT CHECK (external_vendor IS NULL OR length(trim(external_vendor)) > 0),
                                                               -- a vendor the couple found themselves
    amount           INTEGER NOT NULL CHECK (amount > 0),
    date             TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('signed','deposit','paid','approved_by_user')),
    CHECK ((vendor_id IS NULL) <> (external_vendor IS NULL))  -- exactly one of the two
);

CREATE INDEX idx_vendors_category ON vendors(category);
CREATE INDEX idx_expenses_category ON expenses(category);
"""

# CSV file -> table (the CSV files are the seed data from data/generate.py)
SEED_FILES = {"budget_plan.csv": "budget_plan", "vendors_market.csv": "vendors", "expenses.csv": "expenses"}


def db_path(data_dir: Path) -> Path:
    return Path(data_dir) / DB_NAME


def build(data_dir: Path, reset: bool = False, seed_dir: Path | None = None) -> Path:
    """
    Create data_dir/wedbudget.db from the seed CSV files (only if missing, unless reset=True).
    The CSV files are read from seed_dir, or from data_dir itself when it is not given.
    """
    seed_dir = Path(seed_dir or data_dir)
    path = db_path(data_dir)
    if path.exists() and not reset:
        if _version(path) == SCHEMA_VERSION:
            return path
        reset = True   # built by an older version of the code
    if path.exists():
        path.unlink()
    tmp = path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.executescript(SCHEMA)
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        for file_name, table in SEED_FILES.items():
            with (seed_dir / file_name).open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            if not rows:
                continue
            cols = list(rows[0].keys())
            con.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                            [[r[c] if r[c] != "" else None for c in cols] for r in rows])   # empty cell -> NULL
        con.commit()
    finally:
        con.close()
    tmp.replace(path)
    return path


# ---------------------------------------------------------------- one database per visitor

VISITOR_IDLE_SECONDS = 12 * 60 * 60     # a visitor's database that was not used for this long is deleted
_visitors_root: tempfile.TemporaryDirectory | None = None    # deleted when the app stops
_visitors_lock = threading.Lock()


def visitor_dir(seed_dir: Path, visitor_id: str) -> Path:
    """
    The private data folder of one visitor, with a clean database built from the seed CSV files on first use.
    The id comes from the browser, so the folder name is a hash of it (never a path the visitor can choose).
    """
    global _visitors_root
    with _visitors_lock:     # two clicks of the same visitor must not build the same file twice
        if _visitors_root is None:
            _visitors_root = tempfile.TemporaryDirectory(prefix="wedbudget_visitors_", ignore_cleanup_errors=True)
        root = Path(_visitors_root.name)
        folder = root / hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()[:32]
        if not folder.exists():
            _remove_idle_visitors(root)
            folder.mkdir()
        build(folder, seed_dir=seed_dir)
        os.utime(folder)     # "last used", for _remove_idle_visitors
        return folder


def _remove_idle_visitors(root: Path) -> None:
    limit = time.time() - VISITOR_IDLE_SECONDS
    for folder in root.iterdir():
        if folder.stat().st_mtime < limit:
            shutil.rmtree(folder, ignore_errors=True)


def _version(path: Path) -> int:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def connect_readonly(data_dir: Path) -> sqlite3.Connection:
    """Read-only connection: any INSERT/UPDATE/DELETE through it fails with 'readonly database'."""
    path = build(data_dir)
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def connect_write(data_dir: Path) -> sqlite3.Connection:
    """Read-write connection with foreign keys on. Used ONLY by record_expense_decision."""
    path = build(data_dir)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def select(data_dir: Path, sql: str, params: tuple = ()) -> list[dict]:
    """Run a read query on a read-only connection and return a list of dicts."""
    con = connect_readonly(data_dir)
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


if __name__ == "__main__":
    # python db.py          -> build data/wedbudget.db if it does not exist
    # python db.py --reset  -> rebuild it from the CSV files (deletes decisions recorded in the app)
    here = Path(__file__).resolve().parent / "data"
    p = build(here, reset="--reset" in sys.argv)
    counts = {t: select(here, f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in SEED_FILES.values()}
    print(f"{p}: {counts}")
