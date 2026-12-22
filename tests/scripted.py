"""Helpers that prepare replies for the scripted model, in the shape the API sends."""

import itertools
import json

from investigator.simulate import QUESTION, reply  # noqa: F401  the tests take both from here

JULY, AUGUST, SEPTEMBER = ("2026-07-01", "2026-08-01"), ("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01")
_numbers = itertools.count(1)  # the API needs every tool call in a conversation to have its own ID


def call(sql, purpose="A prepared query"):
    return {"type": "tool_use", "id": f"toolu_{next(_numbers)}", "name": "run_query", "input": {"sql": sql, "purpose": purpose}}


def query(sql, purpose="A prepared query"):
    return reply("tool_use", call(sql, purpose))


def figure(measure, period, level, group, cents, query_id="Q1", column=None):
    start, end = period
    place = {"measure": measure, "start": start, "end": end, "level": level, "group": group}
    return {**place, "amount_cents": cents, "query_id": query_id, "column": column or f"{measure}_cents"}


def figures(query_id, level, *rows):
    """Both measures for each row of (period, group, gross, refunds)."""
    return [figure(measure, period, level, group, cents, query_id) for period, group, *both in rows for measure, cents in zip(("gross", "refunds"), both)]


def report(periods, figures, **changes):
    """A reply that holds a report. `changes` replaces any of its fields."""
    fields = {
        "reading": {"metric": "net", "periods": [{"start": start, "end": end} for start, end in periods], "assumptions": []},
        "figures": figures,
        "other_figures": [],
        "partial_levels": [],
        "explanation": [{"sentence": "Refunds rose while gross stayed level.", "measure": "refunds"}],
        "unknowns": [{"unknown": "No reason for a refund is recorded.", "evidence": "Refund reason codes", "topic": "reasons"}],
        "next_check": "Collect a reason with each refund.",
    }
    return reply("end_turn", {"type": "text", "text": json.dumps({**fields, **changes})})


MONTHS = "WITH months(start, stop) AS (VALUES ('2026-08-01', '2026-09-01'), ('2026-09-01', '2026-10-01')) SELECT start, "
REFUNDED = "(SELECT SUM(amount_cents) FROM refunds WHERE refund_date >= start AND refund_date < stop) AS refunds_cents"
TOTALS = f"{MONTHS}(SELECT SUM(amount_cents) FROM orders WHERE order_date >= start AND order_date < stop) AS gross_cents, {REFUNDED} FROM months"

BOTH = (AUGUST, SEPTEMBER)
SEED_REPORT = report(BOTH, figures("Q1", "total", (AUGUST, None, 10000, 1000), (SEPTEMBER, None, 10000, 3000)))
