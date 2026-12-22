"""What the frozen acceptance tests leave out: the log, each layer on its own, each limit's reason, the hash and saving."""

import contextlib
import json
import shutil
import sqlite3
import time

import pytest
from test_acceptance import HOSTILE, NUMBERS

from investigator import config
from investigator.query_tool import AllowList, QueryTool, open_read_only

EXTENDED = config.DATABASES["extended"]
EIGHT_WAY_JOIN = "SELECT COUNT(*) FROM orders a, orders b, orders c, orders d, orders e, orders f, orders g, orders h"
WIDE_ROWS = NUMBERS.format(n=50) + "SELECT i, replace(hex(zeroblob({n})), '00', 'ab') AS wide FROM n"
LONG_NAMES = f'WITH t AS (SELECT 1 AS "{"x" * 9_000}") SELECT a.*, b.*, c.*, d.* FROM t a, t b, t c, t d'


@pytest.fixture
def tool():
    return QueryTool(EXTENDED)


@pytest.fixture
def copy(tmp_path):
    """A database that a test may change. The `#` and `%20` break an address put together by hand."""
    path = tmp_path / "copy #1%20.sqlite"
    shutil.copyfile(EXTENDED, path)
    return path


# What is logged


@pytest.mark.parametrize("name", HOSTILE)
def test_a_hostile_query_is_logged_as_refused_and_the_hash_stays_the_same(tool, tmp_path, name):
    sql = HOSTILE[name].format(tmp=tmp_path.as_posix())
    tool.run(sql, "probe")
    record = tool.record()
    [attempt] = record["queries"]
    assert (attempt["sql"], attempt["purpose"], attempt["status"]) == (sql, "probe", "refused")
    assert attempt["error"].startswith("Refused: ")
    assert record["database_hash_before"] == record["database_hash_after"]


def test_every_attempt_is_logged_with_its_status_even_one_over_the_limit(tool):
    queries = {
        "SELECT 1 AS a": "worked",
        "SELECT order_id FROM orders WHERE order_id = 'none'": "no_rows",
        NUMBERS.format(n=101) + "SELECT i FROM n": "cut_off",
        "SELECT nope FROM orders": "failed",
        "DELETE FROM refunds": "refused",
        EIGHT_WAY_JOIN: "timed_out",
        "SELECT 2 AS a": "over_limit",
    }
    results = [tool.run(sql, f"check {number}") for number, sql in enumerate(queries)]
    log = tool.record()["queries"]
    assert {attempt["sql"]: attempt["status"] for attempt in log} == queries
    assert [attempt["purpose"] for attempt in log] == [f"check {number}" for number in range(7)]
    assert [attempt["query_id"] for attempt in log] == ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7"]
    assert [attempt["attempts_left"] for attempt in log] == [5, 4, 3, 2, 1, 0, 0]
    for attempt, result in zip(log, results):
        assert attempt.items() >= result.items()  # the log holds exactly what the model was told
        assert attempt["seconds"] >= 0
        assert bool(attempt["error"]) == (attempt["status"] not in ("worked", "no_rows"))
    assert log[5]["seconds"] >= config.QUERY_SECONDS


def test_an_attempt_counts_even_if_the_query_crashes_the_tool(tool, monkeypatch):
    def crash(*_):
        raise MemoryError

    with monkeypatch.context() as patch, pytest.raises(MemoryError):
        patch.setattr("investigator.query_tool.run_query", crash)
        tool.run("SELECT 1 AS a", "crash")
    assert tool.run("SELECT 1 AS a", "next")["attempts_left"] == config.QUERY_ATTEMPTS - 2


def test_a_follow_up_saves_only_its_own_attempts_and_the_conversation_keeps_them_all(tool):
    tool.run("SELECT 1 AS a", "first question")
    tool.new_question()
    tool.run("SELECT 2 AS a", "follow-up")
    assert [attempt["query_id"] for attempt in tool.record()["queries"]] == ["Q2"]
    assert [attempt["query_id"] for attempt in tool.log] == ["Q1", "Q2"]


# Which layer stops which query


def run_with(connection, sql, allow_list=None):
    """Run SQL behind only the layers given, and return the error or None."""
    with contextlib.closing(connection):
        if allow_list:
            connection.set_authorizer(allow_list)
        try:
            connection.execute(sql).fetchall()
        except sqlite3.Error as error:
            return error


@pytest.mark.parametrize("name", HOSTILE)
def test_the_allow_list_alone_stops_all_but_the_second_statement(copy, tmp_path, name):
    allow_list = AllowList()
    error = run_with(sqlite3.connect(copy), HOSTILE[name].format(tmp=tmp_path.as_posix()), allow_list)
    assert allow_list.refused == (name != "two statements")
    assert error  # Python itself stops the second statement


@pytest.mark.parametrize("name", ["delete", "with delete"])
def test_the_read_only_connection_alone_stops_a_write_to_the_file(copy, name):
    assert run_with(open_read_only(copy), HOSTILE[name]).sqlite_errorcode == sqlite3.SQLITE_READONLY


@pytest.mark.parametrize("name", ["vacuum into", "attach", "temp table", "sqlite_master"])
def test_the_read_only_connection_alone_does_not_stop_the_rest(copy, tmp_path, name):
    """So the allow-list can't be left out."""
    assert run_with(open_read_only(copy), HOSTILE[name].format(tmp=tmp_path.as_posix())) is None


@pytest.mark.parametrize("sql", ["select count(*) from Orders", "SELECT Amount_Cents FROM REFUNDS", "SELECT 1 AS a; -- done"])
def test_letter_case_and_a_closing_semicolon_do_not_matter(tool, sql):
    assert tool.run(sql, "case")["status"] == "worked"


@pytest.mark.parametrize("sql", ["SELECT COUNT(*) FROM Sqlite_Schema", "SELECT Load_Extension('x')", "EXPLAIN DELETE FROM refunds", "VACUUM", "BEGIN"])
def test_other_forbidden_queries_are_refused(tool, sql):
    assert tool.run(sql, "forbidden")["status"] == "refused"


@pytest.mark.parametrize("sql", ["", "-- only a comment", "SELECT ?", "SELECT 1\0", "SELECT '\ud800'"])
def test_a_mistake_is_logged_as_failed_not_refused(tool, sql):
    """Python raises the same type of error for `?` as for a second statement."""
    result = tool.run(sql, "mistake")
    assert result["status"] == "failed" and result["error"]


# Limits


def test_a_cut_off_at_the_row_limit_says_so(tool):
    error = tool.run(NUMBERS.format(n=1000) + "SELECT i FROM n", "rows")["error"]
    assert error == "Cut off at the limit of 100 rows. Rows shown: 100, and more exist."


@pytest.mark.parametrize("width, shown", [(10_000, 1), (20_000, 0)])
def test_a_cut_off_at_the_size_limit_says_so(tool, width, shown):
    result = tool.run(WIDE_ROWS.format(n=width), "size")
    assert (result["status"], len(result["rows"])) == ("cut_off", shown)
    assert result["error"] == f"Cut off at the limit of 32 KB for a whole result. Rows shown: {shown}, and more exist."


def test_column_names_count_towards_the_size_limit(tool):
    result = tool.run(LONG_NAMES, "names")
    assert (result["status"], result["columns"]) == ("failed", [])
    assert "column names" in result["error"]


def test_an_eight_way_join_stops_at_the_time_limit_only_on_the_larger_data(tool):
    assert QueryTool(config.DATABASES["seed"]).run(EIGHT_WAY_JOIN, "join")["rows"] == [[4**8]]
    result = tool.run(EIGHT_WAY_JOIN, "join")
    assert (result["status"], result["rows"]) == ("timed_out", [])
    assert result["error"] == "Stopped at the time limit of 1 s."
    assert tool.log[-1]["seconds"] < 3 * config.QUERY_SECONDS


def test_a_large_value_and_long_sql_each_stop_at_their_own_limit(tool):
    doubled = "WITH RECURSIVE s(n, t) AS (SELECT 1, 'x' UNION ALL SELECT n + 1, t || t FROM s WHERE n < {n}) SELECT MAX(LENGTH(t)) FROM s"
    assert tool.run(doubled.format(n=16), "32 KB")["rows"] == [[2**15]]
    assert "blob too big" in tool.run(doubled.format(n=24), "8 MB")["error"]
    assert tool.run("SELECT 1 AS a /* " + "x" * 16_000 + " */", "under 16 KB")["status"] == "worked"
    assert "query string is too large" in tool.run("SELECT 1 AS a /* " + "x" * 20_000 + " */", "20 KB")["error"]


def test_a_locked_file_waits_no_longer_than_the_time_limit(copy):
    tool = QueryTool(copy)
    with contextlib.closing(sqlite3.connect(copy)) as other:
        other.execute("BEGIN EXCLUSIVE")
        started = time.perf_counter()
        result = tool.run("SELECT COUNT(*) FROM orders", "locked")
    assert (result["status"], result["error"]) == ("failed", "database is locked")
    assert time.perf_counter() - started < 3 * config.QUERY_SECONDS


# The hash, the file and saving


def test_the_hash_shows_a_change_made_by_another_program(copy):
    tool = QueryTool(copy)
    tool.run("DELETE FROM refunds", "write")
    assert tool.record()["database_hash_before"] == tool.record()["database_hash_after"]
    with contextlib.closing(sqlite3.connect(copy)) as other, other:
        other.execute("UPDATE refunds SET amount_cents = 1 WHERE refund_id = 'RF1'")
    assert tool.record()["database_hash_before"] != tool.record()["database_hash_after"]
    tool.new_question()
    assert tool.record()["database_hash_before"] == tool.record()["database_hash_after"]


def test_an_odd_path_opens_and_the_file_is_free_afterwards(copy):
    tool = QueryTool(copy)
    assert tool.run("SELECT COUNT(*) FROM orders", "path")["rows"] == [[13]]
    tool.run("DELETE FROM refunds", "refused")
    tool.run(NUMBERS.format(n=101) + "SELECT i FROM n", "cut off")
    copy.unlink()  # Windows refuses this while a connection is open


@pytest.mark.parametrize(
    "sql, reason",
    [
        ("SELECT CAST(order_id AS BLOB) AS raw FROM orders", "Column raw holds binary data"),
        ("SELECT order_id, -9e999 AS low FROM orders", "Column low holds an infinite number"),
    ],
)
def test_a_result_that_json_cannot_hold_fails_and_the_run_still_saves(tool, tmp_path, sql, reason):
    result = tool.run(sql, "refused result")
    assert (result["status"], result["columns"], result["rows"]) == ("failed", [], [])
    assert result["error"].startswith(reason)
    tool.run("DELETE FROM refunds", "refused query")
    saved = tmp_path / "run.json"
    saved.write_text(json.dumps(tool.record(), allow_nan=False, ensure_ascii=False), encoding="utf-8")
    assert json.loads(saved.read_text(encoding="utf-8")) == tool.record()
