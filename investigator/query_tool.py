"""The read-only query tool. Three layers stop a bad query, and each does a different job.

1. The allow-list (`AllowList`). SQLite asks it about each action in a query. It allows reads of three
   tables and refuses the rest: writes, PRAGMA, ATTACH, VACUUM, temp tables, SQLite's own tables and
   load_extension.
2. The one-statement limit. Python raises an error if anything follows the first statement, before
   any of it runs. In `SELECT 1; DELETE FROM refunds`, the allow-list only ever sees the SELECT.
3. The read-only connection (`open_read_only`). SQLite can't write to the database file, even if the
   allow-list missed something. It can't replace the allow-list, because ATTACH, VACUUM INTO and temp
   tables write somewhere else.

The attempt counter is separate. It is the length of the log, which `QueryTool.run` adds to first.
"""

import contextlib
import hashlib
import json
import math
import sqlite3
import time
from pathlib import Path

from . import config

TABLES = ("customers", "orders", "refunds")
INTERNAL = ("sqlite_", "pragma_", "json_", "jsonb_")  # how the names of SQLite's own tables start
RESULT_FIELDS = ("query_id", "status", "columns", "rows", "error", "attempts_left")


class QueryTool:
    """Runs and logs the queries of one conversation."""

    def __init__(self, database_path):
        self.database_path = Path(database_path)
        self.log = []  # every attempt in the conversation, so query IDs keep counting
        self.new_question()

    def new_question(self):
        """Start a question with six new attempts."""
        self._first = len(self.log)
        self._hash_before = file_hash(self.database_path)

    def run(self, sql, purpose):
        """Log an attempt, run it if the question has any left, and return what the model may see."""
        used = len(self.log) - self._first
        attempt = {
            "query_id": f"Q{len(self.log) + 1}",
            "sql": sql,
            "purpose": purpose,
            "attempts_left": max(0, config.QUERY_ATTEMPTS - used - 1),
        }
        self.log.append(attempt)  # counted before it runs, so no error can give an attempt back
        started = time.perf_counter()
        if used < config.QUERY_ATTEMPTS:
            outcome = run_query(self.database_path, sql)
        else:
            outcome = _outcome("over_limit", f"Not run: all {config.QUERY_ATTEMPTS} attempts for this question are used.")
        attempt.update(outcome, seconds=round(time.perf_counter() - started, 3))
        return {name: attempt[name] for name in RESULT_FIELDS}

    def record(self):
        """What to save for the current question. Call it when the question ends, however it ended."""
        return {
            "database_hash_before": self._hash_before,
            "database_hash_after": file_hash(self.database_path),
            "queries": self.log[self._first :],
        }


class AllowList:
    """SQLite calls this for each action in a query. `refused` tells a refusal from any other error."""

    def __init__(self):
        self.refused = False

    def __call__(self, action, name, detail, database, source):
        if _is_allowed(action, name, detail):
            return sqlite3.SQLITE_OK
        self.refused = True
        return sqlite3.SQLITE_DENY


def _is_allowed(action, name, detail):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
        return True
    if action == sqlite3.SQLITE_FUNCTION:
        return detail.lower() != "load_extension"
    if action == sqlite3.SQLITE_READ:  # `detail` is the column
        table = name.lower()
        # COUNT(*) names no column. The table can then be a WITH clause, which may have any name.
        return table in TABLES or (not detail and not table.startswith(INTERNAL))
    return False


def open_read_only(database_path):
    address = Path(database_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(address, uri=True, timeout=config.QUERY_SECONDS)  # this timeout only covers locks


def run_query(database_path, sql):
    """Run one query on its own connection, and return its status, columns, rows and error."""
    allow_list = AllowList()
    with contextlib.closing(open_read_only(database_path)) as connection:
        connection.set_authorizer(allow_list)
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, config.VALUE_BYTES)
        connection.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, config.SQL_BYTES)
        deadline = time.perf_counter() + config.QUERY_SECONDS
        connection.set_progress_handler(lambda: time.perf_counter() > deadline, config.STEPS_PER_TIME_CHECK)
        try:
            return _read_result(connection.execute(sql))
        except (sqlite3.Error, ValueError) as error:  # ValueError: text or a value that can't be saved
            return _explain(error, allow_list.refused)


def _explain(error, refused):
    """Turn an error into a status. A refusal by the allow-list is known from its flag, not from the words."""
    if refused:
        return _outcome("refused", f"Refused: a query may only read {', '.join(TABLES)}. SQLite says: {error}")
    if isinstance(error, sqlite3.ProgrammingError) and "one statement" in str(error):
        return _outcome("refused", f"Refused: {error}")  # Python has no code for this, only these words
    if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
        return _outcome("timed_out", f"Stopped at the time limit of {config.QUERY_SECONDS} s.")
    return _outcome("failed", str(error))


def _read_result(cursor):
    """Read rows until they end or reach a limit. One row past the row limit shows that there were more."""
    if cursor.description is None:
        raise ValueError("There is no query in this SQL.")
    columns = [column[0] for column in cursor.description]
    rows, size = [], _size(columns)
    if size > config.RESULT_BYTES:
        raise ValueError(f"The column names alone are over {config.RESULT_BYTES // 1024} KB.")
    for row in cursor:
        if len(rows) == config.RESULT_ROWS:
            return _cut_off(columns, rows, f"{config.RESULT_ROWS} rows")
        for column, value in zip(columns, row):
            _check_value(column, value)
        size += _size(row)
        if size > config.RESULT_BYTES:
            return _cut_off(columns, rows, f"{config.RESULT_BYTES // 1024} KB for a whole result")
        rows.append(list(row))
    return _outcome("worked" if rows else "no_rows", columns=columns, rows=rows)


def _check_value(column, value):
    if isinstance(value, bytes):
        raise ValueError(f"Column {column} holds binary data, which can't be saved. Return it as text instead.")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"Column {column} holds an infinite number, which can't be saved.")


def _size(values):
    """Bytes this takes up in the saved run, and about what the model is sent."""
    return len(json.dumps(values, ensure_ascii=False).encode())


def _cut_off(columns, rows, limit):
    return _outcome("cut_off", f"Cut off at the limit of {limit}. Rows shown: {len(rows)}, and more exist.", columns, rows)


def _outcome(status, error=None, columns=(), rows=()):
    return {"status": status, "columns": list(columns), "rows": list(rows), "error": error}


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
