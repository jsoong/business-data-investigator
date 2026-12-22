"""The metric definitions, and the recalculation that every answer is checked against.

The rules come from data/seed/domain.md. Every sum is plain Python on the raw rows, so a mistake in
a query can't repeat itself here.
"""

from .load_checks import is_date, load

MEASURES = ("gross", "refunds")
LEVELS = ("total", "segment", "customer", "order")


def figure(database_path, measure, start, end, level, group):
    """Whole cents of one measure for one group, from `start` up to but not including `end`.

    Gross counts an order on its order date. A refund counts on its own date, and belongs to the
    segment and customer of the order it refunds. `group` is None for the total.
    """
    records = load(database_path)
    _check_request(records, measure, start, end, level, group)
    if measure == "gross":
        entries = [(order, order.date, order.cents) for order in records.orders.values()]
    else:
        entries = [(records.orders[refund.order_id], refund.date, refund.cents) for refund in records.refunds]
    return sum(cents for order, day, cents in entries if start <= day < end and _group_of(records, order, level) == group)


def net(database_path, start, end, level, group):
    """Gross minus refunds, in whole cents. It can be negative."""
    gross, refunds = (figure(database_path, measure, start, end, level, group) for measure in MEASURES)
    return gross - refunds


def recorded_dates(database_path, start="0001-01-01", end="9999-12-31"):
    """The dates in a period that have an order or a refund, in order. An empty list means nothing is recorded."""
    records = load(database_path)
    days = {row.date for row in (*records.orders.values(), *records.refunds)}
    return sorted(day for day in days if start <= day < end)


def _group_of(records, order, level):
    return {
        "total": None,
        "segment": records.segments[order.customer_id],
        "customer": order.customer_id,
        "order": order.order_id,
    }[level]


def _check_request(records, measure, start, end, level, group):
    """Raise ValueError for a figure that doesn't exist. Returning 0 would confirm a made-up group."""
    if measure not in MEASURES or level not in LEVELS:
        raise ValueError(f"There is no {measure!r} figure at level {level!r}.")
    if not (is_date(start) and is_date(end) and start < end):
        raise ValueError(f"{start!r} to {end!r} isn't a period. Both must be YYYY-MM-DD, and the end is excluded.")
    known = {
        "total": [None],
        "segment": records.segments.values(),
        "customer": records.segments,
        "order": records.orders,
    }[level]
    if group not in known:
        raise ValueError(f"The records have no {level} called {group!r}.")
