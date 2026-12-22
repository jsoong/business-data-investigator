"""The recalculation matches the answer key at every level (C2, T10)."""

import json

import pytest

from investigator.config import DATABASES, ROOT
from investigator.metrics import MEASURES, figure, net

KEY = json.loads((ROOT / "expected" / "answer_key.json").read_text(encoding="utf-8"))
AUGUST = ("2026-08-01", "2026-09-01")


def period(month):
    year, number = map(int, month.split("-"))
    return f"{month}-01", f"{year + number // 12}-{number % 12 + 1:02}-01"


def key_values(dataset):
    """Every value in the key as (measure, start, end, level, group, cents)."""
    for month, levels in KEY[dataset].items():
        for level, groups in levels.items():
            for group, values in groups.items():
                for measure, cents in values.items():
                    yield measure, *period(month), level, None if level == "total" else group, cents


@pytest.mark.parametrize("dataset", KEY)
def test_every_value_in_the_key_is_recalculated(dataset):
    path = DATABASES[dataset]
    values = list(key_values(dataset))
    assert {value[3] for value in values} == {"total", "segment", "customer", "order"}
    for measure, start, end, level, group, cents in values:
        gross, refunds = (figure(path, part, start, end, level, group) for part in MEASURES)
        found = {"gross": gross, "refunds": refunds, "net": net(gross, refunds)}[measure]
        assert (found, type(found)) == (cents, int), (measure, start, level, group)


def test_the_start_date_counts_and_the_end_date_does_not():
    path = DATABASES["extended"]
    assert figure(path, "gross", "2026-08-01", "2026-08-02", "order", "O7") == 1250
    assert figure(path, "gross", "2026-07-31", "2026-08-01", "order", "O7") == 0
    assert figure(path, "refunds", "2026-10-01", "2026-10-02", "order", "O10") == 500
    assert figure(path, "refunds", "2026-09-30", "2026-10-01", "order", "O10") == 0


@pytest.mark.parametrize(
    "request_",
    [
        ("net", *AUGUST, "total", None),
        ("gross", *AUGUST, "region", "north"),
        ("gross", *AUGUST, "segment", "tiny"),
        ("gross", *AUGUST, "customer", None),
        ("gross", *AUGUST, "total", "small"),
        ("gross", "2026-08-01", "2026-08-01", "total", None),
        ("gross", "2026-08", "2026-09", "total", None),
    ],
)
def test_a_figure_that_does_not_exist_is_an_error_not_zero(request_):
    with pytest.raises(ValueError):
        figure(DATABASES["seed"], *request_)
