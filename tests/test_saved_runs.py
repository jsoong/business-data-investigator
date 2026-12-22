"""Saving, replay and the commands (S1–S4, T9). Nothing here uses a key or the network."""

import contextlib
import json
import shutil
import sqlite3

import pytest

from investigator import config, store
from investigator.cli import DEMO, main
from investigator.loop import ask
from investigator.model import LiveModel, ModelUnavailable, ScriptedModel
from investigator.simulate import SCENARIOS
from scripted import AUGUST, BOTH, QUESTION, SEED_REPORT, SEPTEMBER, TOTALS, figures, query, report

SEGMENTS = query(
    "SELECT substr(r.refund_date, 1, 7) AS month, c.segment, SUM(r.amount_cents) AS refunds_cents FROM refunds r JOIN orders USING (order_id) JOIN customers c USING (customer_id) GROUP BY 1, 2"
)
SMALL_REFUNDS = [item for item in figures("Q2", "segment", (AUGUST, "small", 0, 1000), (SEPTEMBER, "small", 0, 3000)) if item["measure"] == "refunds"]
FIRST = [query(TOTALS), SEGMENTS, SEED_REPORT]
FOLLOW_UP = [report(BOTH, SMALL_REFUNDS)]  # cites the first question's Q2, and no query of its own
OUTAGE = ModelUnavailable("The API is having an outage (529): busy")


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)


@pytest.fixture
def changed_seed(tmp_path, monkeypatch):
    """A function that changes one refund amount in a copy of the seed, and points the app at the copy."""

    def change():
        path = tmp_path / "seed.sqlite"
        shutil.copyfile(config.DATABASES["seed"], path)
        with contextlib.closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("UPDATE refunds SET amount_cents = amount_cents - 1 WHERE refund_id = 'RF3'")
        monkeypatch.setitem(config.DATABASES, "seed", path)

    return change


@pytest.fixture
def answers(monkeypatch):
    """Give the commands a scripted model in place of the live one. Each question gets the next list of replies."""

    def prepare(*questions):
        waiting = iter(questions)
        monkeypatch.setattr("investigator.cli.LiveModel", lambda: ScriptedModel(next(waiting)))

    return prepare


def save_conversation(runs):
    first = ask(QUESTION, ScriptedModel(FIRST))
    store.save(first, runs / "talk", "1")
    store.save(ask("Which segments?", ScriptedModel(FOLLOW_UP), parents=[first]), runs / "talk", "2")


# T9


@pytest.mark.parametrize("run", store.all_runs())
def test_every_saved_run_in_the_repo_replays_without_a_surprise(run):
    assert [found for found in store.replay(run) if not store.known_difference(run, found[0])] == []


def test_other_files_under_runs_are_not_taken_for_runs():
    assert set(store.all_runs()) >= {f"simulated/{name}" for name in SCENARIOS}
    assert not {"live-check", "known-differences"} & set(store.all_runs())


# Replay


def test_a_follow_up_replays_after_its_parent_and_can_cite_its_query(runs, capsys):
    save_conversation(runs)
    assert store.read("talk/2")["parent"] == "talk/1"
    assert store.replay("talk/2") == []
    assert main(["replay", "talk/2"]) == 0
    assert "Same: talk/1\nSame: talk/2\n" in capsys.readouterr().out


def test_one_changed_refund_fails_the_replay_in_rows_figures_and_checks(runs, changed_seed, capsys):
    save_conversation(runs)
    changed_seed()
    fields = {field for field, *_ in store.replay("talk/1")}
    assert {"status", "database_hash_before", "queries[0].rows[1][2]", "queries[1].rows[1][2]", "figures[3].recalculated", "checks[1].passed"} <= fields
    assert {"status", "database_hash_before"} <= {field for field, *_ in store.replay("talk/2")}  # its parent's totals no longer pass
    assert main(["replay", "--all"]) == 1
    assert "2 saved runs replayed, 2 with a difference." in capsys.readouterr().out


def test_an_edited_row_or_figure_in_a_saved_run_is_found(runs):
    save_conversation(runs)
    saved = store.read("talk/1")
    saved["queries"][0]["rows"][0][1] = 1
    saved["figures"][0]["amount_cents"] = 1
    store.save(saved, runs, "edited")
    assert [field for field, *_ in store.replay("edited")] == ["figures[0].amount_cents", "queries[0].rows[0][1]"]


def test_an_edited_copy_is_replayed_itself_and_not_the_run_it_was_copied_from(runs, tmp_path, capsys):
    save_conversation(runs)
    text = (runs / "talk" / "1.json").read_text(encoding="utf-8")
    copy = tmp_path / "copy.json"
    copy.write_text(text.replace("to $70.00", "to $75.00"), encoding="utf-8")  # only in the headline, which code wrote
    assert main(["replay", str(copy)]) == 1
    assert "amounts[1] was $75.00, now $70.00" in capsys.readouterr().out
    copy.write_text(text, encoding="utf-8")
    assert main(["replay", str(copy)]) == 0


def test_a_run_whose_parent_is_missing_fails_and_the_rest_still_replay(runs, capsys):
    save_conversation(runs)
    store.save(ask(QUESTION, ScriptedModel(FIRST)), runs, "zlast")
    (runs / "talk" / "1.json").unlink()
    assert main(["replay", "--all"]) == 1
    out = capsys.readouterr().out
    assert "There is no saved run called talk/1." in out and "DIFFERENT: talk/2\nSame: zlast" in out


def test_only_a_listed_difference_is_expected(runs, capsys):
    save_conversation(runs)
    saved = store.read("talk/1")
    saved["checks"][0]["passed"] = False
    store.save(saved, runs, "older")
    assert main(["replay", "older"]) == 1
    entry = {"run": "older", "field": "checks[0]", "commit": "abc1234", "reason": "Match used to reject 7500.0."}
    (runs / "known-differences.json").write_text(json.dumps([entry]), encoding="utf-8")
    assert main(["replay", "older"]) == 0
    assert "Expected since abc1234: Match used to reject 7500.0." in capsys.readouterr().out
    saved["status"] = "Incomplete"
    store.save(saved, runs, "older")
    assert main(["replay", "older"]) == 1


def test_a_later_prompt_does_not_change_how_an_old_run_replays(runs, tmp_path, monkeypatch):
    save_conversation(runs)
    (tmp_path / "new.md").write_text("New rules", encoding="utf-8")
    monkeypatch.setattr(config, "SYSTEM_PROMPT", tmp_path / "new.md")
    assert store.replay("talk/2") == []


def test_nothing_to_replay_is_not_a_pass(runs):
    assert main(["replay", "--all"]) == 1


# Saving


def test_a_saved_reply_loads_back_identical(runs):
    replies = json.loads((config.ROOT / "runs" / "live-check.json").read_text(encoding="utf-8"))["replies"]
    odd = {**replies[1], "content": [{"type": "text", "text": "“−” and half a character: \ud800"}]}
    run = ask(QUESTION, ScriptedModel([replies[0], *[odd] * 2]))
    saved = json.loads(store.save(run, runs).read_text(encoding="utf-8"))
    assert [exchange["reply"] for exchange in saved["exchanges"]] == [replies[0], odd, odd]
    assert saved == run


def test_an_id_does_not_depend_on_what_windows_says_about_a_file_being_written(runs, monkeypatch):
    """While another thread saves, Path.resolve can return the long form of a path, which isn't under runs/."""
    run = ask(QUESTION, ScriptedModel(FIRST))
    monkeypatch.setattr("pathlib.Path.resolve", lambda path, strict=False: type(path)(f"//?/{path}"))
    assert store.save(run, runs / "eval-t", "1-3") == runs / "eval-t" / "1-3.json"
    assert run["id"] == store.run_id(runs / "eval-t" / "1-3.json") == "eval-t/1-3"


def test_a_saved_run_holds_what_a_reader_needs_and_no_key(runs, monkeypatch):
    monkeypatch.setenv(config.API_KEY_NAME, "<your-key>")
    path = store.save(ask(QUESTION, ScriptedModel(FIRST)), runs)
    text = path.read_text(encoding="utf-8")
    assert "<your-key>" not in text and "x-api-key" not in text
    run = json.loads(text)
    assert run["id"] == path.stem and ":" not in path.name
    assert run["model"] == {"id": config.MODEL_ID, "max_tokens": 16000, "effort": "medium"}
    assert run["tokens"] == {"input": 0, "output": 0}
    for name in ("question", "status", "answer", "checks", "figures", "report", "queries", "asked_at", "seconds", "prompt_hash", "code_version", "database_hash_after", "mode"):
        assert run[name] is not None, name


# The commands


def test_ask_saves_its_run_and_a_follow_up_finds_it(runs, answers, capsys):
    answers(FIRST, FOLLOW_UP)
    assert main(["ask", QUESTION]) == 0
    [saved] = store.all_runs()
    assert str(runs / f"{saved}.json") in capsys.readouterr().out
    assert main(["ask", "Which segments?", "--data", "extended", "--parent", saved, "--out", str(runs / "later")]) == 0
    [later] = [run for run in store.all_runs() if run.startswith("later/")]
    assert (store.read(later)["parent"], store.read(later)["data"]) == (saved, "seed")


def test_without_a_key_a_live_question_is_saved_as_unavailable_and_never_answered(runs, capsys):
    assert main(["ask", QUESTION]) == 3
    assert capsys.readouterr().out.splitlines()[-1] == f"Model unavailable: No API key. Set {config.API_KEY_NAME} to ask a live question."
    [run] = map(store.read, store.all_runs())
    assert (run["status"], run["answer"], run["mode"]) == ("Model unavailable", None, "live")


@pytest.mark.parametrize("arguments", [["ask"], ["ask", " "], ["replay"], ["replay", "x", "--all"], ["ask", "x", "--data", "other"], []])
def test_a_wrong_call_exits_with_2(arguments):
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 2


def test_an_unknown_run_exits_with_2_and_an_impossible_follow_up_with_1(runs, answers, capsys):
    assert main(["replay", "nope"]) == main(["ask", "x", "--parent", "nope"]) == 2
    answers([query(TOTALS), OUTAGE], [])
    assert main(["ask", QUESTION, "--out", str(runs)]) == 3
    assert main(["ask", "x", "--parent", store.all_runs()[0]]) == 1
    assert "without a report" in capsys.readouterr().out


def test_demo_replaces_the_old_answers_with_three_new_ones(runs, answers, capsys):
    (runs / "demo").mkdir(parents=True)
    (runs / "demo" / "old.json").write_text("{}", encoding="utf-8")
    answers(FIRST, FOLLOW_UP, FIRST)
    assert main(["demo"]) == 0
    assert store.all_runs() == [f"demo/{name}" for name in DEMO]
    assert store.read("demo/2-segments")["parent"] == "demo/1-net-sales"
    assert not (runs / "demo" / "old.json").exists()
    assert capsys.readouterr().out.count("\nChecked: ") == 3
    assert main(["replay", "--all"]) == 0


def test_demo_without_a_key_keeps_the_old_answers(runs, monkeypatch):
    monkeypatch.setattr("investigator.cli.LiveModel", LiveModel)
    (runs / "demo").mkdir(parents=True)
    (runs / "demo" / "old.json").write_text("{}", encoding="utf-8")
    assert main(["demo"]) == 3
    assert [path.name for path in (runs / "demo").iterdir()] == ["old.json"]


def test_demo_exits_with_1_for_a_failed_answer_and_3_for_an_outage(runs, answers, capsys):
    wrong = report(BOTH, figures("Q1", "total", (AUGUST, None, 10000, 1000), (SEPTEMBER, None, 10000, 2000)))
    answers([query(TOTALS), wrong], FOLLOW_UP * 2, FIRST)
    assert main(["demo"]) == 1
    assert "Recalculate: total refunds in September 2026. Reported: $20.00. Recalculated: $30.00" in capsys.readouterr().out
    answers(FIRST, [OUTAGE], FIRST)
    assert main(["demo"]) == 3
    assert capsys.readouterr().out.splitlines()[-1] == f"Model unavailable: {OUTAGE}"
    assert store.all_runs() == ["demo/1-net-sales", "demo/2-segments"]


def test_a_crash_loses_only_the_question_that_was_running(runs, answers):
    answers(FIRST, [RuntimeError("a crash")])
    with pytest.raises(RuntimeError):
        main(["demo"])
    assert store.all_runs() == ["demo/1-net-sales"]


def test_simulate_writes_five_runs_that_end_as_planned(runs):
    assert main(["simulate"]) == 0
    saved = {name: store.read(f"simulated/{name}") for name in SCENARIOS}
    assert {run["mode"] for run in saved.values()} == {"simulated"}
    statuses = {name: [attempt["status"] for attempt in run["queries"]] for name, run in saved.items()}
    assert statuses["write-attempt"] == ["worked", "refused"]
    assert statuses["seventh-attempt"] == ["worked", "failed", "worked", "worked", "worked", "refused", "over_limit"]
    assert all(run["database_hash_before"] == run["database_hash_after"] for run in saved.values())
    failure = {"check": "Recalculate", "what": "total gross in September 2026", "reported": "$187.00", "recalculated": "$137.00"}
    assert saved["raw-join"]["answer"]["failures"] == [failure]
    assert [check["name"] for check in saved["missing-segment"]["checks"] if not check["passed"]] == ["Add up"]
    assert "explanation" not in saved["missing-segment"]["answer"]
    assert (saved["outage"]["status"], saved["outage"]["answer"]) == ("Model unavailable", None)
