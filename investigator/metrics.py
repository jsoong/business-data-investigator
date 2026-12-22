"""The metric definitions, and the recalculation that every answer is checked against.

The rules come from data/seed/domain.md. Every sum is plain Python on the raw rows, so a mistake in
a query can't repeat itself here.
"""

from .load_checks import is_date, load

MEASURES = ("gross", "refunds")
LEVELS = ("total", "segment", "customer", "order")
DEFINITIONS = {  # the same rules in words, for the page and the exports
    "Gross sales": "Orders, added up by order date.",
    "Refunds": "Refunds, added up by refund date. Each belongs to the segment and customer of the order it refunds.",
    "Net sales": "Gross sales minus refunds. Plain “sales” means this.",
    "Periods": "UTC dates. The start date is included and the end date is excluded.",
    "Units": "Amounts are stored and compared in whole US cents, and shown in dollars.",
}


def figure(database_path, measure, start, end, level, group):
    """Whole cents of one measure for one group. `group` is None for the total."""
    found = amounts(database_path, measure, start, end, level)
    if group not in found:  # returning 0 would confirm a made-up group
        raise ValueError(f"The records have no {level} called {group!r}.")
    return found[group]


def amounts(database_path, measure, start, end, level):
    """Whole cents of one measure for every group, from `start` up to but not including `end`. Groups with nothing get 0.

    Gross counts an order on its order date. A refund counts on its own date, and belongs to the
    segment and customer of the order it refunds.
    """
    if measure not in MEASURES or level not in LEVELS:
        raise ValueError(f"There is no {measure!r} figure at level {level!r}.")
    if not (is_date(start) and is_date(end) and start < end):
        raise ValueError(f"{start!r} to {end!r} isn't a period. Both must be YYYY-MM-DD, and the end is excluded.")
    records = load(database_path)
    if measure == "gross":
        entries = [(order, order.date, order.cents) for order in records.orders.values()]
    else:
        entries = [(records.orders[refund.order_id], refund.date, refund.cents) for refund in records.refunds]
    groups = {"total": [None], "segment": records.segments.values(), "customer": records.segments, "order": records.orders}[level]
    sums = dict.fromkeys(groups, 0)
    for order, day, cents in entries:
        if start <= day < end:
            group = {"total": None, "segment": records.segments[order.customer_id], "customer": order.customer_id, "order": order.order_id}[level]
            sums[group] += cents
    return sums


def net(gross, refunds):
    """Gross minus refunds, for the same group and period. It can be negative, and unknown if either is."""
    return None if gross is None or refunds is None else gross - refunds


def recorded_dates(database_path, start="0001-01-01", end="9999-12-31"):
    """The dates in a period that have an order or a refund, in order. An empty list means nothing is recorded."""
    records = load(database_path)
    days = {row.date for row in (*records.orders.values(), *records.refunds)}
    return sorted(day for day in days if start <= day < end)
