"""Check, with a real key, that the API accepts the tool, the report schema and the effort setting together.

Run it with `python -m investigator.live_check`. It asks for one query, answers it with the real query
tool, and reads the report. Every reply is saved in runs/live-check.json, even when the check fails.
"""

import json
import sys

from . import config
from .files import write_json
from .loop import run_queries, said_by_model
from .model import LiveModel, ModelUnavailable, RequestRejected, build_request, last_text
from .query_tool import QueryTool
from .schemas import read_report

SAVED = config.RUNS / "live-check.json"
QUESTION = "Why did net sales change from August to September 2026?"


def check(model, record):
    """Return the report, or None if there wasn't a good one. `record` keeps every request and reply."""
    schema = (config.ROOT / "data" / "seed" / "schema.sql").read_text(encoding="utf-8")
    system = (config.ROOT / "prompts" / "live-check.md").read_text(encoding="utf-8").strip().format(schema=schema)
    messages = [{"role": "user", "content": QUESTION}]
    tool = QueryTool(config.DATABASES["seed"])
    for number in range(1, config.LIVE_CHECK_CALLS + 1):
        request = build_request(system, messages)
        record["requests"].append(request)
        reply = model.reply(request)
        record["replies"].append(reply)
        print(f"Reply {number}: {reply['stop_reason']}")

        if reply["stop_reason"] == "tool_use":
            messages += [said_by_model(reply), {"role": "user", "content": run_queries(reply, tool)}]
        elif reply["stop_reason"] == "end_turn":
            report, problems = read_report(last_text(reply))
            if not problems and tool.log:
                return report
            print("\n".join(problems or ["The model reported without calling the tool, so the tool wasn't tested."]))
        elif reply["stop_reason"] != "schema_enforcement_failed":
            return None
        # A bad report is left out of the conversation, and the same request is sent again.
    return None


def main(model=None, saved=SAVED):
    sys.stdout.reconfigure(encoding="utf-8")
    record = {"model": config.MODEL_ID, "effort": config.EFFORT, "requests": [], "replies": [], "report": None}
    try:
        record["report"] = check(model or LiveModel(), record)
    except (ModelUnavailable, RequestRejected) as error:
        unavailable = isinstance(error, ModelUnavailable)
        print(f"Model unavailable: {error}" if unavailable else error)
        return 3 if unavailable else 1
    finally:
        if record["replies"]:
            write_json(saved, record)
    if record["report"] is None:
        print(f"No report matched the schema. The replies are in {saved}")
        return 1
    print(json.dumps(record["report"], indent=2, ensure_ascii=False))
    print("The report matches the schema.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
