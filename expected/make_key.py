"""Work out expected/answer_key.json from the raw rows, before any app code exists.

Run it with `python expected/make_key.py`. It shares no code with investigator/, and SQL only reads
the rows: every sum is plain Python. The rules are in data/seed/domain.md.
"""

import contextlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY_FILE = ROOT / "expected" / "answer_key.json"
DATABASES = {
    "seed": ROOT / "data" / "seed" / "seed.sqlite",
    "extended": ROOT / "data" / "extended.sqlite",
}


def read_rows(path):
    with contextlib.closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        return (
            connection.execute("SELECT customer_id, segment FROM customers ORDER BY rowid").fetchall(),
            connection.execute("SELECT order_id, customer_id, order_date, amount_cents FROM orders ORDER BY rowid").fetchall(),
            connection.execute("SELECT order_id, refund_date, amount_cents FROM refunds ORDER BY rowid").fetchall(),
        )


def month_key(month, customers, orders, refunds):
    segment_of = dict(customers)
    customer_of = {order_id: customer_id for order_id, customer_id, _, _ in orders}

    # Every group starts at zero, so one with no records this month still appears.
    total = {"all": {"gross": 0, "refunds": 0}}
    segments = {segment: {"gross": 0, "refunds": 0} for _, segment in customers}
    by_customer = {customer_id: {"gross": 0, "refunds": 0} for customer_id, _ in customers}
    by_order = {order_id: {"refunds": 0} for order_id, _, _, _ in orders}

    def add(measure, customer_id, cents):
        for group in (total["all"], segments[segment_of[customer_id]], by_customer[customer_id]):
            group[measure] += cents

    for _, customer_id, order_date, cents in orders:
        if order_date[:7] == month:
            add("gross", customer_id, cents)
    for order_id, refund_date, cents in refunds:
        if refund_date[:7] == month:  # the refund's own date, not the order's
            add("refunds", customer_of[order_id], cents)
            by_order[order_id]["refunds"] += cents

    for level in (total, segments, by_customer):
        for group in level.values():
            group["net"] = group["gross"] - group["refunds"]
    return {"total": total, "segment": segments, "customer": by_customer, "order": by_order}


def dataset_key(path):
    customers, orders, refunds = read_rows(path)
    months = {row[2][:7] for row in orders} | {row[1][:7] for row in refunds}
    return {month: month_key(month, customers, orders, refunds) for month in sorted(months)}


def build_key():
    return {name: dataset_key(path) for name, path in DATABASES.items()}


if __name__ == "__main__":
    KEY_FILE.write_text(json.dumps(build_key(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {KEY_FILE}")
