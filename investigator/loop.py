"""The investigation loop: one question in, one finished run out. The code is the same for every model.

A run is a plain dict and the only state. A follow-up rebuilds its conversation from the saved runs
before it, so it works the same after a restart.
"""

import hashlib
import json
import time
from datetime import datetime, timezone

from . import config
from .metrics import recorded_dates
from .model import ModelUnavailable, RequestRejected, build_request, last_text
from .query_tool import QueryTool, file_hash
from .schemas import read_report

INCOMPLETE = "Incomplete"
UNAVAILABLE = "Model unavailable"
INVALID_REPORT = "Invalid report"

CUT_SHORT = {
    "max_tokens": f"The model's reply was cut off at the limit of {config.MAX_TOKENS:,} tokens.",
    "refusal": "The model declined to answer.",
    "model_context_window_exceeded": "The conversation grew too long for the model.",
    "pause_turn": "The model paused before it finished.",
}


class CannotAsk(Exception):
    """This follow-up can't be asked. The message says why."""


class Stopped(Exception):
    """The question ended without a usable report. It holds the run's status and the reason."""


def ask(question, model, data=config.DEFAULT_DATA, parents=(), settings=None):
    """Answer one question and return its run, ready to save.

    `parents` holds the conversation's earlier runs, oldest first. A follow-up stays on their database
    and sends their settings and messages again, unchanged. A replay passes the saved request as
    `settings`, so a later prompt can't change an old run.
    """
    started = time.perf_counter()
    parent = parents[-1] if parents else None
    data = parent["data"] if parent else data
    database = config.DATABASES[data]
    dates = recorded_dates(database)
    tool = QueryTool(database)
    if parent:
        settings, messages = _continue(parent, database)
        tool.log = [query for run in parents for query in run["queries"]]
        tool.new_question()
        messages.append({"role": "user", "content": f"Follow-up question: {question}"})
    else:
        settings = settings or build_request(config.SYSTEM_PROMPT.read_text(encoding="utf-8"), [])
        covered = f"Its records run from {dates[0]} to {dates[-1]}." if dates else "It holds no records."
        messages = [{"role": "user", "content": f"Dataset: {data}. {covered}\n\nQuestion: {question}"}]

    run = _new_run(question, data, model.mode, parent, settings)
    try:
        run["report"] = _investigate(model, settings, messages, tool, run["exchanges"])
    except Stopped as stop:
        run["status"], run["reason"] = stop.args
    except ModelUnavailable as error:
        run["status"], run["reason"] = UNAVAILABLE, str(error)
    except RequestRejected as error:  # a mistake in the app, so waiting for the API won't help
        run["status"], run["reason"] = INCOMPLETE, str(error)
    run.update(tool.record(), tokens=_tokens(run["exchanges"]), seconds=round(time.perf_counter() - started, 1))
    return run


def _continue(parent, database):
    """The settings and messages of the conversation so far."""
    if not parent["report"]:
        raise CannotAsk("The earlier question ended without a report, so there is nothing to follow up. Ask it again first.")
    if file_hash(database) != parent["database_hash_after"]:
        raise CannotAsk("The database has changed since the earlier answer, so a follow-up could contradict it. Ask a new question instead.")
    last = parent["exchanges"][-1]
    return last["request"], [*last["request"]["messages"], _said_by_model(last["reply"])]


def _new_run(question, data, mode, parent, settings):
    """Every field of a saved run, in the order a reader wants them."""
    return {
        "id": None,
        "question": question,
        "data": data,
        "mode": mode,
        "parent": parent and parent["id"],
        "asked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": None,
        "reason": None,
        "answer": None,
        "checks": [],
        "figures": [],
        "report": None,
        "queries": [],
        "database_hash_before": None,
        "database_hash_after": None,
        "model": {"id": settings["model"], "max_tokens": settings["max_tokens"], "effort": settings["output_config"]["effort"]},
        "prompt_hash": hashlib.sha256(settings["system"].encode()).hexdigest(),
        "code_version": None,
        "tokens": None,
        "seconds": None,
        "exchanges": [],
    }


def _investigate(model, settings, messages, tool, exchanges):
    """Call the model until it reports, and return the report. Raises Stopped if it can't."""
    calls, chances = config.MODEL_CALLS, config.EXTRA_REPORT_CHANCES
    while calls:
        calls -= 1
        reply = _call(model, {**settings, "messages": list(messages)}, exchanges)
        stop = reply["stop_reason"]
        if stop == "tool_use":
            messages += [_said_by_model(reply), {"role": "user", "content": _run_queries(reply, tool)}]
            continue
        if stop not in ("end_turn", "schema_enforcement_failed"):
            raise Stopped(INCOMPLETE, CUT_SHORT.get(stop, f"The model stopped for a reason this app doesn't know: {stop}."))

        report, problems = read_report(last_text(reply)) if stop == "end_turn" else (None, ["The API couldn't make it match the schema."])
        if not problems:
            return report
        if not chances:
            raise Stopped(INVALID_REPORT, f"The report's format was wrong, and so was the next try. {problems[0]}")
        chances, calls = chances - 1, calls + 1  # the extra chance isn't one of the nine calls
        # The bad reply stays out of the messages, so the next request is identical.
    raise Stopped(INCOMPLETE, f"The model used all {config.MODEL_CALLS} calls without giving a report.")


def _call(model, request, exchanges):
    """Send one request, and keep it with its reply or its error."""
    exchange = {"request": request}
    exchanges.append(exchange)
    try:
        exchange["reply"] = model.reply(request)
    except (ModelUnavailable, RequestRejected) as error:
        exchange["error"] = {"type": type(error).__name__, "message": str(error)}
        raise
    return exchange["reply"]


def _run_queries(reply, tool):
    """Answer every tool call in a reply, refused ones included."""
    results = []
    for call in (block for block in reply["content"] if block["type"] == "tool_use"):
        result = tool.run(str(call["input"].get("sql", "")), str(call["input"].get("purpose", "")))
        results.append({"type": "tool_result", "tool_use_id": call["id"], "content": json.dumps(result, ensure_ascii=False)})
    return results


def _said_by_model(reply):
    return {"role": "assistant", "content": reply["content"]}


def _tokens(exchanges):
    usage = [exchange["reply"].get("usage") or {} for exchange in exchanges if "reply" in exchange]
    return {kind: sum(part.get(f"{kind}_tokens") or 0 for part in usage) for kind in ("input", "output")}
