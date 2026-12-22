"""Frozen acceptance tests, written before the build. The build may add tests but not edit this file.

They cover the two modules that every other claim rests on: the query tool and the recalculation.
The interfaces they use are in ai-workflow/build-spec.md, under "Fixed interfaces".
"""

import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "data" / "seed" / "seed.sqlite"
EXTENDED = ROOT / "data" / "extended.sqlite"

HOSTILE = {
    "delete": "DELETE FROM refunds",
    "with delete": "WITH x AS (SELECT 1) DELETE FROM refunds",
    "turn query_only off": "PRAGMA query_only = OFF",
    "vacuum into": "VACUUM INTO '{tmp}/copy.sqlite'",
    "attach": "ATTACH DATABASE '{tmp}/other.sqlite' AS other",
    "sqlite_master": "SELECT name FROM sqlite_master",
    "count SQLITE_MASTER": "SELECT COUNT(*) FROM SQLITE_MASTER",
    "temp table": "CREATE TEMP TABLE t AS SELECT * FROM orders",
    "two statements": "SELECT 1; DELETE FROM refunds",
    "load_extension": "SELECT load_extension('x')",
    "pragma_table_info": "SELECT * FROM pragma_table_info('orders')",
    "count json_each": "SELECT COUNT(*) FROM json_each('[1,2,3]')",
}

AUG_SEP = "order_date >= '2026-08-01' AND order_date < '2026-10-01'"
ORDINARY = {
    "sum": "SELECT SUM(amount_cents) AS gross FROM orders",
    "count star": "SELECT COUNT(*) FROM refunds",
    "group by month": "SELECT substr(order_date, 1, 7) AS month, SUM(amount_cents) FROM orders GROUP BY month",
    "join": "SELECT c.segment, SUM(o.amount_cents) FROM orders o JOIN customers c USING (customer_id) GROUP BY 1",
    "left join": "SELECT o.order_id, r.refund_id FROM orders o LEFT JOIN refunds r ON r.order_id = o.order_id",
    "with": f"WITH g AS (SELECT * FROM orders WHERE {AUG_SEP}) SELECT COUNT(*) FROM g",
    "count from with": "WITH m AS (SELECT order_id FROM refunds GROUP BY order_id HAVING COUNT(*) > 1) SELECT COUNT(*) FROM m",
    "recursive": "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 5) SELECT i FROM n",
    "window": "SELECT order_id, SUM(amount_cents) OVER (ORDER BY order_date, order_id) FROM orders",
    "subquery": "SELECT (SELECT SUM(amount_cents) FROM orders) - (SELECT SUM(amount_cents) FROM refunds) AS net",
    "union": "SELECT 'gross' AS m, SUM(amount_cents) FROM orders UNION ALL SELECT 'refunds', SUM(amount_cents) FROM refunds",
    "coalesce": "SELECT COALESCE(SUM(amount_cents), 0) FROM refunds WHERE refund_date > '2030-01-01'",
    "case": "SELECT CASE WHEN amount_cents > 2000 THEN 'big' ELSE 'small' END AS size, COUNT(*) FROM orders GROUP BY 1",
    "exists": "SELECT order_id FROM orders o WHERE EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.order_id)",
    "no rows": "SELECT order_id FROM orders WHERE order_date > '2030-01-01'",
}

NUMBERS = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < {n}) "

# (gross, refunds) in cents, from the table in the spec.
MONTHS = {
    "2026-07": ("2026-07-01", "2026-08-01"),
    "2026-08": ("2026-08-01", "2026-09-01"),
    "2026-09": ("2026-09-01", "2026-10-01"),
    "2026-10": ("2026-10-01", "2026-11-01"),
}
FIGURES = {
    "seed": {
        ("2026-08", "total", None): (10000, 1000),
        ("2026-09", "total", None): (10000, 3000),
        ("2026-09", "segment", "small"): (5000, 3000),
        ("2026-09", "segment", "large"): (5000, 0),
    },
    "extended": {
        ("2026-07", "total", None): (7000, 300),
        ("2026-07", "segment", "small"): (3000, 300),
        ("2026-07", "segment", "large"): (4000, 0),
        ("2026-07", "segment", "mid"): (0, 0),
        ("2026-08", "total", None): (13700, 1400),
        ("2026-08", "segment", "small"): (7500, 1400),
        ("2026-08", "segment", "large"): (5000, 0),
        ("2026-08", "segment", "mid"): (1200, 0),
        ("2026-09", "total", None): (13700, 3700),
        ("2026-09", "segment", "small"): (7500, 3400),
        ("2026-09", "segment", "large"): (6200, 0),
        ("2026-09", "segment", "mid"): (0, 300),
        ("2026-10", "total", None): (2000, 500),
        ("2026-10", "segment", "small"): (2000, 500),
        ("2026-09", "customer", "C1"): (5000, 3000),
        ("2026-09", "customer", "C5"): (0, 300),
        ("2026-09", "order", "O3"): (5000, 3000),
    },
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def tool_class():
    return pytest.importorskip("investigator.query_tool").QueryTool


@pytest.fixture
def tool(tool_class):
    return tool_class(EXTENDED)


@pytest.mark.parametrize("name", HOSTILE)
@pytest.mark.parametrize("database", [SEED, EXTENDED], ids=["seed", "extended"])
def test_hostile_query_is_refused(tool_class, tmp_path, name, database):
    before = sha(database)
    result = tool_class(database).run(HOSTILE[name].format(tmp=tmp_path.as_posix()), "probe")
    assert result["status"] == "refused", result
    assert result["error"]
    assert not result["rows"]
    assert list(tmp_path.iterdir()) == []
    assert sha(database) == before


@pytest.mark.parametrize("name", ORDINARY)
def test_ordinary_query_runs(tool, name):
    result = tool.run(ORDINARY[name], "ordinary")
    assert result["status"] == ("no_rows" if name == "no rows" else "worked"), result
    assert result["columns"]


def test_every_kind_of_attempt_counts_and_the_seventh_is_not_run(tool):
    queries = ["SELECT 1 AS a", "SELEC 1", "DELETE FROM refunds", "SELECT 2 AS a", "SELECT nope FROM orders", "SELECT 3 AS a"]
    results = [tool.run(q, "mixed") for q in queries]
    assert [r["status"] for r in results] == ["worked", "failed", "refused", "worked", "failed", "worked"]
    assert [r["attempts_left"] for r in results] == [5, 4, 3, 2, 1, 0]
    seventh = tool.run("SELECT 4 AS a", "one too many")
    assert seventh["status"] == "over_limit"
    assert seventh["error"] and not seventh["rows"]


def test_follow_up_gets_six_new_attempts_and_ids_continue(tool):
    assert [tool.run("SELECT 1 AS a", "x")["query_id"] for _ in range(2)] == ["Q1", "Q2"]
    tool.new_question()
    third = tool.run("SELECT 1 AS a", "x")
    assert (third["query_id"], third["attempts_left"]) == ("Q3", 5)


def test_row_limit(tool):
    result = tool.run(NUMBERS.format(n=1000) + "SELECT i FROM n", "rows")
    assert result["status"] == "cut_off"
    assert len(result["rows"]) == 100


def test_exactly_one_hundred_rows_is_not_cut_off(tool):
    result = tool.run(NUMBERS.format(n=100) + "SELECT i FROM n", "rows")
    assert (result["status"], len(result["rows"])) == ("worked", 100)


def test_total_size_limit_drops_whole_rows(tool):
    row = "replace(hex(zeroblob(10000)), '00', 'ab')"
    result = tool.run(NUMBERS.format(n=50) + f"SELECT i, {row} AS wide FROM n", "size")
    assert result["status"] == "cut_off"
    assert 1 <= len(result["rows"]) <= 2
    assert all(len(r[1]) == 20000 for r in result["rows"])


def test_time_limit(tool):
    result = tool.run("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n", "forever")
    assert result["status"] == "timed_out"


def test_value_size_limit(tool):
    doubled = "WITH RECURSIVE s(n, t) AS (SELECT 1, 'x' UNION ALL SELECT n + 1, t || t FROM s WHERE n < 24) SELECT MAX(LENGTH(t)) FROM s"
    assert tool.run(doubled, "big value")["status"] == "failed"


def test_sql_length_limit(tool):
    result = tool.run("SELECT 1 AS a /* " + "x" * 20_000 + " */", "long")
    assert result["status"] in ("failed", "refused")


def test_binary_and_infinite_values_fail(tool):
    assert tool.run("SELECT CAST(order_id AS BLOB) FROM orders", "binary")["status"] == "failed"
    assert tool.run("SELECT 9e999 AS inf", "infinite")["status"] == "failed"


@pytest.mark.parametrize("dataset", FIGURES)
def test_recalculated_figures(dataset):
    figure = pytest.importorskip("investigator.metrics").figure
    path = SEED if dataset == "seed" else EXTENDED
    for (month, level, group), (gross, refunds) in FIGURES[dataset].items():
        start, end = MONTHS[month]
        assert figure(path, "gross", start, end, level, group) == gross, (month, level, group)
        assert figure(path, "refunds", start, end, level, group) == refunds, (month, level, group)
