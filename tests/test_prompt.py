"""The system prompt holds the supplied rules word for word, the schema and every prompt rule (L2, L3)."""

import re

import pytest

from investigator import config

PROMPT = config.SYSTEM_PROMPT.read_text(encoding="utf-8")
SEED = config.ROOT / "data" / "seed"
OPEN, CLOSE = "<!-- metric rules -->", "<!-- /metric rules -->"


def test_the_four_supplied_rules_are_word_for_word_between_the_markers():
    assert (PROMPT.count(OPEN), PROMPT.count(CLOSE)) == (1, 1)
    metric_rules = PROMPT.split(OPEN)[1].split(CLOSE)[0]
    supplied = re.findall(r"^\d\. .+$", (SEED / "domain.md").read_text(encoding="utf-8"), re.M)
    assert len(supplied) == 4
    assert re.findall(r"^\d\. .+$", metric_rules, re.M) == supplied


def test_the_schema_is_the_supplied_one():
    assert (SEED / "schema.sql").read_text(encoding="utf-8").strip() in PROMPT


@pytest.mark.parametrize(
    "rule",
    [
        "Keep amounts in whole cents in every query, and never divide by 100",
        "Always include total gross and total refunds for every period, even when the question is only about refunds",
        "still reports at least one figure of its own",
        "Return one row per group and period, with the group's name in its own column",
        "can't trace a pivoted column, or a filter that doesn't name its group",
        "Let the query do every sum. A figure must appear in a result exactly as you report it",
        "Cite the query behind each figure. An earlier question's query counts",
        "report every segment, with 0 for one that has no orders or no refunds",
        "say what you left out in `partial_levels`",
        "Never report net or a change",
        "Never put a number inside a sentence",
        "Counts and rates go here",
        "Leave units out of the assumptions",
        "Say which measure you used",
        "Give no reason for refunds",
        "Say that none is recorded, and name the data that would settle it",
        "Start with total gross and total refunds for every period. One query can return both",
        "Follow whichever measure moved",
    ],
)
def test_every_prompt_rule_is_there(rule):
    assert rule in PROMPT


def test_the_model_is_told_the_limit_on_explanation_items():
    assert config.EXPLANATION_ITEMS == 4
    assert "Give at most four items in `explanation`." in PROMPT


def test_there_is_no_ready_made_query():
    assert not re.search(r"\b(SELECT|JOIN|GROUP BY|SUM\()", PROMPT)


def test_the_file_keeps_its_hash_on_every_system():
    assert b"\r" not in config.SYSTEM_PROMPT.read_bytes()
