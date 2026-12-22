"""Build data/extended.sqlite: a copy of the seed plus the rows listed in ai-workflow/build-spec.md.

Run it with `python data/build_extended.py`. It replaces the file and never writes to the seed.
"""

import contextlib
import shutil
import sqlite3
from pathlib import Path

DATA = Path(__file__).resolve().parent
SEED = DATA / "seed" / "seed.sqlite"
EXTENDED = DATA / "extended.sqlite"

CUSTOMERS = [
    ("C3", "small"),
    ("C4", "small"),
    ("C5", "mid"),
]

# order, customer, date, cents. The spec says why each row is there.
ORDERS = [
    ("O5", "C3", "2026-07-01", 3000),
    ("O6", "C2", "2026-07-15", 4000),
    ("O7", "C3", "2026-08-01", 1250),
    ("O8", "C4", "2026-08-12", 1250),
    ("O9", "C5", "2026-08-14", 1200),
    ("O10", "C3", "2026-09-01", 1000),
    ("O11", "C4", "2026-09-12", 1500),
    ("O12", "C2", "2026-09-15", 1200),
    ("O13", "C4", "2026-10-01", 2000),
]

# refund, order, date, cents
REFUNDS = [
    ("RF4", "O5", "2026-07-01", 300),
    ("RF5", "O5", "2026-08-01", 400),
    ("RF6", "O7", "2026-09-01", 400),
    ("RF7", "O10", "2026-10-01", 500),
    ("RF8", "O9", "2026-09-16", 300),
]


def build(target=EXTENDED):
    shutil.copyfile(SEED, target)
    with contextlib.closing(sqlite3.connect(target)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")  # off by default, and a bad link should stop the build
        connection.executemany("INSERT INTO customers VALUES (?, ?)", CUSTOMERS)
        connection.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", ORDERS)
        connection.executemany("INSERT INTO refunds VALUES (?, ?, ?, ?)", REFUNDS)


if __name__ == "__main__":
    build()
    print(f"Wrote {EXTENDED}")
