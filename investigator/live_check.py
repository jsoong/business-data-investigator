"""Check, with a real key, that the API accepts the tool, the report schema and the effort setting together.

Run it with `python -m investigator.live_check`. It asks for one query, answers it with a result
worked out by metrics.py, and reads the report. The model's SQL isn't run, because this checks the
API, not the query tool. Every reply is saved in runs/live-check.json, even when the check fails.
"""

import json
import sys

from . import config
from .metrics import figure
from .model import LiveModel, ModelUnavailable, RequestRejected, build_request, last_text
from .schemas import read_report

SAVED = config.RUNS / "live-check.json"
MONTHS = (("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01"))
SYSTEM = """You explain changes in sales from a SQLite database. Amounts are whole US cents.
Gross counts orders by order_date, and refunds count by refund_date. Net is gross minus refunds.

{schema}
First call run_query once, for total gross and total refunds in each period. Then write the report
from its result, without another query. Report only the totals, and never report net or a change."""
QUESTION = "Why did net sales change from August to September 2026?"


def tool_result(call, query_id):
    """An answer to the model's call, in the shape the real query tool returns."""
    database = config.DATABASES["seed"]
    rows = [[start, *(figure(database, measure, start, end, "total", None) for measure in ("gross", "refunds"))] for start, end in MONTHS]
    result = {
        "query_id": query_id,
        "status": "worked",
        "columns": ["period_start", "gross_cents", "refunds_cents"],
        "rows": rows,
        "error": None,
        "attempts_left": config.QUERY_ATTEMPTS - int(query_id[1:]),
    }
    return {"type": "tool_result", "tool_use_id": call["id"], "content": json.dumps(result)}


def check(model, record):
    """Return the report, or None if there wasn't a good one. `record` keeps every request and reply."""
    schema = (config.ROOT / "data" / "seed" / "schema.sql").read_text(encoding="utf-8")
    system = SYSTEM.format(schema=schema)
    messages = [{"role": "user", "content": QUESTION}]
    queries = 0
    for number in range(1, config.LIVE_CHECK_CALLS + 1):
        request = build_request(system, messages)
        record["requests"].append(request)
        reply = model.reply(request)
        record["replies"].append(reply)
        print(f"Reply {number}: {reply['stop_reason']}")

        if reply["stop_reason"] == "tool_use":
            results = []
            for call in (block for block in reply["content"] if block["type"] == "tool_use"):
                queries += 1
                results.append(tool_result(call, f"Q{queries}"))
            messages += [{"role": "assistant", "content": reply["content"]}, {"role": "user", "content": results}]
        elif reply["stop_reason"] == "end_turn":
            report, problems = read_report(last_text(reply))
            if not problems and queries:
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
    except ModelUnavailable as error:
        print(f"Model unavailable: {error}")
        return 3
    except RequestRejected as error:
        print(error)
        return 1
    finally:
        if record["replies"]:
            saved.parent.mkdir(exist_ok=True)
            saved.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    if record["report"] is None:
        print(f"No report matched the schema. The replies are in {saved}")
        return 1
    print(json.dumps(record["report"], indent=2, ensure_ascii=False))
    print("The report matches the schema.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
