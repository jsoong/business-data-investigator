"""Saved runs: one JSON file per question, and the replay that runs its queries and checks again.

A run's ID is its path under runs/ without the ending, such as `demo/1-net-sales`.
"""

import functools
import json
import secrets
import subprocess
from datetime import datetime
from pathlib import Path

from . import config
from .load_checks import BadData
from .loop import CannotAsk, ask
from .model import ReplayModel

QUERY_PARTS = ("query_id", "sql", "purpose", "status", "columns", "rows")


class NoRun(Exception):
    """There is no saved run at this path or with this ID."""


def save(run, folder, name=None):
    """Write a run as soon as it ends, give it its ID, and return its path."""
    path = Path(folder).resolve() / f"{name or f'{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}'}.json"
    run["id"], run["code_version"] = run_id(path), code_version()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(run, indent=1, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")  # for half a character, which JSON can escape
    return path


def run_id(path):
    path = Path(path).resolve().with_suffix("")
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
    """Load a run by its path or its ID."""
    for path in (Path(run), config.RUNS / f"{run}.json"):
        if path.is_file():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if "exchanges" in saved:
                return saved
    raise NoRun(f"There is no saved run called {run}.")


def conversation(run):
    """A saved run after the runs it follows, oldest first."""
    saved = read(run)
    return [*(conversation(saved["parent"]) if saved["parent"] else []), saved]


def all_runs():
    """The ID of every saved run. Other JSON files under runs/ hold no exchanges."""
    return [run_id(path) for path in sorted(config.RUNS.rglob("*.json")) if "exchanges" in json.loads(path.read_text(encoding="utf-8"))]


def rerun(run):
    """Ask a saved question again with its saved replies. Return the new conversation, and each (field, saved value, new value) that differs.

    Every query and check runs again. The runs it follows go first, because it can cite their queries.
    """
    fresh = []
    for saved in conversation(run):
        again = ask(saved["question"], ReplayModel(saved["exchanges"]), saved["data"], fresh, saved["exchanges"][0]["request"])
        fresh.append({**again, "id": saved["id"], "code_version": code_version()})
    return fresh, list(_differences(_compared(saved), _compared(fresh[-1])))


def replay(run):
    """What differs when a saved run is replayed. A replay that can't run is a difference too."""
    try:
        return rerun(run)[1]
    except (BadData, CannotAsk) as error:
        return [("replay", "worked", str(error))]


def _compared(run):
    """What a replay must reproduce. Times differ, and so do SQLite's error texts between versions."""
    parts = {name: run[name] for name in ("status", "report", "figures", "checks", "database_hash_before", "database_hash_after")}
    queries = [{name: query[name] for name in QUERY_PARTS} for query in run["queries"]]
    return {**parts, "queries": queries, "table": (run["answer"] or {}).get("table"), "model_calls": len(run["exchanges"])}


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
    path = config.RUNS / "known-differences.json"
    for entry in json.loads(path.read_text(encoding="utf-8")) if path.exists() else []:
        if entry["run"] == run and (field == entry["field"] or field.startswith((f"{entry['field']}.", f"{entry['field']}["))):
            return entry
    return None
