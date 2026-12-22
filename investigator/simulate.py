"""Simulated runs. Their replies are prepared in simulated_replies.json, to show what the app does with each kind."""

import json
from pathlib import Path

from .model import ModelUnavailable

QUESTION = "Why did net sales change from August to September 2026?"
SCENARIOS = json.loads(Path(__file__).with_name("simulated_replies.json").read_text(encoding="utf-8"))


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
