"""Prepared replies for the scripted model, in the shape the API sends."""

import itertools
import json

JULY, AUGUST, SEPTEMBER = ("2026-07-01", "2026-08-01"), ("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01")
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
