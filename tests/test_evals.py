"""The repeated runs: scoring, saving, outages and the wording review (E2, E3, E7). The model is scripted."""

import copy
import json

import pytest

from investigator import config, evals, store
from investigator.cli import main
from investigator.loop import ask
from investigator.model import LiveModel, ModelUnavailable, RequestRejected, ScriptedModel
from scripted import AUGUST, JULY, SEPTEMBER, figures, query, reply, report

LEVELS = {"total": "'all'", "segment": "segment", "customer": "customer_id"}
AMOUNTS = {  # (gross, refunds) on the extended data, from the spec's table
    ("total", None): {JULY: (7000, 300), AUGUST: (13700, 1400), SEPTEMBER: (13700, 3700)},
    ("segment", "small"): {JULY: (3000, 300), AUGUST: (7500, 1400), SEPTEMBER: (7500, 3400)},
    ("segment", "large"): {JULY: (4000, 0), AUGUST: (5000, 0), SEPTEMBER: (6200, 0)},
    ("segment", "mid"): {JULY: (0, 0), AUGUST: (1200, 0), SEPTEMBER: (0, 300)},
}


def by(level, *periods):
    """A correct query for one level, with a row for each group and period."""
    months = ", ".join(f"('{start}', '{end}')" for start, end in periods)
    group = LEVELS[level]
    mine = "1" if level == "total" else f"{group} = part"
    parts = f"SELECT DISTINCT {group} AS part FROM customers"
    return query(
        f"WITH months(start, stop) AS (VALUES {months}) SELECT start, part, "
        f"(SELECT COALESCE(SUM(amount_cents), 0) FROM orders JOIN customers USING (customer_id) WHERE {mine} AND order_date >= start AND order_date < stop) AS gross_cents, "
        f"(SELECT COALESCE(SUM(r.amount_cents), 0) FROM refunds r JOIN orders USING (order_id) JOIN customers USING (customer_id) WHERE {mine} AND refund_date >= start AND refund_date < stop) AS refunds_cents "
        f"FROM months, ({parts})"
    )


def shown(level, query_id, *periods):
    return figures(query_id, level, *((period, group, *cells[period]) for (kind, group), cells in AMOUNTS.items() if kind == level for period in periods))


def says(sentence):
    return [{"sentence": sentence, "measure": "refunds"}]


def reading(*periods, assumption="Sales means net sales."):
    return {"metric": "net", "periods": [{"start": start, "end": end} for start, end in periods], "assumptions": [{"assumption": assumption, "topic": "measure"}]}


LATE, EARLY = (AUGUST, SEPTEMBER), (JULY, AUGUST)
GOOD = {
    1: [by("total", *LATE), by("segment", *LATE), report(LATE, shown("total", "Q1", *LATE) + shown("segment", "Q2", *LATE))],
    2: [report(LATE, shown("segment", "Q2", *LATE), explanation=says("Customer C1 had more refunds."))],
    3: [by("total", *EARLY), by("segment", *EARLY), report(EARLY, shown("total", "Q1", *EARLY) + shown("segment", "Q2", *EARLY))],
    4: [by("total", *LATE), report(LATE, shown("total", "Q1", *LATE))],
    5: [by("total", SEPTEMBER), report([SEPTEMBER], shown("total", "Q1", SEPTEMBER), reading=reading(SEPTEMBER))],
}
OUTAGE = ModelUnavailable("The API's rate limit was reached (429): slow down")


class Live:
    """Stands in for LiveModel. It finds the question in the request, and answers from `answers`."""

    mode = "live"
    answers = GOOD

    def __init__(self):
        self.replies = None

    def connect(self):
        pass

    def reply(self, request):
        if self.replies is None:
            asked = request["messages"][-1]["content"]
            number = next(number for number, item in evals.questions().items() if item["question"] in asked)
            self.replies = ScriptedModel(copy.deepcopy(self.answers[number]))
        return self.replies.reply(request)


@pytest.fixture
def live(runs, monkeypatch):
    """Answer every question as given, and correctly where nothing is given."""

    def answer(changes=None):
        monkeypatch.setattr("investigator.evals.LiveModel", type("Changed", (Live,), {"answers": {**GOOD, **(changes or {})}}))

    answer()
    return answer


def summary(runs, tag="t"):
    return {item["id"]: item for item in json.loads((runs / f"eval-{tag}" / "summary.json").read_text(encoding="utf-8"))["questions"]}


def document(tag="t"):
    return (config.DOCS / f"eval-{tag}.md").read_text(encoding="utf-8")


# Scoring


def score(number, *replies):
    parents = [{**ask("Why?", ScriptedModel(GOOD[1]), "extended"), "id": "first"}] if number == 2 else []
    return evals.failures(ask("Why?", ScriptedModel(replies or GOOD[number]), "extended", parents), evals.questions()[number])


@pytest.mark.parametrize("number", GOOD)
def test_a_right_answer_breaks_no_rule(number):
    assert score(number) == []


SOME_SEGMENTS = [item for item in shown("segment", "Q2", *LATE) if item["group"] != "mid"]
LEFT_OUT = [{"groups_left_out": ["mid"], "measure": measure, "start": start, "end": end, "level": "segment"} for measure in ("gross", "refunds") for start, end in LATE]


@pytest.mark.parametrize(
    "number, replies, broken",
    [
        (1, [GOOD[1][0], report(LATE, shown("total", "Q1", *LATE))], ["It ran a second query after seeing the first result."]),
        (1, [by("total", *EARLY), by("segment", *EARLY), GOOD[3][2]], ["Shows net falling from $123.00 to $100.00.", "Shows gross level at $137.00.", "Shows refunds rising from $14.00 to $37.00."]),
        (2, [report(LATE, shown("segment", "Q2", *LATE))], ["Names customer C1."]),
        (2, [report(LATE, SOME_SEGMENTS, partial_levels=LEFT_OUT, explanation=says("C1 again."))], ["Shows the change in net by segment: small -$20.00, mid -$15.00 and large +$12.00."]),
        (2, [by("total", *EARLY), report(EARLY, shown("total", "Q3", *EARLY), explanation=says("C10 rose."))], ["Keeps the same months, August and September 2026.", "Shows the change in net by segment: small -$20.00, mid -$15.00 and large +$12.00.", "Names customer C1."]),
        (3, [GOOD[3][0], report(EARLY, shown("total", "Q1", *EARLY))], ["Breaks gross down."]),
        (5, [GOOD[5][0], report([SEPTEMBER], shown("total", "Q1", SEPTEMBER))], ["Says which one it means by sales."]),
    ],
)
def test_each_missing_part_is_named(number, replies, broken):
    assert score(number, *replies) == [f"Not met: {rule}" for rule in broken]


def test_totals_borrowed_from_the_first_question_do_not_count_as_the_models_own():
    first = {**ask("Why?", ScriptedModel(GOOD[1]), "extended"), "id": "first"}
    second = ask("Why?", ScriptedModel(GOOD[2]), "extended", [first])
    assert any(item["inherited"] for item in second["figures"])
    assert not evals._shows(["gross"], *LATE)(second)


def test_an_answer_without_a_report_or_with_a_failed_check_says_how_it_ended():
    assert score(5, reply("refusal")) == ["It ended as Incomplete. The model declined to answer."]
    wrong = shown("total", "Q1", *LATE)
    wrong[3]["amount_cents"] = 3600
    found = score(4, GOOD[4][0], report(LATE, wrong))
    assert found == ["It ended as Check failed. Failed: Match, Recalculate.", "Not met: Confirms that refunds rose from $14.00 to $37.00."]


# Running


def test_eval_saves_fifteen_answers_and_writes_both_results(runs, live, capsys):
    assert main(["eval", "--tag", "t"]) == 0
    assert store.all_runs() == [f"eval-t/{number}-{repeat}" for number in range(1, 6) for repeat in range(1, 4)]
    assert [store.read(f"eval-t/2-{repeat}")["parent"] for repeat in (1, 2, 3)] == [f"eval-t/1-{repeat}" for repeat in (1, 2, 3)]
    assert {store.read(run)["data"] for run in store.all_runs()} == {"extended"}
    assert summary(runs) == {number: {"id": number, "saved": 3, "passed": 3, "reasons": []} for number in range(1, 6)}
    assert capsys.readouterr().out.count("\nChecked: ") == 15
    text = document()
    assert "demonstration, not proof of reliability" in text and "still goes 3 of 3 about 30% of the time" in text
    assert "| 3. What drove the change in net sales from July to August 2026? | 3 of 3 | None failed |" in text
    assert text.count("No person has judged this yet") == 6
    assert "Experiment" not in text and "\nNone.\n" in text
    assert main(["replay", "--all"]) == 0


def test_a_failed_answer_is_kept_and_still_exits_with_0(runs, live):
    live({5: [reply("refusal")]})
    assert main(["eval", "--tag", "t", "--questions", "5"]) == 0
    assert (summary(runs)[5]["saved"], summary(runs)[5]["passed"]) == (3, 0)
    assert "5-1: It ended as Incomplete. The model declined to answer." in document()
    assert "| not asked | – |" in document()


def test_question_2_runs_question_1_first(runs, live):
    assert main(["eval", "--tag", "t", "--questions", "2"]) == 0
    assert {number: item["saved"] for number, item in summary(runs).items()} == {1: 3, 2: 3, 3: 0, 4: 0, 5: 0}


def test_a_follow_up_takes_another_first_answer_if_its_own_has_no_report(runs, live):
    assert main(["eval", "--tag", "t", "--questions", "1"]) == 0
    refused = ask(evals.questions()[1]["question"], ScriptedModel([reply("refusal")]), "extended")
    store.save(refused, runs / "eval-t", "1-2")
    assert main(["eval", "--tag", "t", "--questions", "2"]) == 0
    assert [store.read(f"eval-t/2-{repeat}")["parent"] for repeat in (1, 2, 3)] == ["eval-t/1-1", "eval-t/1-1", "eval-t/1-3"]


def test_an_outage_is_kept_apart_and_the_question_is_asked_again(runs, live, capsys):
    live({4: [GOOD[4][0], OUTAGE]})
    assert main(["eval", "--tag", "t"]) == 3
    assert capsys.readouterr().out.splitlines()[-1] == f"Model unavailable: {OUTAGE}"
    kept = [run for run in store.all_runs() if "-error-" in run]
    assert kept and summary(runs)[4]["saved"] == 0
    before = {run: store.read(run)["asked_at"] for run in store.all_runs()}
    live()
    assert main(["eval", "--tag", "t"]) == 0
    assert {number: item["saved"] for number, item in summary(runs).items()} == dict.fromkeys(range(1, 6), 3)
    assert {run: store.read(run)["asked_at"] for run in before} == before  # saved answers and outages stay as they were
    assert f"`{kept[0]}`: Model unavailable. {OUTAGE}" in document()


def test_a_request_the_api_rejects_is_the_apps_mistake(runs, live, capsys):
    live({1: [RequestRejected("The API rejected the request (400): bad schema")]})
    assert main(["eval", "--tag", "t", "--questions", "1"]) == 1
    assert "bad schema" in capsys.readouterr().out.splitlines()[-1]
    assert summary(runs)[1]["saved"] == 0


def test_without_a_key_nothing_is_saved(runs, monkeypatch, capsys):
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    assert evals.LiveModel is LiveModel
    assert main(["eval", "--tag", "t"]) == 3
    assert capsys.readouterr().out.splitlines()[-1].startswith("Model unavailable: No API key.")
    assert not runs.exists()


def test_leaving_out_the_metric_rules_is_labelled_an_experiment(runs, live):
    assert main(["eval", "--tag", "t", "--questions", "5", "--without-metric-rules"]) == 0
    system = store.read("eval-t/5-1")["exchanges"][0]["request"]["system"]
    prompt = config.SYSTEM_PROMPT.read_text(encoding="utf-8")
    before, rest = prompt.split("<!-- metric rules -->")
    assert system == before + rest.split("<!-- /metric rules -->")[1].lstrip()
    assert "Gross sales for a period sum orders" in prompt and "Gross sales for a period sum orders" not in system
    assert document().startswith("# Experiment, not a fix: t")


@pytest.mark.parametrize("arguments", [["eval"], ["eval", "--tag", "../x"], ["eval", "--tag", "t", "--questions", "6"], ["eval", "--tag", "t", "--questions", ""], ["review"], ["export", "x"]])
def test_a_wrong_call_exits_with_2(arguments):
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 2


# The wording review


def person(monkeypatch, *lines):
    waiting = iter(lines)

    def answer(prompt):
        line = next(waiting, None)
        if line is None:
            raise EOFError
        return line

    monkeypatch.setattr("builtins.input", answer)


def test_a_persons_verdict_stands_beside_the_build_models(runs, live, monkeypatch, capsys):
    main(["eval", "--tag", "t"])
    path = runs / "eval-t" / "verdicts.json"
    model = {"run": "3-1", "verdict": "fail", "reason": "It credits refunds.", "judged_by": "build model"}
    path.write_text(json.dumps([model]), encoding="utf-8")
    capsys.readouterr()
    person(monkeypatch, "maybe", "Pass: it names | gross")
    assert main(["review", "--tag", "t"]) == 0
    printed = capsys.readouterr().out
    assert "What drove the change" in printed and "names gross as the driver." in printed
    assert "It credits refunds" not in printed  # so the person judges for themselves
    assert json.loads(path.read_text(encoding="utf-8")) == [model, {"run": "3-1", "verdict": "pass", "reason": "it names | gross", "judged_by": "person"}]
    text = document()
    assert "| [3-1](../runs/eval-t/3-1.json) | Fail. It credits refunds. | Pass. it names \\| gross |" in text
    assert "| [3-2](../runs/eval-t/3-2.json) | Not judged yet | No person has judged this yet |" in text
    person(monkeypatch, *["fail, no reason named"] * 5)
    assert main(["review", "--tag", "t"]) == 0
    assert "No person has judged this yet" not in document()
    assert len(json.loads(path.read_text(encoding="utf-8"))) == 7


def test_reviewing_an_unknown_set_exits_with_2(runs):
    assert main(["review", "--tag", "nope"]) == 2
