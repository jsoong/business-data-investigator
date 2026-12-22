"""The request settings, the live model's errors, the report's format and the live check, with no network (L1, L11)."""

import copy
import json

import httpx2
import pytest

from investigator import config, live_check
from investigator.loop import ask
from investigator.metrics import LEVELS, MEASURES
from investigator.model import LiveModel, ModelUnavailable, RequestRejected, build_request
from investigator.schemas import REPORT_SCHEMA, RUN_QUERY_TOOL, read_report

PERIODS = [{"start": "2026-08-01", "end": "2026-09-01"}, {"start": "2026-09-01", "end": "2026-10-01"}]
REPORT = {
    "reading": {"metric": "net", "periods": PERIODS, "assumptions": []},
    "figures": [
        {"measure": "refunds", **PERIODS[1], "level": "total", "group": None, "amount_cents": 3000, "query_id": "Q1", "column": "refunds_cents"}
    ],
    "other_figures": [],
    "partial_levels": [],
    "explanation": [{"sentence": "Refunds rose while gross stayed level.", "measure": "refunds"}],
    "unknowns": [{"unknown": "Why refunds rose", "evidence": "Refund reason codes", "topic": "refund reasons"}],
    "next_check": "Look at the order that was refunded twice.",
}
THINKING = {"type": "thinking", "thinking": "", "signature": "made-up"}
CALL = {"type": "tool_use", "id": "toolu_1", "name": "run_query", "input": {"sql": "SELECT SUM(amount_cents) AS gross_cents FROM orders", "purpose": "Totals"}}


def reply(stop_reason, *content):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": config.MODEL_ID,
        "content": list(content),
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def text(value):
    return {"type": "text", "text": value}


QUERY = reply("tool_use", THINKING, CALL)
GOOD_REPORT = reply("end_turn", text('{"unfinished": '), text(json.dumps(REPORT)))
FAILED_FORMAT = reply("schema_enforcement_failed")


@pytest.fixture
def api(monkeypatch):
    """A live model on a fake network. It returns the model and the list of requests it received."""
    monkeypatch.setenv(config.API_KEY_NAME, "<your-key>")
    monkeypatch.setattr("time.sleep", lambda seconds: None)  # the SDK waits between its retries

    def build(*responses):
        sent, waiting = [], list(responses)

        def answer(request):
            sent.append(request)
            response = waiting.pop(0) if len(waiting) > 1 else waiting[0]
            if isinstance(response, type):
                raise response("made-up failure", request=request)
            status, body = response if isinstance(response, tuple) else (200, response)
            return httpx2.Response(status, json=body)

        return LiveModel(httpx2.Client(transport=httpx2.MockTransport(answer))), sent

    return build


def error(status, kind, message):
    return status, {"type": "error", "error": {"type": kind, "message": message}}


def objects(schema):
    """Every object schema inside a schema."""
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            yield schema
        for value in schema.values():
            yield from objects(value)


def keywords(schema):
    yield from schema.keys()
    for part in [*schema.get("properties", {}).values(), *([schema["items"]] if "items" in schema else [])]:
        yield from keywords(part)


def test_the_request_holds_the_agreed_settings():
    request = build_request("rules", [{"role": "user", "content": "why?"}])
    assert request == {
        "model": config.MODEL_ID,
        "max_tokens": 16000,
        "system": "rules",
        "messages": [{"role": "user", "content": "why?"}],
        "tools": [RUN_QUERY_TOOL],
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": REPORT_SCHEMA}},
    }
    assert RUN_QUERY_TOOL["strict"] is True
    assert set(RUN_QUERY_TOOL["input_schema"]["properties"]) == {"sql", "purpose"}


@pytest.mark.parametrize("schema", [REPORT_SCHEMA, RUN_QUERY_TOOL["input_schema"]], ids=["report", "tool"])
def test_schemas_use_only_what_the_api_accepts(schema):
    assert set(keywords(schema)) <= {"type", "properties", "required", "additionalProperties", "items", "enum", "format", "description"}
    for part in objects(schema):
        assert part["additionalProperties"] is False
        assert part["required"] == list(part["properties"])


def test_the_report_schema_names_the_same_measures_and_levels_as_the_metrics():
    figure = REPORT_SCHEMA["properties"]["figures"]["items"]["properties"]
    assert (figure["measure"]["enum"], figure["level"]["enum"]) == (list(MEASURES), list(LEVELS))


def test_a_good_report_has_no_problems():
    assert read_report(json.dumps(REPORT)) == (REPORT, [])


@pytest.mark.parametrize(
    "path, value, problem",
    [
        (["next_check"], None, "report.next_check isn't string"),
        (["figures", 0, "amount_cents"], 30.5, "report.figures[0].amount_cents isn't integer"),
        (["figures", 0, "amount_cents"], True, "report.figures[0].amount_cents isn't integer"),
        (["figures", 0, "amount_cents"], float("nan"), "report.figures[0].amount_cents isn't integer"),
        (["figures", 0, "measure"], "net", "report.figures[0].measure isn't one of gross, refunds"),
        (["figures", 0, "start"], "2026-02-30", "report.figures[0].start isn't a real date written YYYY-MM-DD"),
        (["figures", 0, "end"], "2026-09-01", "report.figures[0].end isn't after its start"),
        (["reading", "periods"], [], "report.reading.periods is empty"),
        (["figures", 0, "note"], "x", "report.figures[0].note is not expected"),
        (["explanation"], REPORT["explanation"] * 5, "report.explanation has more than 4 items"),
    ],
)
def test_a_bad_report_says_what_is_wrong(path, value, problem):
    report = copy.deepcopy(REPORT)
    place = report
    for step in path[:-1]:
        place = place[step]
    place[path[-1]] = value
    assert read_report(json.dumps(report))[1] == [problem]


def test_an_amount_too_large_for_a_real_number_is_read_and_not_a_crash():
    big = copy.deepcopy(REPORT)
    big["figures"][0]["amount_cents"] = 10**400
    assert read_report(json.dumps(big)) == (big, [])


def test_a_missing_field_and_broken_json_are_problems():
    assert read_report(json.dumps({k: v for k, v in REPORT.items() if k != "unknowns"}))[1] == ["report.unknowns is missing"]
    assert read_report('{"reading": ')[0] is None
    assert read_report("")[1]


def test_a_reply_comes_back_exactly_as_the_api_sent_it(api):
    model, sent = api(QUERY)
    assert model.reply(build_request("rules", [])) == QUERY
    assert sent[0].extensions["timeout"]["read"] == config.API_TIMEOUT_SECONDS


def test_no_key_is_reported_before_anything_is_sent(api, monkeypatch):
    model, sent = api(QUERY)
    monkeypatch.delenv(config.API_KEY_NAME)
    with pytest.raises(ModelUnavailable, match="No API key"):
        model.reply(build_request("rules", []))
    assert sent == []


@pytest.mark.parametrize(
    "response, words",
    [
        (httpx2.ReadTimeout, "timed out"),
        (httpx2.ConnectError, "couldn't be reached"),
        (error(401, "authentication_error", "invalid key"), "key was rejected"),
        (error(402, "billing_error", "no credit"), "billing problem"),
        (error(429, "rate_limit_error", "slow down"), "rate limit"),
        (error(529, "overloaded_error", "busy"), "outage"),
    ],
)
def test_each_kind_of_outage_says_what_happened(api, response, words):
    model, _ = api(response)
    with pytest.raises(ModelUnavailable, match=words):
        model.reply(build_request("rules", []))


@pytest.mark.parametrize("body", [{"text": "<html>Sign in</html>", "headers": {"content-type": "text/html"}}, {"text": "{oops", "headers": {"content-type": "application/json"}}, {"json": {}}, {"json": []}])
def test_a_reply_that_is_not_the_apis_ends_as_model_unavailable(monkeypatch, body):
    monkeypatch.setenv(config.API_KEY_NAME, "<your-key>")
    model = LiveModel(httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(200, **body))))
    run = ask("Why did net sales change?", model)
    assert (run["status"], run["answer"], run["mode"]) == ("Model unavailable", None, "live")
    assert "in place of the API" in run["reason"]


def test_a_stuck_call_ends_the_question_as_model_unavailable(api):
    model, sent = api(httpx2.ReadTimeout)
    run = ask("Why did net sales change?", model)
    assert (run["status"], run["mode"]) == ("Model unavailable", "live")
    assert "timed out" in run["reason"]
    assert {request.extensions["timeout"]["read"] for request in sent} == {180}


def test_a_rejected_request_repeats_the_exact_error(api):
    model, sent = api(error(400, "invalid_request_error", "tools.0: 'nullable' is not allowed"))
    with pytest.raises(RequestRejected, match="tools.0: 'nullable' is not allowed"):
        model.reply(build_request("rules", []))
    assert len(sent) == 1


def run_check(api, tmp_path, *responses):
    model, sent = api(*responses)
    saved = tmp_path / "live-check.json"
    code = live_check.main(model, saved)
    record = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else None
    return code, record, [json.loads(request.content) for request in sent]


def test_live_check_sends_the_first_reply_back_unchanged_and_reads_the_report(api, tmp_path, capsys):
    code, record, sent = run_check(api, tmp_path, QUERY, GOOD_REPORT)
    assert code == 0
    assert (record["replies"], record["report"], record["requests"]) == ([QUERY, GOOD_REPORT], REPORT, sent)
    question, answer, results = sent[1]["messages"]
    assert [question] == sent[0]["messages"]
    assert answer == {"role": "assistant", "content": QUERY["content"]}
    assert results["content"][0]["tool_use_id"] == "toolu_1"
    assert json.loads(results["content"][0]["content"])["rows"] == [[20000]]
    printed = capsys.readouterr().out
    assert "Reply 1: tool_use" in printed and "Reply 2: end_turn" in printed and "matches the schema" in printed


def test_live_check_repeats_the_same_request_after_a_failed_format(api, tmp_path):
    code, record, sent = run_check(api, tmp_path, QUERY, FAILED_FORMAT, GOOD_REPORT)
    assert (code, len(record["replies"])) == (0, 3)
    assert sent[2] == sent[1]


@pytest.mark.parametrize(
    "responses, calls",
    [([QUERY, QUERY, QUERY, GOOD_REPORT], 3), ([GOOD_REPORT], 3), ([QUERY, reply("max_tokens")], 2), ([QUERY, reply("end_turn", text("{}"))], 3)],
    ids=["never reports", "never calls the tool", "cut off", "wrong shape"],
)
def test_live_check_fails_without_a_good_report(api, tmp_path, responses, calls):
    code, record, sent = run_check(api, tmp_path, *responses)
    assert (code, record["report"], len(sent)) == (1, None, calls)


def test_live_check_exit_codes_for_an_outage_and_a_rejected_request(api, tmp_path, capsys):
    code, record, _ = run_check(api, tmp_path, error(529, "overloaded_error", "busy"))
    assert (code, record) == (3, None)
    assert "outage" in capsys.readouterr().out.splitlines()[-1]
    code, record, _ = run_check(api, tmp_path, error(400, "invalid_request_error", "bad schema"))
    assert (code, record) == (1, None)
    assert "bad schema" in capsys.readouterr().out
