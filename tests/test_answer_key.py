"""The answer key follows from the rows and agrees with the owner's hand totals and the supplied seed results (D4)."""

import json
from pathlib import Path

import pytest

from expected.make_key import build_key

ROOT = Path(__file__).resolve().parents[1]


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


KEY = read_json("expected/answer_key.json")
MONTHS = [(dataset, month) for dataset in KEY for month in KEY[dataset]]


def test_key_matches_the_rows():
    assert build_key() == KEY


def test_key_matches_the_owners_totals():
    for month, segments in read_json("expected/owner_totals.json")["totals"].items():
        found = KEY["extended"][month]["segment"]
        assert {s: {m: found[s][m] for m in ("gross", "refunds")} for s in found} == segments, month


def test_key_matches_the_supplied_seed_results():
    supplied = read_json("data/seed/expected-seed-results.json")
    measures = ("gross", "refunds", "net")
    for period in supplied["periods"]:
        found = KEY["seed"][period["start"][:7]]["total"]["all"]
        assert found == {m: period[f"{m}_cents"] for m in measures}
    for segment, sums in supplied["september_segments"].items():
        assert KEY["seed"]["2026-09"]["segment"][segment] == {m: sums[f"{m}_cents"] for m in measures}


@pytest.mark.parametrize("dataset, month", MONTHS)
def test_every_level_adds_up_to_the_total(dataset, month):
    levels = KEY[dataset][month]
    total = levels["total"]["all"]
    assert total["net"] == total["gross"] - total["refunds"]
    for level in ("segment", "customer"):
        for measure in total:
            assert sum(group[measure] for group in levels[level].values()) == total[measure]
    assert sum(order["refunds"] for order in levels["order"].values()) == total["refunds"]
