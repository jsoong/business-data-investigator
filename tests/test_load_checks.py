"""Bad data stops the load and names the row (D3, T7)."""

import contextlib
import shutil
import sqlite3

import pytest

from investigator.config import DATABASES
from investigator.load_checks import BadData, load
from investigator.metrics import figure

BROKEN = {
    "order without a customer": ("INSERT INTO orders VALUES ('O99', 'C99', '2026-08-01', 100)", "Order O99"),
    "refund without an order": ("INSERT INTO refunds VALUES ('RF99', 'O99', '2026-08-01', 100)", "Refund RF99"),
    "text in an order amount": ("UPDATE orders SET amount_cents = 'fifty' WHERE order_id = 'O2'", "Order O2"),
    "text in a refund amount": ("UPDATE refunds SET amount_cents = 'ten' WHERE refund_id = 'RF1'", "Refund RF1"),
    "part of a cent": ("UPDATE orders SET amount_cents = 10.5 WHERE order_id = 'O2'", "Order O2"),
    "negative amount": ("UPDATE refunds SET amount_cents = -1 WHERE refund_id = 'RF2'", "Refund RF2"),
    "impossible date": ("UPDATE orders SET order_date = '2026-02-30' WHERE order_id = 'O3'", "Order O3"),
    "date without dashes": ("UPDATE refunds SET refund_date = '20260820' WHERE refund_id = 'RF1'", "Refund RF1"),
    "date with a time": ("UPDATE orders SET order_date = '2026-09-05 10:00' WHERE order_id = 'O3'", "Order O3"),
    "refunds above their order": ("UPDATE refunds SET amount_cents = 4001 WHERE refund_id = 'RF2'", "Order O3"),
}


@pytest.fixture
def change(tmp_path):
    """Copy the seed, run one statement on the copy with SQLite's own checks off, and return its path."""

    def changed(sql):
        path = tmp_path / "changed.sqlite"
        shutil.copyfile(DATABASES["seed"], path)
        with contextlib.closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("PRAGMA ignore_check_constraints = ON")
            connection.execute(sql)
        return path

    return changed


@pytest.mark.parametrize("name", BROKEN)
def test_a_broken_rule_stops_the_load_and_names_the_row(change, name):
    sql, row = BROKEN[name]
    path = change(sql)
    with pytest.raises(BadData, match=rf"^{row} "):
        load(path)
    with pytest.raises(BadData):  # so no figure can come from it either
        figure(path, "gross", "2026-08-01", "2026-09-01", "total", None)


@pytest.mark.parametrize("dataset", DATABASES)
def test_supplied_and_added_rows_load_without_warnings(dataset):
    assert load(DATABASES[dataset]).warnings == []


def test_refunds_equal_to_their_order_are_allowed(change):
    load(change("UPDATE refunds SET amount_cents = 4000 WHERE refund_id = 'RF2'"))


def test_a_refund_before_its_order_warns_and_continues(change):
    records = load(change("UPDATE refunds SET refund_date = '2026-08-04' WHERE refund_id = 'RF1'"))
    assert len(records.warnings) == 1
    assert "RF1" in records.warnings[0]
    assert len(records.refunds) == 3
