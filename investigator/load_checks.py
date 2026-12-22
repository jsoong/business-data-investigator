"""Read every row and stop if one breaks a rule. SQLite doesn't enforce links or number types by default."""

import contextlib
import sqlite3
from datetime import date
from pathlib import Path
from typing import NamedTuple


class BadData(Exception):
    """A row breaks a rule, so no figure from this database can be trusted."""


class Order(NamedTuple):
    order_id: str
    customer_id: str
    date: str
    cents: int


class Refund(NamedTuple):
    refund_id: str
    order_id: str
    date: str
    cents: int


class Records(NamedTuple):
    segments: dict[str, str]  # by customer ID
    orders: dict[str, Order]  # by order ID
    refunds: list[Refund]
    warnings: list[str]


def load(database_path):
    """Return the checked rows, or raise BadData naming the first row that breaks a rule."""
    records = _read(database_path)
    for problem in _problems(records):
        raise BadData(problem)
    records.warnings.extend(_warnings(records))
    return records


def is_date(text):
    """True for a real date written YYYY-MM-DD. Python alone would also accept 20260801."""
    try:
        return date.fromisoformat(text).isoformat() == text
    except (TypeError, ValueError):
        return False


def _read(database_path):
    address = Path(database_path).resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(address, uri=True)) as connection:
        segments = dict(connection.execute("SELECT customer_id, segment FROM customers"))
        orders = [Order(*row) for row in connection.execute("SELECT order_id, customer_id, order_date, amount_cents FROM orders")]
        refunds = [Refund(*row) for row in connection.execute("SELECT refund_id, order_id, refund_date, amount_cents FROM refunds")]
    return Records(segments, {order.order_id: order for order in orders}, refunds, [])


def _problems(records):
    """Yield each broken rule. A later check can rely on the earlier ones, because the load stops at the first."""
    for order in records.orders.values():
        yield from _value_problems(f"Order {order.order_id}", order)
        if order.customer_id not in records.segments:
            yield f"Order {order.order_id} belongs to customer {order.customer_id}, who isn't in the customers table."
    for refund in records.refunds:
        yield from _value_problems(f"Refund {refund.refund_id}", refund)
        if refund.order_id not in records.orders:
            yield f"Refund {refund.refund_id} belongs to order {refund.order_id}, which isn't in the orders table."

    refunded = dict.fromkeys(records.orders, 0)
    for refund in records.refunds:
        refunded[refund.order_id] += refund.cents
    for order in records.orders.values():
        if refunded[order.order_id] > order.cents:
            yield f"Order {order.order_id} has {refunded[order.order_id]} cents of refunds, more than its {order.cents} cents."


def _value_problems(name, row):
    if not is_date(row.date):
        yield f"{name} has the date {row.date!r}, which isn't a real date written YYYY-MM-DD."
    if type(row.cents) is not int or row.cents < 0:
        yield f"{name} has the amount {row.cents!r}, which isn't a whole number of cents, zero or more."


def _warnings(records):
    for refund in records.refunds:
        order = records.orders[refund.order_id]
        if refund.date < order.date:
            yield f"Refund {refund.refund_id} is dated {refund.date}, before its order {order.order_id} on {order.date}."
