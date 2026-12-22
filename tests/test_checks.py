"""The answer checks one at a time, the answer that code writes, and follow-ups (C1, C3–C11, T11)."""

import contextlib
import json
import shutil
import sqlite3

import pytest

from investigator import config
from investigator.checks import NumberFilter
from investigator.loop import CannotAsk, ask
from investigator.model import LiveModel, ScriptedModel
from scripted import AUGUST, JULY, SEPTEMBER, call, figure, query, reply, report

JUNE, OCTOBER = ("2026-06-01", "2026-07-01"), ("2026-10-01", "2026-11-01")
BOTH = [AUGUST, SEPTEMBER]
QUESTION = "Why did net sales change?"
TOTALS = {"seed": {AUGUST: (10000, 1000), SEPTEMBER: (10000, 3000)}, "extended": {JULY: (7000, 300), AUGUST: (13700, 1400), SEPTEMBER: (13700, 3700), OCTOBER: (2000, 500)}}
SEGMENT_REFUNDS = query(
    "SELECT substr(r.refund_date, 1, 7) AS month, c.segment, SUM(r.amount_cents) AS refunds_cents, COUNT(*) AS refund_count, SUM(r.amount_cents) * 1.0 AS real_cents, "
    "CAST(SUM(r.amount_cents) AS TEXT) AS text_cents FROM refunds r JOIN orders USING (order_id) JOIN customers c USING (customer_id) GROUP BY 1, 2"
)


def totals_query(periods):
    parts = [
        f"SELECT '{start}' AS period, (SELECT SUM(amount_cents) FROM orders WHERE order_date >= '{start}' AND order_date < '{end}') AS gross_cents, "
        f"(SELECT SUM(amount_cents) FROM refunds WHERE refund_date >= '{start}' AND refund_date < '{end}') AS refunds_cents"
        for start, end in periods
    ]
    return query(" UNION ALL ".join(parts))


def totals(periods, data):
    return [figure(measure, period, "total", None, TOTALS[data][period][place]) for period in periods for place, measure in enumerate(("gross", "refunds"))]


def ask_about(periods, figures=(), data="seed", queries=(), parents=(), **changes):
    """Report correct totals for the periods from Q1, and any other figures given."""
    replies = [totals_query(periods), *queries, report(periods, [*totals(periods, data), *figures], **changes)]
    return {**ask(QUESTION, ScriptedModel(replies), data, parents), "id": "first"}


def verdicts(run):
    return {check["name"]: check["passed"] for check in run["checks"]}


@pytest.fixture
def changed(tmp_path, monkeypatch):
    """Point the extended data at a copy, and return a function that runs statements on it."""
    path = tmp_path / "changed.sqlite"
    shutil.copyfile(config.DATABASES["extended"], path)
    monkeypatch.setitem(config.DATABASES, "extended", path)

    def change(script):
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.executescript(script)

    return change


# Match and Recalculate


def test_one_cent_off_fails_match_and_recalculate():
    figures = totals(BOTH, "seed")
    figures[3]["amount_cents"] = 3001
    run = ask(QUESTION, ScriptedModel([totals_query(BOTH), report(BOTH, figures)]))
    assert run["status"] == "Check failed"
    assert verdicts(run) == {"Match": False, "Recalculate": False, "Add up": True}
    [recalculated, matched] = run["answer"]["failures"]
    assert recalculated == {"check": "Recalculate", "what": "total refunds in September 2026", "reported": "$30.01", "recalculated": "$30.00"}
    assert matched["what"] == "total refunds from Q1 in September 2026"


def small(cents=3000, column="refunds_cents", group="small", query_id="Q2"):
    return figure("refunds", SEPTEMBER, "segment", group, cents, query_id, column)


@pytest.mark.parametrize(
    "item, matches",
    [
        (small(), True),
        (small(column="real_cents"), True),
        (small(column="text_cents"), False),
        (small(column="refund_count"), False),
        (small(column="missing"), False),
        (small(query_id="Q9"), False),
        (small(query_id="Q1"), False),  # the same amount, but no row there names the segment
        (small(cents=0, group="large"), True),  # no row for a group with no refunds
        (small(cents=0, group="large", column="missing"), False),
        (small(cents=0, group="large", query_id="Q9"), False),
    ],
)
def test_match_looks_in_the_named_column_of_the_named_query_and_the_groups_row(item, matches):
    other = [] if item["group"] == "small" else [small()]
    run = ask_about(BOTH, [item, *other], queries=[SEGMENT_REFUNDS])
    assert run["figures"][4]["match"] == matches
    assert verdicts(run)["Recalculate"]
    assert run["status"] == ("Checked" if matches else "Check failed")


def test_a_zero_cannot_come_from_a_query_that_failed_or_was_cut_off():
    cut_off = query("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 101) SELECT i AS refunds_cents FROM n")
    for bad in (cut_off, query("SELECT nope AS refunds_cents FROM orders")):
        run = ask_about(BOTH, [small(cents=0, group="large"), small(query_id="Q3")], queries=[bad, SEGMENT_REFUNDS])
        assert not run["figures"][4]["match"]


@pytest.mark.parametrize("group", ["tiny", None])
def test_a_made_up_group_fails(group):
    run = ask_about(BOTH, [small(cents=0, group=group), small()], queries=[SEGMENT_REFUNDS])
    assert run["figures"][4]["recalculated"] is None
    assert (run["status"], verdicts(run)["Recalculate"]) == ("Check failed", False)


# Add up


def left_out(level="customer", measure="refunds", period=SEPTEMBER, groups=("C3", "C5")):
    return [{"groups_left_out": list(groups), "measure": measure, "start": period[0], "end": period[1], "level": level}]


CUSTOMER_REFUNDS = query("SELECT o.customer_id, SUM(r.amount_cents) AS refunds_cents FROM refunds r JOIN orders o USING (order_id) WHERE r.refund_date >= '2026-09-01' AND r.refund_date < '2026-10-01' GROUP BY 1")


@pytest.mark.parametrize(
    "partial, passes",
    [
        ([], False),
        (left_out(), True),
        (left_out(level="order"), False),
        (left_out(measure="gross"), False),
        (left_out(period=AUGUST), False),
        (left_out(groups=()), False),
        (left_out(groups=("C3",)), False),  # C5 is missing too
        (left_out(groups=("the rest",)), False),
        (left_out(groups=("C1",)), False),  # reported, so it can't be what was left out
    ],
)
def test_a_gap_passes_only_if_the_report_names_what_it_left_out_there(partial, passes):
    top = figure("refunds", SEPTEMBER, "customer", "C1", 3000, "Q2")
    run = ask_about(BOTH, [top], "extended", [CUSTOMER_REFUNDS], partial_levels=partial)
    [level] = run["checks"][2]["levels"]
    assert (level["added"], level["total"], level["gap"]) == (3000, 3700, 700)  # shown either way
    assert verdicts(run) == {"Match": True, "Recalculate": True, "Add up": passes}
    if passes:
        assert run["answer"]["notes"] == ["The customers shown leave out $7.00 of refunds in September 2026: C3, C5."]
    else:
        assert run["answer"]["failures"] == [{"check": "Add up", "what": "refunds added up by customer in September 2026", "reported": "$30.00", "recalculated": "$37.00"}]


def test_the_same_figure_reported_twice_counts_once():
    assert ask_about(BOTH, [small(), small(column="real_cents")], queries=[SEGMENT_REFUNDS])["status"] == "Checked"


# Totals that are missing (C4)


def test_a_refunds_only_report_gets_one_request_for_gross_then_ends_as_incomplete():
    refunds_only = report(BOTH, totals(BOTH, "seed")[1::2])
    run = ask(QUESTION, ScriptedModel([totals_query(BOTH), refunds_only, refunds_only, refunds_only]))
    assert (run["status"], len(run["exchanges"])) == ("Incomplete", 3)
    assert "total gross from 2026-08-01 up to 2026-09-01, total gross from 2026-09-01" in run["reason"]
    kept, request = run["exchanges"][2]["request"]["messages"][-2:]
    assert kept["content"] == refunds_only["content"]
    assert request["role"] == "user" and "total gross" in request["content"] and "\n" not in request["content"]


def test_a_report_can_be_completed_after_the_request():
    run = ask(QUESTION, ScriptedModel([totals_query(BOTH), report(BOTH, totals(BOTH, "seed")[1::2]), report(BOTH, totals(BOTH, "seed"))]))
    assert run["status"] == "Checked"


# Follow-ups


def test_a_follow_up_can_cite_the_first_questions_query_and_use_its_totals():
    first = ask_about(BOTH, queries=[SEGMENT_REFUNDS])
    second = {**ask("Which segments?", ScriptedModel([report(BOTH, [small(), small(cents=0, group="large")])]), parents=[first]), "id": "second"}
    assert (second["status"], second["queries"]) == ("Checked", [])
    assert [item["inherited"] for item in second["figures"]] == [False, False, True, True, True, True]
    assert second["answer"]["headline"] == first["answer"]["headline"]
    third = ask("And in September?", ScriptedModel([report([SEPTEMBER], [small(), small(cents=0, group="large")])]), parents=[first, second])
    assert third["status"] == "Checked"


@pytest.mark.parametrize("figures, words", [([], "at least one figure of its own"), ([small()], "total gross from 2026-07-01")], ids=["no figures", "a new period"])
def test_a_follow_up_still_needs_a_figure_and_the_totals_of_a_new_period(figures, words):
    first = ask_about(BOTH, data="extended", queries=[SEGMENT_REFUNDS])
    lacking = report([JULY, *BOTH] if figures else BOTH, figures)
    second = ask("Which segments?", ScriptedModel([lacking, lacking]), parents=[first])
    assert second["status"] == "Incomplete"
    assert words in second["reason"]


def test_a_follow_up_takes_no_totals_from_an_answer_that_failed():
    first = ask_about(BOTH, [small(cents=1)], queries=[SEGMENT_REFUNDS])
    lacking = report(BOTH, [small()])
    assert first["status"] == "Check failed"
    assert ask("Which segments?", ScriptedModel([lacking, lacking]), parents=[first])["status"] == "Incomplete"


def test_a_follow_up_stays_on_its_parents_database_after_the_switch_changed():
    first = ask_about(BOTH)
    second = ask("Which segments?", ScriptedModel([SEGMENT_REFUNDS, report(BOTH, [small(), small(cents=0, group="large")])]), "extended", [first])
    assert (second["data"], second["status"]) == ("seed", "Checked")
    assert second["database_hash_before"] == first["database_hash_after"]


def test_a_follow_up_on_a_changed_database_stops_with_a_clear_message(changed):
    first = ask_about(BOTH, data="extended")
    changed("UPDATE refunds SET amount_cents = 1 WHERE refund_id = 'RF1'")
    with pytest.raises(CannotAsk, match="database has changed"):
        ask("Which segments?", ScriptedModel([]), parents=[first])


def test_a_database_that_changes_during_a_question_gives_no_answer(changed):
    class Meddler(ScriptedModel):
        def reply(self, request):
            changed("INSERT INTO customers VALUES ('C9', 'small')")
            return report(BOTH, totals(BOTH, "extended"))

    run = ask(QUESTION, Meddler([]), "extended")
    assert (run["status"], run["answer"]) == ("Incomplete", None)
    assert "changed while" in run["reason"]


# Counts and rates (C11)


@pytest.mark.parametrize("value, passes", [(2, True), (3, False)])
def test_a_count_is_traced_and_labelled_and_a_wrong_one_fails(value, passes):
    count = {"label": "Refunds in September", "value": value, "unit": "refunds", "group": "small", "query_id": "Q2", "column": "refund_count"}
    run = ask_about(BOTH, queries=[SEGMENT_REFUNDS], other_figures=[count])
    assert verdicts(run)["Counts and rates"] == passes
    assert run["checks"][3]["counts"][0]["note"] == "traced, not recalculated"
    if passes:
        assert run["answer"]["counts"][0]["note"] == "traced, not recalculated"
    else:
        assert run["answer"]["failures"] == [{"check": "Counts and rates", "what": "Refunds in September from Q2", "reported": "3", "recalculated": "not recalculated"}]


@pytest.mark.parametrize("unit, column, passes", [("cents", "n", False), ("", "n", False), ("units", "gross_cents", False), ("orders", "n", True), ("percent of gross", "n", True)])
def test_an_amount_of_money_cannot_pass_as_a_count(unit, column, passes):
    """Only `figures` are recalculated, so a raw join's $150.00 could otherwise be shown under “Checked”."""
    raw_join = query(f"SELECT SUM(o.amount_cents) AS {column} FROM orders o LEFT JOIN refunds USING (order_id) WHERE order_date >= '2026-09-01'")
    count = {"label": "September gross sales", "value": 15000, "unit": unit, "group": None, "query_id": "Q2", "column": column}
    run = ask_about(BOTH, queries=[raw_join], other_figures=[count])
    assert run["status"] == ("Checked" if passes else "Check failed")
    if not passes:
        assert run["answer"]["failures"] == [{"check": "Counts and rates", "what": "September gross sales from Q2", "reported": "15000", "recalculated": "money, so not a count"}]


# Numbers in sentences (C7)


@pytest.mark.parametrize(
    "sentence, cleaned",
    [
        ("Refunds rose $23.00, but no reasons are recorded", "Refunds rose #, but no reasons are recorded"),
        ("Net fell −$20.00 (−14.6 %), from 1,234.50 to 2000 cents.", "Net fell # (#), from # to # cents."),
        ("Refunds rose by 2000 in September 2026.", "Refunds rose by # in September 2026."),
        ("O3, RF2 and C1 in Q2 on 2026-09-20.", "O3, RF2 and C1 in Q2 on 2026-09-20."),
        ("In September 2026 refunds rose, and August 2026 orders didn’t.", "In September 2026 refunds rose, and August 2026 orders didn’t."),
        ("O3 was refunded on September 20 and 21 September 2026", "O3 was refunded on September 20 and 21 September 2026"),
        ("September 20 refunds of 2026 dollars, or 2026%", "September # refunds of # dollars, or #"),
        ("C1-C3 and O3’s refunds, mid-2026", "C1-C3 and O3’s refunds, mid-2026"),
        ("From 5 September to Sept. 21, 2026, or 2025", "From 5 September to Sept. 21, 2026, or 2025"),
        ("In August 14 orders came in, 3x more, ½ of them USD37", "In August # orders came in, # more, # of them #"),
        ("$2026, 2026.50 and 2026 cents for O99", "#, # and # cents for #"),
        ("In September 30 more dollars went back, on 21 September, 2026", "In September # more dollars went back, on 21 September, 2026"),
    ],
)
def test_numbers_go_but_dates_years_and_ids_stay(sentence, cleaned):
    clean = NumberFilter(config.DATABASES["extended"], {"reading": {"periods": [{"start": "2026-08-01", "end": "2026-09-01"}]}})
    assert clean(sentence).replace("[number removed]", "#") == cleaned
    assert clean.removed == cleaned.count("#")


@pytest.mark.parametrize("period, kept", [(("0001-01-01", "2027-01-01"), "#, # and 2026"), (("2000-01-01", "2027-01-01"), "#, # and 2026"), (("2000-01-01", "2000-02-01"), "2000, # and 2026")])
def test_a_long_period_does_not_turn_amounts_into_years(period, kept):
    clean = NumberFilter(config.DATABASES["seed"], {"reading": {"periods": [{"start": period[0], "end": period[1]}]}})
    assert clean("2000, 30 and 2026").replace("[number removed]", "#") == kept


def test_an_amount_in_any_of_the_models_sentences_is_removed_and_the_answer_still_passes():
    run = ask_about(
        BOTH,
        explanation=[{"sentence": "Refunds rose $30.", "measure": "refunds"}],
        unknowns=[{"unknown": "Why 2 refunds", "evidence": "$1", "topic": "the 3rd"}],
        next_check="Look at 40% of them.",
        reading={"metric": "net", "periods": [{"start": start, "end": end} for start, end in BOTH], "assumptions": [{"assumption": "In 100s", "topic": "1"}]},
    )
    assert (run["status"], run["answer"]["numbers_removed"]) == ("Checked", 7)
    assert run["answer"]["explanation"] == [{"sentence": "Refunds rose [number removed].", "measure": "refunds"}]
    assert "$30" in run["report"]["explanation"][0]["sentence"]  # the model's own words stay in the file


# What code writes (C6, C8, C9, C10)


@pytest.mark.parametrize(
    "metric, headline",
    [
        ("net", "Net sales fell $20.00 in September 2026, to $70.00. Gross stayed at $100.00, and refunds rose from $10.00 to $30.00."),
        ("refunds", "Refunds rose $20.00 in September 2026, to $30.00. Net sales fell from $90.00 to $70.00, and gross stayed at $100.00."),
        ("gross", "Gross stayed at $100.00 in September 2026. Net sales fell from $90.00 to $70.00, and refunds rose from $10.00 to $30.00."),
    ],
)
def test_the_headline_starts_with_the_measure_asked_about(metric, headline):
    reading = {"metric": metric, "periods": [{"start": start, "end": end} for start, end in reversed(BOTH)], "assumptions": []}
    assert ask_about(BOTH, reading=reading)["answer"]["headline"] == headline


def test_one_period_gets_no_change_and_a_gap_between_periods_is_named():
    assert ask_about([SEPTEMBER], data="extended")["answer"]["headline"] == "Net sales were $100.00 in September 2026. Gross was $137.00, and refunds were $37.00."
    assert "Net sales rose $33.00 in September 2026, to $100.00, compared with July 2026." in ask_about([JULY, SEPTEMBER], data="extended")["answer"]["headline"]


def test_the_table_works_out_net_and_every_change():
    run = ask_about(BOTH, [small(), small(cents=0, group="large")], queries=[SEGMENT_REFUNDS])
    total, large, _ = run["answer"]["table"]
    assert total["amounts"] == [{"net": 9000, "gross": 10000, "refunds": 1000}, {"net": 7000, "gross": 10000, "refunds": 3000}]
    assert total["change"] == {"net": -2000, "gross": 0, "refunds": 2000}
    assert (large["group"], large["amounts"][1]) == ("large", {"net": None, "gross": None, "refunds": 0})


def test_code_names_the_customer_and_order_behind_the_change_and_says_so():
    lines = ask_about(BOTH, data="extended")["answer"]["drivers"]
    assert [line["text"] for line in lines] == ["C1 accounts for $20.00 of the $23.00 rise in refunds.", "Order O3 holds $30.00 of the $37.00 refunded in September 2026."]
    assert [line["note"] for line in lines] == ["worked out by code, not queried"] * 2


def test_a_driver_the_model_reported_carries_no_note():
    by_customer = CUSTOMER_REFUNDS["content"][0]["input"]["sql"]
    august = query(by_customer.replace("2026-09-01", "2026-08-01").replace("2026-10-01", "2026-09-01"))
    figures = [figure("refunds", AUGUST, "customer", "C1", 1000, "Q3"), figure("refunds", SEPTEMBER, "customer", "C1", 3000, "Q2")]
    run = ask_about(BOTH, figures, "extended", [CUSTOMER_REFUNDS, august], partial_levels=left_out() + left_out(period=AUGUST))
    assert [line["note"] for line in run["answer"]["drivers"]] == [None, "worked out by code, not queried"]


def test_changes_that_offset_each_other_are_both_given(changed):
    changed("DELETE FROM refunds; DELETE FROM orders; INSERT INTO orders VALUES ('A', 'C1', '2026-08-02', 1000), ('B', 'C1', '2026-09-02', 3000), ('C', 'C2', '2026-08-03', 1000);")
    figures = [figure(measure, period, "total", None, cents) for measure, period, cents in [("gross", AUGUST, 2000), ("gross", SEPTEMBER, 3000), ("refunds", AUGUST, 0), ("refunds", SEPTEMBER, 0)]]
    run = ask(QUESTION, ScriptedModel([totals_query(BOTH), report(BOTH, figures)]), "extended")
    assert run["status"] == "Checked"  # blank refunds match a zero
    assert [line["text"] for line in run["answer"]["drivers"]] == ["C1’s gross rose $20.00; the total rose $10.00."]


def test_a_period_with_nothing_recorded_ends_as_no_records():
    run = ask(QUESTION, ScriptedModel([totals_query([JUNE]), report([JUNE], [])]), "extended")
    assert (run["status"], run["reason"]) == ("No records", "Nothing is recorded in June 2026.")


@pytest.mark.parametrize("june", [[], [figure("gross", JUNE, "total", None, 0), figure("refunds", JUNE, "total", None, 0)]], ids=["left out", "zeros"])
def test_one_empty_period_is_named_and_the_rest_is_answered(june):
    run = ask(QUESTION, ScriptedModel([totals_query([JUNE, JULY]), report([JUNE, JULY], [*june, *totals([JULY], "extended")])]), "extended")
    assert run["status"] == "Checked"
    assert run["answer"]["headline"] == "Net sales were $67.00 in July 2026. Gross was $70.00, and refunds were $3.00."
    assert run["answer"]["notes"] == ["Nothing is recorded in June 2026."]


def test_only_a_month_recorded_on_a_single_day_gets_a_warning():
    assert ask_about([OCTOBER], data="extended")["answer"]["notes"] == ["Every record in October 2026 is dated 2026-10-01, so the data may cover only part of it."]
    assert ask_about(BOTH)["answer"]["notes"] == []


# The rest of T11


def test_a_binary_result_is_a_failed_query_and_the_answer_still_comes():
    run = ask_about(BOTH, queries=[query("SELECT CAST(order_id AS BLOB) FROM orders")])
    assert [attempt["status"] for attempt in run["queries"]] == ["worked", "failed"]
    assert run["status"] == "Checked"
    json.dumps(run, allow_nan=False)


def test_a_missing_key_ends_as_model_unavailable(monkeypatch):
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    run = ask(QUESTION, LiveModel())
    assert (run["status"], run["mode"], run["answer"]) == ("Model unavailable", "live", None)
    assert "No API key" in run["reason"]


def test_a_write_is_refused_and_leaves_the_file_unchanged():
    run = ask_about(BOTH, queries=[reply("tool_use", call("DELETE FROM refunds"))])
    assert (run["queries"][1]["status"], run["status"]) == ("refused", "Checked")
    assert run["database_hash_before"] == run["database_hash_after"]
