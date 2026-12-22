"""The starter files are unchanged (D1), and the extended copy can be rebuilt (D2)."""

import contextlib
import hashlib
import json
import sqlite3
from pathlib import Path

from data.build_extended import build

ROOT = Path(__file__).resolve().parents[1]
SEED_FOLDER = ROOT / "data" / "seed"
EXTENDED = ROOT / "data" / "extended.sqlite"
TABLES = ("customers", "orders", "refunds")


def read_rows(path):
    with contextlib.closing(sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)) as connection:
        return {table: set(connection.execute(f"SELECT * FROM {table}")) for table in TABLES}


def test_starter_files_match_the_recorded_hashes():
    recorded = json.loads((ROOT / "expected" / "seed_hashes.json").read_text(encoding="utf-8"))
    found = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in SEED_FOLDER.iterdir()}
    assert found == recorded


def test_rebuilding_gives_the_same_rows(tmp_path):
    build(tmp_path / "rebuilt.sqlite")
    assert read_rows(tmp_path / "rebuilt.sqlite") == read_rows(EXTENDED)


def test_extended_data_keeps_every_seed_row():
    seed, extended = read_rows(SEED_FOLDER / "seed.sqlite"), read_rows(EXTENDED)
    assert all(seed[table] <= extended[table] for table in TABLES)
    assert [len(extended[table]) for table in TABLES] == [5, 13, 8]


def test_refunds_never_exceed_or_predate_their_order():
    rows = read_rows(EXTENDED)
    orders = {order_id: (date, cents) for order_id, _, date, cents in rows["orders"]}
    refunded = dict.fromkeys(orders, 0)
    for _, order_id, date, cents in rows["refunds"]:
        refunded[order_id] += cents
        assert date >= orders[order_id][0]
    assert all(refunded[order_id] <= cents for order_id, (_, cents) in orders.items())
