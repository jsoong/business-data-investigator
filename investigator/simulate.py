"""Simulated runs, from the replies prepared in simulated_replies.json, and a deliberate mistake to set beside the right totals."""

import json
from pathlib import Path

from .files import read_json
from .metrics import MEASURES, figure, net
from .model import ModelUnavailable
from .query_tool import run_query

QUESTION = "Why did net sales change from August to September 2026?"
SCENARIOS = read_json(Path(__file__).with_name("simulated_replies.json"))
RAW_JOIN = Path(__file__).with_name("raw_join.sql").read_text(encoding="utf-8")


def reply(stop_reason, *content):
    """A reply in the shape the API sends."""
    usage = {"input_tokens": 0, "output_tokens": 0}
    return {"type": "message", "role": "assistant", "model": "scripted", "content": list(content), "stop_reason": stop_reason, "usage": usage}


def prepared(replies):
    """Turn each prepared item into a query, a report or an outage."""
    for number, item in enumerate(replies, 1):
        if "unavailable" in item:
            yield ModelUnavailable(item["unavailable"])
        elif "sql" in item:
            yield reply("tool_use", {"type": "tool_use", "id": f"toolu_{number}", "name": "run_query", "input": item})
        else:
            yield reply("end_turn", {"type": "text", "text": json.dumps(item)})


def raw_join(database):
    """Gross, refunds and net for each month, by a raw join and by the right sums. The join counts an order once per refund."""
    months = []
    for start, end, *wrong in run_query(database, RAW_JOIN)["rows"]:
        right = [figure(database, measure, start, end, "total", None) for measure in MEASURES]
        months.append({"start": start, "end": end, "raw_join": [*wrong, net(*wrong)], "right": [*right, net(*right)]})
    changes = {name: [after - before for before, after in zip(months[0][name], months[-1][name])] for name in ("raw_join", "right")}
    return {"sql": RAW_JOIN, "months": months, "changes": changes}
