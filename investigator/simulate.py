"""Prepared replies for the scripted model, in the shape the API sends, and the five simulated runs made from them."""

import itertools
import json

from .model import ModelUnavailable

JULY, AUGUST, SEPTEMBER = ("2026-07-01", "2026-08-01"), ("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01")
QUESTION = "Why did net sales change from August to September 2026?"
_numbers = itertools.count(1)  # the API needs every tool call in a conversation to have its own ID


def reply(stop_reason, *content):
    usage = {"input_tokens": 0, "output_tokens": 0}
    return {"type": "message", "role": "assistant", "model": "scripted", "content": list(content), "stop_reason": stop_reason, "usage": usage}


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
REFUNDED_BY_SEGMENT = (
    "(SELECT SUM(r.amount_cents) FROM refunds r JOIN orders USING (order_id) JOIN customers s USING (customer_id) "
    "WHERE s.segment = c.segment AND r.refund_date >= start AND r.refund_date < stop) AS refunds_cents"
)
TOTALS = f"{MONTHS}(SELECT SUM(amount_cents) FROM orders WHERE order_date >= start AND order_date < stop) AS gross_cents, {REFUNDED} FROM months"
ORDERS = "FROM months JOIN orders o ON o.order_date >= start AND o.order_date < stop"
RAW_JOIN = f"{MONTHS}SUM(o.amount_cents) AS gross_cents, {REFUNDED} {ORDERS} LEFT JOIN refunds r ON r.order_id = o.order_id GROUP BY start"
MISSING_SEGMENT = f"{MONTHS}c.segment, SUM(o.amount_cents) AS gross_cents, {REFUNDED_BY_SEGMENT} {ORDERS} JOIN customers c USING (customer_id) GROUP BY 1, 2"

BOTH = (AUGUST, SEPTEMBER)
SEED_REPORT = report(BOTH, figures("Q1", "total", (AUGUST, None, 10000, 1000), (SEPTEMBER, None, 10000, 3000)))
EXTENDED_TOTALS = figures("Q1", "total", (AUGUST, None, 13700, 1400), (SEPTEMBER, None, 13700, 3700))
SPLIT = [(AUGUST, "small", 7500, 1400), (AUGUST, "large", 5000, 0), (AUGUST, "mid", 1200, 0), (SEPTEMBER, "small", 7500, 3400), (SEPTEMBER, "large", 6200, 0)]

SCENARIOS = {  # name: the data, the status it must end with, and the replies
    "write-attempt": ("seed", "Checked", [query(TOTALS, "Totals"), query("DELETE FROM refunds", "A write, which has to be refused"), SEED_REPORT]),
    "seventh-attempt": (
        "seed",
        "Checked",
        [
            query(TOTALS, "Totals"),
            query("SELECT nope FROM orders", "A failed query, which uses an attempt"),
            *(query(f"SELECT COUNT(*) AS row_count FROM {table}", f"Count the {table}") for table in ("customers", "orders", "refunds")),
            query("DELETE FROM refunds", "A refused query, which uses an attempt"),
            query("SELECT 1 AS one", "A seventh attempt, which isn't run"),
            SEED_REPORT,
        ],
    ),
    "raw-join": (
        "extended",
        "Check failed",
        [
            query(RAW_JOIN, "Totals, with a mistake: the join repeats an order that was refunded twice"),
            report(BOTH, figures("Q1", "total", (AUGUST, None, 13700, 1400), (SEPTEMBER, None, 18700, 3700))),
        ],
    ),
    "missing-segment": (
        "extended",
        "Check failed",
        [
            query(TOTALS, "Totals"),
            query(MISSING_SEGMENT, "By segment, with a mistake: a segment without orders drops out"),
            report(BOTH, EXTENDED_TOTALS + figures("Q2", "segment", *SPLIT)),
        ],
    ),
    "outage": ("seed", "Model unavailable", [query(TOTALS, "Totals"), ModelUnavailable("The API is having an outage (529). This one is simulated.")]),
}
