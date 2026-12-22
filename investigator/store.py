"""Saved runs: one JSON file per question, and the replay that runs its queries and checks again.

A run's ID is its path under runs/ without the ending, such as `demo/1-net-sales`.
"""

import functools
import os
import re
import secrets
import subprocess
from datetime import datetime
from pathlib import Path

from . import config
from .files import read_json, write_json
from .load_checks import BadData
from .loop import CannotAsk, ask
from .model import ReplayModel

QUERY_PARTS = ("query_id", "sql", "purpose", "status", "columns", "rows")


class NoRun(Exception):
    """There is no saved run at this path or with this ID."""


def save(run, folder, name=None):
    """Write a run as soon as it ends, give it its ID, and return its path."""
    name = name or f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    path = Path(os.path.abspath(folder)) / f"{name}.json"
    run["id"], run["code_version"] = run_id(path), code_version()
    return write_json(path, run)


def run_id(path):
    path = Path(os.path.abspath(path)).with_suffix("")  # resolve() can add “\\?\” while another thread saves
    return (path.relative_to(config.RUNS) if path.is_relative_to(config.RUNS) else path).as_posix()


@functools.cache  # a running program keeps the code it started with
def code_version():
    """The last commit that changed the code or the prompt, and whether anything there is uncommitted."""

    def git(*command):
        return subprocess.run(["git", *command, "--", "investigator", "prompts"], cwd=config.ROOT, capture_output=True, text=True).stdout.strip()

    try:
        return (git("log", "-1", "--format=%h") or "unknown") + (" with uncommitted changes" if git("status", "--porcelain") else "")
    except OSError:  # git isn't installed
        return "unknown"


def read(run):
    """Load a run by its path or its ID. Its ID is where the file is now, so a moved copy can't pass for the original."""
    for path in (Path(run), config.RUNS / f"{run}.json"):
        saved = read_json(path) if path.is_file() else {}
        if "exchanges" in saved:
            return {**saved, "id": run_id(path)}
    raise NoRun(f"There is no saved run called {run}.")


def conversation(run):
    """A saved run after the runs it follows, oldest first."""
    saved = read(run)
    return [*(conversation(saved["parent"]) if saved["parent"] else []), saved]


def all_runs():
    """The ID of every saved run. Other JSON files under runs/ hold no exchanges."""
    return [run_id(path) for path in sorted(config.RUNS.rglob("*.json")) if "exchanges" in read_json(path)]


def rerun(run):
    """Replay a run after the runs it follows. Return the new conversation, and each (field, saved value, new value) that differs."""
    fresh = []  # the runs it follows go first, because it can cite their queries
    for saved in conversation(run):
        again = ask(saved["question"], ReplayModel(saved["exchanges"]), saved["data"], fresh, saved["exchanges"][0]["request"])
        fresh.append({**again, "id": saved["id"]})
    return fresh, list(_differences(_compared(saved), _compared(fresh[-1])))


def replay(run):
    """What differs when a saved run is replayed. A replay that can't run is a difference too."""
    try:
        return rerun(run)[1]
    except (BadData, CannotAsk, NoRun) as error:  # NoRun: the run it follows is missing
        return [("replay", "worked", str(error))]


def _compared(run):
    """What a replay must reproduce. Times differ, and so do SQLite's error texts between versions.

    The wording of a line that code writes may change, but not the amounts in it.
    """
    answer = run["answer"] or {}
    written = re.findall(r"−?\$[\d.,]*\d", str([answer.get(name) for name in ("headline", "notes", "drivers", "failures")]))
    parts = {name: run[name] for name in ("status", "report", "figures", "checks", "database_hash_before", "database_hash_after")}
    queries = [{name: query[name] for name in QUERY_PARTS} for query in run["queries"]]
    return {**parts, "queries": queries, "table": answer.get("table"), "amounts": written, "model_calls": len(run["exchanges"])}


def _differences(saved, new, field=""):
    if isinstance(saved, dict) and isinstance(new, dict):
        for name in sorted(saved.keys() | new.keys()):
            yield from _differences(saved.get(name), new.get(name), f"{field}.{name}" if field else name)
    elif isinstance(saved, list) and isinstance(new, list) and len(saved) == len(new):
        for number, pair in enumerate(zip(saved, new)):
            yield from _differences(*pair, f"{field}[{number}]")
    elif saved != new:
        yield field, saved, new


def known_difference(run, field):
    """The entry in runs/known-differences.json that explains this difference, or None. It also covers the parts of its field."""
    entries = [entry for entry in read_json(config.RUNS / "known-differences.json", []) if entry["run"] == run]
    return next((entry for entry in entries if f"{field}.".startswith((f"{entry['field']}.", f"{entry['field']}["))), None)
