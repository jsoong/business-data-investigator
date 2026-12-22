"""The investigation loop on the scripted model: stop reasons, limits, follow-ups and what each request holds."""

import copy
import json

import pytest

from investigator import config
from investigator.loop import CannotAsk, ask
from investigator.model import ModelUnavailable, RequestRejected, ScriptedModel, build_request
from investigator.simulate import AUGUST, SEPTEMBER, call, figure, query, reply, report

QUESTION = "Why did net sales change from August to September 2026?"
MONTHS = "WITH m(start, stop) AS (VALUES ('2026-08-01', '2026-09-01'), ('2026-09-01', '2026-10-01')) "
TOTALS = query(
    MONTHS + "SELECT start, (SELECT SUM(amount_cents) FROM orders WHERE order_date >= start AND order_date < stop) AS gross_cents, "
    "(SELECT SUM(amount_cents) FROM refunds WHERE refund_date >= start AND refund_date < stop) AS refunds_cents FROM m"
)
FIGURES = [
    figure(measure, period, "total", None, cents)
    for measure, period, cents in [("gross", AUGUST, 10000), ("gross", SEPTEMBER, 10000), ("refunds", AUGUST, 1000), ("refunds", SEPTEMBER, 3000)]
]
GOOD = report([AUGUST, SEPTEMBER], FIGURES)
BAD_FORMAT = reply("end_turn", {"type": "text", "text": '{"reading": '})
FAILED_FORMAT = reply("schema_enforcement_failed", call("DELETE FROM refunds"))


def run(*replies, **options):
    return ask(QUESTION, ScriptedModel(replies), **options)


def results(message):
    return [json.loads(part["content"]) for part in message["content"]]


def test_the_first_message_gives_the_dataset_its_dates_and_the_question():
    first = run(TOTALS, GOOD)["exchanges"][0]["request"]
    [message] = first["messages"]
    assert message["role"] == "user"
    for part in ("Dataset: seed", "2026-08-05 to 2026-09-21", QUESTION):
        assert part in message["content"]
    assert first == build_request(config.SYSTEM_PROMPT.read_text(encoding="utf-8"), [message])


def test_one_query_at_a_time_and_each_request_adds_to_the_last():
    finished = run(TOTALS, TOTALS, GOOD)
    requests = [exchange["request"] for exchange in finished["exchanges"]]
    assert [len(request["messages"]) for request in requests] == [1, 3, 5]
    for earlier, later in zip(requests, requests[1:]):
        assert later["messages"][: len(earlier["messages"])] == earlier["messages"]
        assert {**later, "messages": None} == {**earlier, "messages": None}
    [answer] = results(requests[1]["messages"][2])
    assert (answer["query_id"], answer["rows"]) == ("Q1", [["2026-08-01", 10000, 1000], ["2026-09-01", 10000, 3000]])


def test_two_calls_in_one_reply_get_two_results_even_if_one_is_refused():
    calls = [call("SELECT 1 AS a"), call("DELETE FROM refunds")]
    finished = run(reply("tool_use", *calls), GOOD)
    answers = finished["exchanges"][1]["request"]["messages"][-1]
    assert [part["tool_use_id"] for part in answers["content"]] == [part["id"] for part in calls]
    assert [answer["status"] for answer in results(answers)] == ["worked", "refused"]


def test_a_tool_call_without_sql_is_answered_as_a_failed_attempt():
    broken = {**call(""), "input": {}}
    assert [attempt["status"] for attempt in run(reply("tool_use", broken), GOOD)["queries"]] == ["failed"]


@pytest.mark.parametrize(
    "stop, words",
    [
        ("max_tokens", "cut off"),
        ("refusal", "declined"),
        ("model_context_window_exceeded", "too long"),
        ("pause_turn", "paused"),
        ("something_new", "something_new"),
    ],
)
def test_every_other_stop_reason_ends_as_incomplete_and_nothing_in_the_reply_is_used(stop, words):
    finished = run(TOTALS, reply(stop, call("SELECT 1 AS a"), *GOOD["content"]), GOOD)
    assert (finished["status"], finished["report"]) == ("Incomplete", None)
    assert words in finished["reason"]
    assert (len(finished["queries"]), len(finished["exchanges"])) == (1, 2)


def test_the_report_comes_from_the_last_text_block():
    unfinished = {"type": "text", "text": '{"reading": '}
    assert run(TOTALS, reply("end_turn", unfinished, *GOOD["content"]))["report"] == json.loads(GOOD["content"][0]["text"])


def test_a_model_that_never_reports_ends_as_incomplete_after_nine_calls():
    finished = run(*[TOTALS] * 20)
    assert (finished["status"], len(finished["exchanges"])) == ("Incomplete", 9)
    assert [attempt["status"] for attempt in finished["queries"]] == ["worked"] * 6 + ["over_limit"] * 3


@pytest.mark.parametrize("bad", [BAD_FORMAT, FAILED_FORMAT], ids=["wrong shape", "schema_enforcement_failed"])
def test_a_failed_format_is_discarded_and_the_same_request_is_sent_again(bad):
    finished = run(TOTALS, bad, GOOD)
    requests = [exchange["request"] for exchange in finished["exchanges"]]
    assert requests[2] == requests[1]
    assert finished["exchanges"][1]["reply"] == bad  # kept in the file, though not in the conversation
    assert len(finished["queries"]) == 1  # its tool call didn't run
    assert finished["report"]


def test_a_second_failed_format_ends_as_invalid_report():
    finished = run(TOTALS, BAD_FORMAT, FAILED_FORMAT, GOOD)
    assert (finished["status"], finished["report"], len(finished["exchanges"])) == ("Invalid report", None, 3)


def test_the_extra_chance_is_not_one_of_the_nine_calls():
    assert run(*[TOTALS] * 8, BAD_FORMAT, GOOD)["report"]
    assert run(*[TOTALS] * 8, BAD_FORMAT, TOTALS, GOOD)["status"] == "Incomplete"


@pytest.mark.parametrize("error, status", [(ModelUnavailable("An outage."), "Model unavailable"), (RequestRejected("Bad schema."), "Incomplete")])
def test_an_api_error_ends_the_question_and_keeps_the_queries(error, status):
    finished = run(TOTALS, error, GOOD)
    assert (finished["status"], finished["reason"]) == (status, str(error))
    assert len(finished["queries"]) == 1
    assert finished["exchanges"][-1]["error"] == {"type": type(error).__name__, "message": str(error)}


def test_a_follow_up_sends_the_first_conversation_again_and_gets_six_new_attempts():
    first = {**run(TOTALS, TOTALS, GOOD), "id": "first"}
    before = copy.deepcopy(first)
    second = ask("Which segments were behind it?", ScriptedModel([TOTALS, GOOD]), parents=[first])
    last, request = first["exchanges"][-1], second["exchanges"][0]["request"]
    kept = [*last["request"]["messages"], {"role": "assistant", "content": last["reply"]["content"]}]
    assert request["messages"][:-1] == kept
    assert "Which segments were behind it?" in request["messages"][-1]["content"]
    assert {**request, "messages": None} == {**last["request"], "messages": None}
    assert [(attempt["query_id"], attempt["attempts_left"]) for attempt in second["queries"]] == [("Q3", 5)]
    assert second["parent"] == "first"
    assert first == before


def test_a_follow_up_keeps_the_prompt_its_conversation_started_with(tmp_path, monkeypatch):
    first = run(TOTALS, GOOD)
    (tmp_path / "new.md").write_text("New rules", encoding="utf-8")
    monkeypatch.setattr(config, "SYSTEM_PROMPT", tmp_path / "new.md")
    second = run(TOTALS, GOOD, parents=[first])
    assert second["prompt_hash"] == first["prompt_hash"] != run(TOTALS, GOOD)["prompt_hash"]


def test_a_question_that_ended_without_a_report_has_no_follow_up():
    with pytest.raises(CannotAsk, match="without a report"):
        run(TOTALS, GOOD, parents=[run(TOTALS, reply("refusal"))])
