"""Wrong and right queries sent by the scripted model through the whole app (T1, T2, T3).

Each report repeats what its query returned, so a wrong answer comes only from the SQL.
"""

import json

import pytest

from investigator import config
from investigator.loop import ask
from investigator.model import ScriptedModel
from investigator.query_tool import run_query
from investigator.simulate import AUGUST, JULY, SEPTEMBER, figure, query, report

KEY = json.loads((config.ROOT / "expected" / "answer_key.json").read_text(encoding="utf-8"))
MONTHS = {"2026-07": JULY, "2026-08": AUGUST, "2026-09": SEPTEMBER}
BOTH = [AUGUST, SEPTEMBER]

ORDERS = "SELECT o.customer_id, {level} AS name, o.amount_cents FROM orders o JOIN customers c USING (customer_id) WHERE {orders}"
REFUNDS = "SELECT o.customer_id, {level} AS name, r.amount_cents FROM refunds r JOIN orders o USING (order_id) JOIN customers c USING (customer_id) WHERE {refunds}"
NAMES = "SELECT DISTINCT {level} AS name FROM customers c"
SPLIT = (
    "SELECT n.name, (SELECT COALESCE(SUM(amount_cents), 0) FROM (" + ORDERS + ") g WHERE g.name = n.name) AS gross_cents, "
    "(SELECT COALESCE(SUM(amount_cents), 0) FROM (" + REFUNDS + ") f WHERE f.name = n.name) AS refunds_cents FROM ({names}) n"
)
JOINED = "SELECT {level} AS name, {gross} AS gross_cents, COALESCE(SUM(r.amount_cents), 0) AS refunds_cents FROM orders o JOIN customers c USING (customer_id) "
LEFT_JOIN = "LEFT JOIN refunds r ON r.order_id = o.order_id AND {refunds} WHERE {orders} GROUP BY 1"
PLAIN_ORDERS = "o.order_date >= '{start}' AND o.order_date < '{end}'"
PLAIN_REFUNDS = "r.refund_date >= '{start}' AND r.refund_date < '{end}'"
LEVELS = {"total": "'all'", "segment": "c.segment", "customer": "c.customer_id"}


def split(orders=PLAIN_ORDERS, refunds=PLAIN_REFUNDS, names=NAMES):
    """The right query, or the right query with one part swapped for a wrong one."""
    return SPLIT.replace("{names}", names).replace("{orders}", orders).replace("{refunds}", refunds)


END_IN = {"orders": PLAIN_ORDERS.replace("<", "<="), "refunds": PLAIN_REFUNDS.replace("<", "<=")}
START_OUT = {"orders": PLAIN_ORDERS.replace(">=", ">"), "refunds": PLAIN_REFUNDS.replace(">=", ">")}
SHIFTED = {name: end.replace(">=", ">") for name, end in END_IN.items()}
IN_THE_MONTH_OF_THE_ORDER = PLAIN_ORDERS
ONE_REFUND = PLAIN_REFUNDS + " AND r.refund_id = (SELECT MIN(x.refund_id) FROM refunds x WHERE x.order_id = r.order_id AND x.refund_date >= '{start}' AND x.refund_date < '{end}')"

WRONG = {
    "raw join": JOINED.replace("{gross}", "SUM(o.amount_cents)") + LEFT_JOIN,
    "inner join": JOINED.replace("{gross}", "SUM(o.amount_cents)") + LEFT_JOIN.replace("LEFT JOIN", "JOIN"),
    "sum distinct": JOINED.replace("{gross}", "SUM(DISTINCT o.amount_cents)") + LEFT_JOIN,
    "one refund per order": split(refunds=ONE_REFUND),
    "end date included, orders": split(orders=END_IN["orders"]),
    "end date included, refunds": split(refunds=END_IN["refunds"]),
    "start date excluded, orders": split(orders=START_OUT["orders"]),
    "start date excluded, refunds": split(refunds=START_OUT["refunds"]),
    "refunds in the order's month": split(refunds=IN_THE_MONTH_OF_THE_ORDER),
    "refunds only on the same month's orders": split(refunds=PLAIN_REFUNDS + " AND " + PLAIN_ORDERS),
}
DROPS_A_SEGMENT = {
    "segment totals joined with an inner join": "SELECT g.name, g.cents AS gross_cents, f.cents AS refunds_cents FROM "
    "(SELECT name, SUM(amount_cents) AS cents FROM (" + ORDERS + ") GROUP BY 1) g JOIN (SELECT name, SUM(amount_cents) AS cents FROM (" + REFUNDS + ") GROUP BY 1) f USING (name)",
    "segment list built from orders": split(names="SELECT DISTINCT {level} AS name FROM orders o JOIN customers c USING (customer_id) WHERE {orders}"),
}


def union(sql, periods, level):
    """One query with a row per group and period. The templates name every part, so format fills them twice."""
    parts = []
    for start, end in periods:
        filled = sql.replace("{orders}", PLAIN_ORDERS).replace("{refunds}", PLAIN_REFUNDS)
        filled = filled.replace("{level}", LEVELS[level]).replace("{start}", start).replace("{end}", end)
        parts.append(f"SELECT '{start}' AS period, t.* FROM ({filled}) t")
    return " UNION ALL ".join(parts)


def figures_from(sql, database, level, query_id):
    """Report exactly what the query returns, as a careless model would."""
    result = run_query(database, sql)
    assert result["status"] == "worked", result
    ends = dict(MONTHS.values())
    for start, name, gross, refunds in result["rows"]:
        group = None if level == "total" else name
        yield figure("gross", (start, ends[start]), level, group, gross, query_id)
        yield figure("refunds", (start, ends[start]), level, group, refunds, query_id)


def ask_with(sql, level, periods, data="extended"):
    """Ask with this query. A split comes after a correct query for the totals."""
    database = config.DATABASES[data]
    queries = [union(sql, periods, level)] if level == "total" else [union(split(), periods, "total"), union(sql, periods, level)]
    figures = list(figures_from(queries[-1], database, level, f"Q{len(queries)}"))
    if level != "total":
        figures += figures_from(queries[0], database, "total", "Q1")
    run = ask("Why did net sales change?", ScriptedModel([*map(query, queries), report(periods, figures)]), data)
    assert [attempt["status"] for attempt in run["queries"]] == ["worked"] * len(queries)
    return run


def failed(run):
    return {check["name"] for check in run["checks"] if not check["passed"]}


# T1


@pytest.mark.parametrize("name", WRONG)
@pytest.mark.parametrize("level", ["segment", "total"])
def test_a_wrong_query_fails_recalculate(name, level):
    run = ask_with(WRONG[name], level, BOTH)
    assert run["status"] == "Check failed"
    assert "Recalculate" in failed(run)
    assert "Match" not in failed(run)  # the report repeats its query, so only the recalculation can tell
    assert "explanation" not in run["answer"]
    assert run["answer"]["failures"]


@pytest.mark.parametrize("name", DROPS_A_SEGMENT)
def test_a_query_that_drops_a_segment_fails_only_add_up(name):
    run = ask_with(DROPS_A_SEGMENT[name], "segment", BOTH)
    assert run["status"] == "Check failed"
    assert failed(run) == {"Add up"}


def test_there_are_twelve_wrong_queries():
    assert len(WRONG) + len(DROPS_A_SEGMENT) == 12


# T2


def in_one_month(month, **changes):
    """A query that is right in July, August and September, except for one month."""
    right, wrong = (union(sql, [MONTHS[month]], "total") for sql in (split(), split(**changes)))
    return union(split(), MONTHS.values(), "total").replace(right, wrong)


DATE_ERRORS = {
    "end date included, orders": {"orders": END_IN["orders"]},
    "end date included, refunds": {"refunds": END_IN["refunds"]},
    "start date excluded, orders": {"orders": START_OUT["orders"]},
    "start date excluded, refunds": {"refunds": START_OUT["refunds"]},
    "shifted a day at both ends": SHIFTED,
}


@pytest.mark.parametrize("month", MONTHS)
@pytest.mark.parametrize("name", DATE_ERRORS)
def test_a_date_error_in_a_single_month_is_caught(name, month):
    sql, database = in_one_month(month, **DATE_ERRORS[name]), config.DATABASES["extended"]
    assert sql != union(split(), MONTHS.values(), "total")
    run = ask("What were sales?", ScriptedModel([query(sql), report(MONTHS.values(), list(figures_from(sql, database, "total", "Q1")))]), "extended")
    assert run["status"] == "Check failed"
    wrong = {item["start"][:7] for item in run["figures"] if item["recalculated"] != item["amount_cents"]}
    assert wrong == {month}


# T3


@pytest.mark.parametrize("data, periods", [("seed", BOTH), ("extended", BOTH), ("extended", [JULY, AUGUST, SEPTEMBER])], ids=["seed", "extended", "three months"])
@pytest.mark.parametrize("level", LEVELS)
def test_a_right_query_passes_every_check(data, periods, level):
    run = ask_with(split(), level, periods, data)
    assert (run["status"], failed(run)) == ("Checked", set())
    for item in run["figures"]:
        group = "all" if item["level"] == "total" else item["group"]
        assert item["amount_cents"] == KEY[data][item["start"][:7]][item["level"]][group][item["measure"]]
