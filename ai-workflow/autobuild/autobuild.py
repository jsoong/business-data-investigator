#!/usr/bin/env python3
"""Build the Business Data Investigator unattended with Claude Code.

    python autobuild.py setup     answer everything once, before the build
    python autobuild.py run       build; run it again after any interruption
    python autobuild.py status    show progress from another window

One Claude Code session runs per stage, in its own git worktree. This script checks each stage,
makes every live API call, merges, removes the worktree and logs the time. Claude Code never sees
the API key. Standard library only.
"""

import argparse
import contextlib
import ctypes
import dataclasses
import datetime as dt
import getpass
import hashlib
import html
import json
import os
import queue
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import uuid
from pathlib import Path

KIT = Path(__file__).resolve().parent
REPO = KIT / "business-data-investigator"
STATE = KIT / "state"
VENV = KIT / "venv"
WINDOWS = os.name == "nt"
PYTHON = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")

MODEL = "claude-opus-5-6"
TOOLS = "PowerShell,Bash,Read,Edit,Write,Grep,Glob"
MINIMUM_CLAUDE = (2, 1, 354)  # the first version that knows Opus 5.6
CLOCK_HOURS = 8
SECRET = r"(sk-ant-|ghp_|github_pat_)[A-Za-z0-9]|(^|[^A-Za-z0-9])AIza[A-Za-z0-9_-]{35}"  # saved replies hold base64, which can contain AIza by chance
SEED_ANSWER = ["$20.00", "$70.00", "$100.00", "$10.00", "$30.00"]  # from the starter pack's expected results, as P2 words them
TIME_BLOCK = r"<!-- time -->.*?<!-- /time -->"
MAX_LINES, MAX_FILE_LINES = 1600, 300
REPAIRS, SIZE_REPAIRS, RESTARTS = 6, 2, 5
STALL_MINUTES = 45
BACKOFF = [1, 2, 5, 10, 15, 30]  # minutes

FROZEN = ["data/seed", "tests/test_acceptance.py", "expected/owner_totals.json", "ai-workflow/build-spec.md",
          "expected/seed_hashes.json",
          "ai-workflow/owner-facts.json", "ai-workflow/build-log.json", "ai-workflow/autobuild"]
FROZEN_AFTER_KEY = ["data/extended.sqlite", "expected/answer_key.json", "expected/eval_rules.json"]


@dataclasses.dataclass(frozen=True)
class Stage:
    name: str
    effort: str  # high for low and medium complexity, xhigh for high complexity
    minutes: int  # a first guess, which real times correct
    title: str
    latest_start: int | None = None  # skipped when the clock is past this many minutes
    drop_after: int | None = None  # dropped after this many repairs, instead of stopping the build


STAGES = [
    Stage("answer-key", "high", 20, "added rows, answer key and pass rules"),
    Stage("data-core", "high", 30, "load checks, recalculation and live check"),
    Stage("query-tool", "xhigh", 35, "read-only query tool and its limits"),
    Stage("engine", "xhigh", 90, "investigation loop, answer checks, saving and replay"),
    Stage("page", "high", 70, "page, statuses, export and the first 15 live answers"),
    Stage("one-change", "xhigh", 45, "one change from the failures, then 15 more answers", 360, REPAIRS),
    Stage("extras", "high", 30, "optional extras", 330, 3),
    Stage("documents", "high", 45, "README, usage note, results and AI setup files"),
    Stage("audit", "xhigh", 45, "check of everything against the spec, then a clean clone"),
]


# What each stage exists to prove. It can't merge until the step has run and worked, whatever the checks say.
MUST_RUN = {"data-core": "investigator.live_check", "engine": "investigator demo", "page": "investigator eval --tag before",
            "one-change": "investigator eval --tag", "audit": "clean clone"}


class Halt(Exception):
    """Something only the owner can fix."""


# ---------------------------------------------------------------- small helpers

def now():
    return dt.datetime.now().astimezone()


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{path.name} isn't valid JSON: {error}") from error


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    for attempt in range(20):
        try:
            temporary.write_text(text, encoding="utf-8", newline="\n")
            os.replace(temporary, path)
            return
        except PermissionError:  # Windows refuses while a virus scanner or another window has the file open
            if attempt == 19:
                raise
            time.sleep(0.5)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def git(*args, cwd=None, check=True):
    done = subprocess.run(["git", *args], cwd=cwd or REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and done.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {(done.stderr or done.stdout).strip()}")
    return done.stdout.rstrip() if check else done


def commit(message, *paths, cwd=None):
    """Commit the given paths, if they changed. Returns True when it made a commit."""
    present = [p for p in paths if (Path(cwd or REPO) / p).exists() or git("ls-files", p, cwd=cwd)]
    if present:
        git("add", "-A", "--", *present, cwd=cwd)
    if git("diff", "--cached", "--quiet", cwd=cwd, check=False).returncode == 0:
        return False
    git("commit", "-q", "-m", message, "-m", "Automated-by: ai-workflow/autobuild/autobuild.py", cwd=cwd)
    return True


@contextlib.contextmanager
def scratch_copy(folder):
    """A throwaway copy of a checkout, for checks that would change files."""
    with tempfile.TemporaryDirectory(prefix="bdi-", ignore_cleanup_errors=True) as temporary:
        target = Path(temporary) / "copy"
        shutil.copytree(folder, target, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", ".pytest_cache"))
        yield target


def tail(text, lines=60):
    return "\n".join(text.strip().splitlines()[-lines:])


# ---------------------------------------------------------------- the API key, kept away from Claude Code

def dpapi(data, protect):
    """Encrypt or decrypt bytes for this Windows account."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source, result = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    crypt32 = ctypes.windll.crypt32
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


def save_key(key):
    STATE.mkdir(exist_ok=True)
    path = STATE / "api-key.bin"
    path.write_bytes(dpapi(key.encode(), True) if WINDOWS else key.encode())
    if not WINDOWS:
        path.chmod(0o600)


def load_key():
    path = STATE / "api-key.bin"
    if not path.exists():
        raise Halt("No API key is saved. Run setup again.")
    data = path.read_bytes()
    return (dpapi(data, False) if WINDOWS else data).decode()


def app_env(key=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC_", "CLAUDE"))}
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", VIRTUAL_ENV=str(VENV))
    env["PATH"] = str(PYTHON.parent) + os.pathsep + env.get("PATH", "")
    if key:
        env["ANTHROPIC_API_KEY"] = key
    return env


def stranger_env(venv):
    """What someone else's terminal would have: no build venv, and no UTF-8 mode to hide an encoding bug."""
    env = app_env()
    del env["PYTHONUTF8"]
    env["VIRTUAL_ENV"] = str(venv)
    env["PATH"] = env["PATH"].replace(str(PYTHON.parent), str((venv / PYTHON.relative_to(VENV)).parent), 1)
    return env


def claude_env():
    """No API key, so Claude Code uses the subscription. Nothing that would override the flags."""
    env = app_env()
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH"):
        if name in os.environ:
            env[name] = os.environ[name]
    env.update(
        CLAUDE_CODE_RETRY_WATCHDOG="1",  # wait for a usage limit to reset, then carry on
        CLAUDE_CODE_USE_POWERSHELL_TOOL="1",  # a Bash deny rule would otherwise turn PowerShell off
        CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
        DISABLE_AUTOUPDATER="1",
        BASH_DEFAULT_TIMEOUT_MS="300000",
    )
    return env


# ---------------------------------------------------------------- state, time and status

class Progress:
    def __init__(self):
        self.path = STATE / "state.json"
        self.data = read_json(self.path, {"stages": {}, "clock": 0, "waited": 0})
        self.options = argparse.Namespace(every=5, ntfy=None, push=False, my_change=False)
        self.current = None
        self.activity = ""
        self.waiting_until = None
        self.waiting_for = "usage limit"
        self.last_print = 0

    def stage(self, name):
        return self.data["stages"].setdefault(name, {"status": "waiting", "clock": 0, "waited": 0, "sessions": 0, "repairs": 0, "live": []})

    def save(self):
        write_json(self.path, self.data)

    def tick(self, seconds, waiting=False):
        # A laptop that slept shows up as one long gap, which isn't work.
        seconds = min(max(seconds, 0), 60)
        field = "waited" if waiting else "clock"
        self.data[field] += seconds
        if self.current:
            self.stage(self.current.name)[field] += seconds

    def minutes(self):
        """Minutes on the eight-hour clock, with the owner's own work on the data."""
        facts = read_json(STATE / "owner-facts.json", {})
        return self.data["clock"] / 60 + (facts.get("data_prep_minutes") or 0)

    def remaining(self):
        """Seconds of work left, as (low, high). Real times correct the first guesses."""
        done = [(s, self.stage(s.name)) for s in STAGES if self.stage(s.name)["status"] == "done"]
        guess, real = sum(s.minutes * 60 for s, _ in done), sum(d["clock"] for _, d in done)
        pace = min(max(real / guess, 0.25), 4) if guess else 1
        left = 0
        for stage in STAGES:
            entry = self.stage(stage.name)
            if entry["status"] in ("waiting", "running"):
                left += max(stage.minutes * 60 * pace - entry["clock"], 5 * 60)
        spread = 0.6 if not done else 0.35
        return left * (1 - spread), left * (1 + spread)

    def eta(self):
        low, high = self.remaining()
        start = max(now(), self.waiting_until or now())
        first, last = start + dt.timedelta(seconds=low), start + dt.timedelta(seconds=high)
        day = "" if last.date() == now().date() else f" {last:%a}"
        return f"{first:%H:%M}–{last:%H:%M}{day}"

    def line(self):
        if not self.current:
            finished = all(self.stage(s.name)["status"] in ("done", "skipped", "dropped") for s in STAGES)
            return f"finished · clock {self.minutes() / 60:.1f} h" if finished else "not running"
        number = STAGES.index(self.current) + 1
        entry = self.stage(self.current.name)
        text = (f"stage {number}/{len(STAGES)} {self.current.name} ({self.current.effort}) · {entry['clock'] / 60:.0f} min in"
                f" · clock {self.minutes() / 60:.1f} h · done about {self.eta()}")
        if self.waiting_until and self.waiting_until > now():
            return text + f" · waiting until {self.waiting_until:%a %H:%M} ({self.waiting_for})"
        return text + (f" · {self.activity}" if self.activity else "")

    def table(self):
        rows = ["| Stage | Effort | Status | Minutes | Waited | Repairs |", "| --- | --- | --- | --- | --- | --- |"]
        for stage in STAGES:
            entry = self.stage(stage.name)
            rows.append(f"| {stage.name} | {stage.effort} | {entry['status']} | {entry['clock'] / 60:.0f} | {entry['waited'] / 60:.0f} | {repairs_so_far(entry)} |")
        return "\n".join(rows)

    def report(self, force=False):
        if not force and (not self.current or time.monotonic() - self.last_print < self.options.every * 60):
            return
        self.last_print = time.monotonic()
        line = self.line()
        print(f"[{now():%H:%M}] {line}", flush=True)
        self.save()
        with contextlib.suppress(OSError):  # a status file that can't be written is no reason to stop
            write_text(STATE / "STATUS.md", f"# Build status\n\nUpdated {now():%Y-%m-%d %H:%M}\n\n{line}\n\n{self.table()}\n")

    def notify(self, text):
        print(f"[{now():%H:%M}] {text}", flush=True)
        if self.options.ntfy:
            with contextlib.suppress(Exception):
                request = urllib.request.Request(f"https://ntfy.sh/{self.options.ntfy}", text.encode("utf-8"), {"Title": "BDI build"})
                urllib.request.urlopen(request, timeout=10).close()


progress = None  # set in main()


# ---------------------------------------------------------------- running programs

def kill_tree(process):
    if process.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def stream(command, cwd, env, on_line, stdin="", stall_minutes=STALL_MINUTES, error_log=None):
    """Run a program and pass on each line of output while keeping time. Returns its exit code, or None if it stalled."""
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
    errors = open(error_log, "a", encoding="utf-8") if error_log else subprocess.STDOUT
    process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                               text=True, encoding="utf-8", errors="replace", **group)
    lines = queue.Queue()

    def read():
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    try:
        with contextlib.suppress(OSError):
            process.stdin.write(stdin)
            process.stdin.close()
        last_tick, silent = time.time(), 0
        while True:
            try:
                line = lines.get(timeout=5)
            except queue.Empty:
                line = ""
            gap, last_tick = time.time() - last_tick, time.time()
            waiting = bool(progress.waiting_until and progress.waiting_until > now())
            progress.tick(gap, waiting)
            progress.report()
            if line is None:
                return process.wait()
            silent = 0 if line or waiting else silent + min(gap, 60)
            if line:
                on_line(line)
            if silent > stall_minutes * 60:
                return None
    finally:
        kill_tree(process)
        process.stdout.close()
        if error_log:
            errors.close()


def run_app(arguments, cwd, key=None, minutes=20):
    """Run the project's own Python. Returns (exit code, output)."""
    output = []
    code = stream([str(PYTHON), *arguments], cwd, app_env(key), output.append, stall_minutes=minutes)
    return code, "".join(output)


def pause(minutes, reason):
    progress.waiting_until, progress.waiting_for = now() + dt.timedelta(minutes=minutes), "then trying again"
    progress.report(force=True)
    print(f"         {reason}", flush=True)
    while progress.waiting_until > now():
        step = min(15, max(0.1, (progress.waiting_until - now()).total_seconds()))
        time.sleep(step)
        progress.tick(step, waiting=True)
        progress.report()
    progress.waiting_until = None


# ---------------------------------------------------------------- Claude Code

def claude_flags(effort):
    return ["-p", "--model", MODEL, "--effort", effort, "--permission-mode", "auto", "--permission-prompts", "none",
            "--tools", TOOLS, "--strict-mcp-config", "--autocompact", "700k", "--setting-sources", "project",
            "--output-format", "stream-json", "--verbose"]


def worktree_name(stage):
    return f"bdi-{STAGES.index(stage) + 1:02}-{stage.name}"


def worktree_path(stage):
    return REPO / ".claude" / "worktrees" / worktree_name(stage)


def describe(block):
    data = block.get("input") or {}
    detail = data.get("description") or data.get("file_path") or data.get("pattern") or data.get("command") or ""
    detail = Path(detail).name if data.get("file_path") else detail.splitlines()[0] if detail else ""
    return f"{block.get('name')}: {detail[:60]}"


def announce_limit(stage, until):
    days = (until - now()).total_seconds() / 86400
    note = f" That's {days:.1f} days away. To go on sooner, turn on extra usage for your plan, press Ctrl+C and run the same command." if days > 0.25 else ""
    progress.notify(f"Usage limit reached in stage {stage.name}. It carries on by itself after {until:%a %b %d %H:%M}.{note}")


def claude_session(stage, entry, prompt):
    """One run of Claude Code. Returns (outcome, detail)."""
    folder = worktree_path(stage)
    fresh = not entry.get("session") or not folder.exists()
    if fresh:
        entry["session"] = str(uuid.uuid4())
        entry["sessions"] += 1
        target = ["--worktree", worktree_name(stage), "--session-id", entry["session"]]
    else:
        target = ["--resume", entry["session"]]
    command = [shutil.which("claude"), *claude_flags(entry["effort"]), *target]
    entry["command"] = " ".join(["claude", *claude_flags(entry["effort"]), "--worktree", worktree_name(stage)])
    entry.update(delivered=True, phase="session")
    progress.save()

    seen = {"result": None, "folder": None, "version": None}
    entry["resets_at"] = None
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    log = STATE / "logs" / f"{worktree_name(stage)}.jsonl"
    errors = log.with_suffix(".stderr.txt")
    error_start = errors.stat().st_size if errors.exists() else 0

    def on_line(line):
        with open(log, "a", encoding="utf-8") as file:
            file.write(line)
        try:
            event = json.loads(line)
        except ValueError:
            return
        kind, subtype = event.get("type"), event.get("subtype")
        if kind == "system" and subtype == "api_retry":
            limit = event.get("usage_limit") or {}
            progress.waiting_for = "usage limit" if limit else f"retrying after {event.get('error') or 'an error'}"
            if limit.get("resets_at"):
                until = dt.datetime.fromtimestamp(limit["resets_at"]).astimezone()
                if progress.waiting_until is None:
                    announce_limit(stage, until)
            else:
                until = now() + dt.timedelta(milliseconds=event.get("retry_delay_ms") or 0)
            progress.waiting_until = until
            progress.report(force=bool(limit))
            return
        if kind in ("assistant", "user", "result"):  # other events can arrive while it's still waiting
            progress.waiting_until = None
        if kind == "system" and subtype == "init":
            seen.update(folder=event.get("cwd"), version=event.get("claude_code_version"))
            entry["claude_code"] = seen["version"] or entry.get("claude_code")
        elif kind == "rate_limit_event" and (event.get("rate_limit_info") or {}).get("status") == "rejected":
            entry["resets_at"] = event["rate_limit_info"].get("resetsAt")  # "allowed_warning" is only a warning
        elif kind == "assistant":
            for block in event["message"].get("content", []):
                if block.get("type") == "tool_use":
                    progress.activity = describe(block)
        elif kind == "result":
            seen["result"] = event

    code = stream(command, REPO, claude_env(), on_line, stdin=prompt, error_log=errors)
    progress.waiting_until, progress.activity = None, ""
    stderr = errors.read_bytes()[error_start:].decode("utf-8", "replace")
    outcome = classify(code, seen["result"], stderr)
    if outcome[0] == "done" and seen["folder"] and Path(seen["folder"]).resolve() != folder.resolve():
        outcome = ("lost", "the session didn't run in its worktree")
    if outcome[0] == "done":
        write_text(STATE / "summaries" / f"{worktree_name(stage)}.md", seen["result"].get("result") or "")
    entry["phase"] = "gate" if outcome[0] == "done" else "session"
    progress.save()
    return outcome


def classify(code, result, stderr):
    """Exit codes alone mislead: a run can exit 1 after finishing, because one action was blocked."""
    if code is None:
        return "stalled", f"no output for {STALL_MINUTES} minutes"
    result = result or {}
    status = result.get("api_error_status")
    if result.get("subtype") == "success" and result.get("terminal_reason") in ("completed", None) and not status and not result.get("is_error"):
        return "done", ""
    text = " ".join([str(result.get("result") or ""), " ".join(map(str, result.get("errors") or [])), stderr]).strip()
    detail = tail(text, 5) or f"exit code {code}"
    if re.search(r"No conversation found|cannot resume into worktree|could not verify worktree", text):
        return "lost", detail
    if status == 429 or re.search(r"hit your ([\w'-]+ )*limit", text):
        return "limit", detail
    if status in (401, 403) or re.search(r"/login|Not logged in|Invalid API key", text):
        return "sign-in", detail
    if re.search(r"credit balance is too low", text, re.I):
        return "billing", detail
    return ("api-error" if result else "crashed"), detail


def request(entry, text):
    """Set the next thing to ask for. It's remembered, so a restart can ask again."""
    entry.update(task=text, delivered=False, phase="session")
    progress.save()


def repairs_so_far(entry):
    return entry["repairs"] + entry.get("size_repairs", 0)


def next_message(stage, entry):
    if not entry.get("session") or not worktree_path(stage).exists():  # a new session knows nothing yet
        if not entry["sessions"]:
            return entry["task"]
        text = f"{stage_prompt(stage)}\n\nEarlier sessions did some of this work on this branch. Read `git log` and `git status` first, and keep it."
        return f"{text}\n\n{entry['task']}" if repairs_so_far(entry) else text
    if not entry["delivered"]:
        return entry["task"]
    note = "This session was interrupted. Check `git status` and `git log`, then carry on from where you stopped."
    return f"{note} The last request was:\n\n{entry['task']}" if repairs_so_far(entry) else note


def work(stage, entry):
    """Keep one request going through limits, crashes and restarts until Claude Code finishes it."""
    failures, told = 0, False
    while True:
        message, started = next_message(stage, entry), entry["clock"]
        outcome, detail = claude_session(stage, entry, message)
        if outcome == "done":
            return
        if outcome in ("sign-in", "billing"):
            raise Halt(f"Claude Code needs you: {detail}\nRun `claude`, fix it there, then run this again.")
        if entry["clock"] - started > 5 * 60:
            failures = 0
        if outcome == "limit":
            if entry["resets_at"]:
                announce_limit(stage, dt.datetime.fromtimestamp(entry["resets_at"]).astimezone())
            elif not told:
                progress.notify(f"Usage limit reached in stage {stage.name}, with no reset time given. It tries again every 15 minutes.")
            told = True
            pause(max(1, (entry["resets_at"] - time.time()) / 60 + 1) if entry["resets_at"] else 15, f"{outcome}: {detail}")
            continue
        told = False
        wait = BACKOFF[min(failures, len(BACKOFF) - 1)]
        failures += 1
        if failures > 12:
            raise Halt(f"Claude Code failed 12 times in a row without progress: {detail}")
        if outcome == "lost":
            entry["session"], wait = None, 0.05
        pause(wait, f"{outcome}: {detail}")


# ---------------------------------------------------------------- checks on each stage

@dataclasses.dataclass
class Problem:
    text: str
    soft: bool = False


def dirty_files(folder):
    """Uncommitted files, apart from live results that this script commits itself."""
    lines = git("status", "--porcelain", cwd=folder).splitlines()
    return [line for line in lines if not re.search(r'^.. "?(runs/|docs/eval-)', line)]


def check_common(stage, entry, folder):
    problems = []
    branch = git("branch", "--show-current", cwd=folder)
    if branch != f"worktree-{worktree_name(stage)}":
        problems.append(Problem(f"The worktree is on branch `{branch}`, not the one it started on. Put the work back on `worktree-{worktree_name(stage)}`."))
        return problems
    if dirty_files(folder):
        problems.append(Problem("Uncommitted files:\n" + "\n".join(dirty_files(folder))))
    if git("rev-parse", "HEAD", cwd=folder) == entry["base"] and stage.name not in ("audit", "one-change"):
        problems.append(Problem("There are no commits for this stage."))
    frozen = FROZEN + ([] if stage.name == "answer-key" else FROZEN_AFTER_KEY)
    changed = git("diff", "--name-only", f"{entry['base']}..HEAD", "--", *frozen, cwd=folder)
    if changed:
        problems.append(Problem(f"These files are frozen and must match commit {entry['base'][:9]}:\n{changed}"))
    answers = git("diff", "--name-only", "--diff-filter=MDR", f"{entry['base']}..HEAD", "--", "runs", cwd=folder).splitlines()
    answers = [name for name in answers if re.match(r"runs/eval-", name) and not name.endswith(("summary.json", "verdicts.json", "decision.json"))]
    if answers:
        problems.append(Problem("Saved evaluation answers are evidence, so no later stage may change or delete them. Restore these:\n" + "\n".join(answers)))
    if re.search(SECRET, git("log", "-p", f"{entry['base']}..HEAD", cwd=folder)):
        problems.append(Problem("A commit on this branch holds text that looks like an API key or token, and a later commit can't take it out of the history. "
                                "In tests and documents, write `<your-key>`. Fix the file, then rebuild this branch's commits: "
                                f"`git reset --soft {entry['base'][:12]}`, and commit again in the order the stage asks for."))
    code, output = run_app(["-m", "pytest", "-q"], folder)
    if code:
        problems.append(Problem(f"`python -m pytest -q` exited with {code}:\n{tail(output)}"))
    return problems + check_frozen_tests(stage, folder)


def check_frozen_tests(stage, folder):
    """The frozen tests skip a module that isn't there yet, so once it's due, a skip has to count as a failure."""
    target = {"answer-key": None, "data-core": "::test_recalculated_figures"}.get(stage.name, "")
    if target is None:
        return []
    arguments = ["-m", "pytest", "-q", "-rs", "-o", "addopts=", f"tests/test_acceptance.py{target}"]
    code, output = run_app(arguments, folder)
    if code or re.search(r"skipped|deselected|xfailed|xpassed", output, re.I) or not re.search(r"\d+ passed", output):
        return [Problem(f"Every frozen acceptance test due by this stage must run and pass, with none skipped. `python {' '.join(arguments)}` exited with {code}:\n{tail(output)}")]
    return []


def check_size(entry, folder):
    """Too much code is worth two tries. After that it's noted and out of the way, so every other check still has to pass."""
    sizes = {p.name: len(p.read_text(encoding="utf-8").splitlines()) for p in (folder / "investigator").rglob("*.py")}
    long = {name: size for name, size in sizes.items() if size > MAX_FILE_LINES}
    if sum(sizes.values()) <= MAX_LINES and not long:
        entry.pop("unmet", None)
        return []
    text = (f"`investigator/` has {sum(sizes.values())} lines of Python (limit {MAX_LINES}); files over {MAX_FILE_LINES}: {long or 'none'}. "
            "Simplify it without removing a requirement.")
    if entry.get("size_repairs", 0) < SIZE_REPAIRS:
        return [Problem(text, soft=True)]
    if not entry.get("unmet"):
        progress.notify(f"{progress.current.name}: the code is still too long, so that's noted and the other checks go on.")
    entry["unmet"] = [text]
    return []


def expect(folder, arguments, wanted, why, key=None):
    code, output = run_app(["-m", "investigator", *arguments], folder, key)
    if code == wanted:
        return []
    return [Problem(f"`python -m investigator {' '.join(arguments)}` exited with {code}, not {wanted}. {why}\n{tail(output)}")]


def live(entry, folder, arguments, module="investigator", accept=(0,), tries=1):
    """A step that needs the API key. Outages wait and retry; anything else goes back to the session."""
    outages = 0
    while True:
        code, output = run_app(["-m", module, *arguments], folder, load_key(), minutes=30)
        name = " ".join([module, *arguments])
        entry["live"].append({"command": f"python -m {name}", "exit": code, "last_line": tail(output, 1)[:300], "at": now().isoformat(timespec="seconds")})
        progress.save()
        if code in accept:
            return []
        if code == 3:
            last = tail(output, 1)
            if re.search(r"key|credit|billing", last, re.I) and not re.search(r"rate limit|overload|timed? ?out", last, re.I):
                raise Halt(f"The app's API key was refused: {last}. Check the key and credits in the Claude Console, then run setup again.")
            if outages >= 10:
                raise Halt(f"The Claude API stayed unavailable: {last}")
            pause(BACKOFF[min(outages, len(BACKOFF) - 1)], f"the app's live call failed: {last}")
            outages += 1
            continue
        tries -= 1
        if tries <= 0:
            return [Problem(f"The live step `python -m {name}` exited with {code}. Its saved runs are in this worktree, uncommitted. "
                            "Read them and fix the cause, but don't edit or delete them. Once the code changes, the runner sets them aside and starts the step again.\n"
                            f"{tail(output)}")]


def evaluate(entry, folder, tag, *options):
    """Run one evaluation set. `eval` skips saved answers, so an outage can resume, but only while the code is the same."""
    version = [git("rev-parse", f"HEAD:{part}", cwd=folder, check=False).stdout.strip() for part in ("investigator", "prompts")]
    versions, saved = entry.setdefault("eval_code", {}), folder / f"runs/eval-{tag}"
    if saved.exists() and versions.get(tag, version) != version:
        answers = len([p for p in saved.glob("*.json") if p.name not in ("summary.json", "verdicts.json", "decision.json")])
        number = len(entry.setdefault("set_aside", [])) + 1
        entry["set_aside"].append({"tag": tag, "answers": answers, "reason": "the code or prompt changed during a repair, so the set was started again"})
        (STATE / "set-aside").mkdir(exist_ok=True)
        shutil.move(saved, STATE / "set-aside" / f"{tag}-{number}")
        (folder / f"docs/eval-{tag}.md").unlink(missing_ok=True)
    versions[tag] = version
    progress.save()
    return live(entry, folder, ["eval", "--tag", tag, *options])


def check_answer_key(entry, folder):
    problems = []
    if (folder / "investigator").exists():
        problems.append(Problem("`investigator/` exists, but no app code may exist before the answer key is merged."))
    try:
        key = read_json(folder / "expected/answer_key.json")
        owner = read_json(folder / "expected/owner_totals.json")
        seed = read_json(folder / "data/seed/expected-seed-results.json")
        for period in seed["periods"]:
            total = key["seed"][period["start"][:7]]["total"]["all"]
            if (total["gross"], total["refunds"], total["net"]) != (period["gross_cents"], period["refunds_cents"], period["net_cents"]):
                problems.append(Problem(f"The key's seed total for {period['start'][:7]} doesn't match expected-seed-results.json."))
        for month, segments in (owner["totals"] or {}).items():
            for segment, sums in segments.items():
                found = key["extended"][month]["segment"][segment]
                if any(found[m] != sums[m] for m in ("gross", "refunds")):
                    problems.append(Problem(f"The key says {found} for {segment} in {month}; the owner added up {sums}. Find out which is wrong."))
        for dataset in key.values():
            for month, levels in dataset.items():
                for measure in ("gross", "refunds", "net"):
                    if sum(g[measure] for g in levels["segment"].values()) != levels["total"]["all"][measure]:
                        problems.append(Problem(f"In {month}, the segments' {measure} doesn't add up to the total."))
        if len(read_json(folder / "expected/eval_rules.json")["questions"]) != 5:
            problems.append(Problem("`expected/eval_rules.json` needs a `questions` list with all five."))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        problems.append(Problem(f"A file under `expected/` doesn't have the layout in “Fixed interfaces”: {error!r}"))
    if not (folder / "expected/cases.md").exists():
        problems.append(Problem("`expected/cases.md` is missing."))
    with scratch_copy(folder) as copy:
        before = database_rows(copy / "data/extended.sqlite")
        code, output = run_app(["data/build_extended.py"], copy)
        if code or database_rows(copy / "data/extended.sqlite") != before:
            problems.append(Problem(f"Rerunning `data/build_extended.py` didn't give the same rows.\n{tail(output, 20)}"))
        if [len(rows) for rows in before] != [5, 13, 8]:
            problems.append(Problem("`data/extended.sqlite` should have 5 customers, 13 orders and 8 refunds."))
    return problems


def database_rows(path):
    if not Path(path).exists():
        return [[], [], []]
    with contextlib.closing(sqlite3.connect(path)) as connection:
        return [sorted(connection.execute(f"SELECT * FROM {table}")) for table in ("customers", "orders", "refunds")]


def check_engine(entry, folder):
    problems = check_size(entry, folder) + expect(folder, ["ask", "What were sales in September 2026?", "--out", "runs/no-key"], 3, "With no key, a live question must end as Model unavailable.")
    shutil.rmtree(folder / "runs/no-key", ignore_errors=True)
    if problems:
        return problems
    return live(entry, folder, ["demo"], tries=2) or save_live(folder, "Save the live demo runs") or check_replay(folder)


def check_replay(folder):
    problems = expect(folder, ["replay", "--all"], 0, "Every saved run must replay without a key.")
    if problems:
        return problems
    with scratch_copy(folder) as copy:
        with contextlib.closing(sqlite3.connect(copy / "data/seed/seed.sqlite")) as connection, connection:
            connection.execute("UPDATE refunds SET amount_cents = amount_cents - 1 WHERE refund_id = 'RF3'")
        return expect(copy, ["replay", "--all"], 1, "One refund amount was changed in a copy of the seed, so replay must report a difference.")


def save_live(folder, message):
    commit(message, "runs", "docs", cwd=folder)
    return []


def check_page(entry, folder):
    problems = check_size(entry, folder)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    serve_log = tempfile.TemporaryFile()
    server = subprocess.Popen([str(PYTHON), "-m", "investigator", "serve", "--port", str(port)], cwd=folder, env=app_env(),
                              stdout=serve_log, stderr=subprocess.STDOUT, **({} if WINDOWS else {"start_new_session": True}))
    try:
        page = ""
        for _ in range(40):
            time.sleep(0.5)
            with contextlib.suppress(OSError):
                page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode("utf-8", "replace")
                break
    finally:
        kill_tree(server)
        serve_log.seek(0)
        printed = serve_log.read().decode("utf-8", "replace")
        serve_log.close()
    if "<form" not in page:
        problems.append(Problem(f"`python -m investigator serve` didn't show a page with a question form within 20 seconds. It printed:\n{tail(printed, 30) or '(nothing)'}"))
    problems += check_export(folder)
    problems += expect(folder, ["simulate"], 0, "It writes the simulated runs without a key.")
    if problems:
        return problems
    save_live(folder, "Save the simulated runs")
    return check_replay(folder) or evaluate(entry, folder, "before") or check_eval(folder, "before", 15) or save_live(folder, "Save the first 15 live answers") or check_replay(folder)


def check_export(folder):
    """Export the demo answers, and look for the supplied seed result in one of them. The build didn't write this check."""
    demo, problems, pages = sorted((folder / "runs/demo").glob("*.json")), [], []
    if not demo:
        return [Problem("`runs/demo/` is empty.")]
    for run in demo:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as out:
            problems += expect(folder, ["export", run.relative_to(folder).as_posix(), "--out", out], 0, "Exporting a saved run must work without a key.")
            files = [p for p in Path(out).rglob("*") if p.is_file()]
            if not {".json", ".html"} <= {p.suffix for p in files}:
                problems.append(Problem(f"The export of {run.name} needs both a JSON and an HTML file."))
            pages += [html.unescape(p.read_text(encoding="utf-8", errors="replace")) for p in files if p.suffix == ".html"]
    if not problems and not any(all(re.search(rf"(?<![\d,.]){re.escape(amount)}(?!\d)", page) for amount in SEED_ANSWER) for page in pages):
        problems.append(Problem(f"No exported demo answer shows all of {', '.join(SEED_ANSWER)}. P2's opening on the seed names each of them: net fell $20.00 to $70.00, "
                                "gross stayed at $100.00, and refunds rose from $10.00 to $30.00. Find out whether the figures or the page is wrong."))
    return problems


def check_eval(folder, tag, wanted):
    summary = read_json(folder / f"runs/eval-{tag}/summary.json", {"questions": []})
    saved = sum(q.get("saved", 0) for q in summary["questions"])
    if saved < wanted or not (folder / f"docs/eval-{tag}.md").exists():
        return [Problem(f"`eval --tag {tag}` saved {saved} of {wanted} answers in summary.json, or didn't write docs/eval-{tag}.md.")]
    return []


def check_one_change(entry, folder):
    decision = read_json(folder / "runs/eval-before/decision.json")
    if not decision or "change" not in decision or not isinstance(decision.get("rerun"), list):
        return [Problem("`runs/eval-before/decision.json` is missing or doesn't have the layout in “Fixed interfaces”.")]
    verdicts = read_json(folder / "runs/eval-before/verdicts.json")
    if not verdicts:
        return [Problem("`runs/eval-before/verdicts.json` needs your provisional verdicts for questions 3 and 4 (E7).")]
    rerun = sorted({str(q) for q in decision["rerun"]})
    if decision["change"] and not (rerun and set(rerun) <= set("12345")):
        return [Problem("`rerun` in decision.json has to name at least one of questions 1 to 5, or the change can't be measured.")]
    if decision["change"]:  # the three demo answers first, so a problem shows before the longer set
        problems = live(entry, folder, ["demo"], tries=2) or save_live(folder, "Record the demo again after the change") or check_replay(folder)
        if problems:
            return problems
        tag, options, wanted = "after", [] if len(rerun) == 5 else ["--questions", ",".join(rerun)], 3 * len(rerun)
    else:
        tag, options, wanted = "experiment", ["--without-metric-rules"], 15
    return (evaluate(entry, folder, tag, *options) or check_eval(folder, tag, wanted)
            or save_live(folder, f"Save the live answers for `{tag}`") or check_replay(folder))


def check_documents(entry, folder):
    problems = []
    wanted = ["README.md", "docs/results.md", "docs/usage-note.md", "docs/walkthrough.md", "docs/decisions.md", "ai-workflow/README.md",
              "ai-workflow/manifest.json", ".env.example", "requirements.txt", "CLAUDE.md"]
    missing = [name for name in wanted if not (folder / name).exists()]
    if missing:
        return [Problem("Missing documents: " + ", ".join(missing))]
    for name in wanted:
        text = (folder / name).read_text(encoding="utf-8")
        found = re.search(r"\bTODO\b|\bTBD\b|complete-before-submission|Replace template values|Complete this file and rename", text)
        if found:
            problems.append(Problem(f"{name} still holds placeholder text: “{found.group()}”."))
        if name.endswith(".md"):
            for link in re.findall(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", text):
                if not ((folder / name).parent / link).exists():
                    problems.append(Problem(f"{name} links to {link}, which doesn't exist."))
    if not re.search(TIME_BLOCK, (folder / "README.md").read_text(encoding="utf-8"), re.S):
        problems.append(Problem("README.md needs the `<!-- time -->` and `<!-- /time -->` markers from R1, in that order."))
    try:
        manifest = read_json(folder / "ai-workflow/manifest.json")
        template = read_json(KIT / "starter/ai-workflow/manifest.template.json")
        if set(manifest["categories"]) != set(template["categories"]) or manifest.get("template"):
            problems.append(Problem("The manifest needs the template's nine categories and no `template` flag."))
        for record in manifest["configuration_records"]:
            path = record.get("saved_path")
            if path and not (folder / path).exists():
                problems.append(Problem(f"The manifest names {path}, which doesn't exist."))
        if not manifest.get("replay_command"):
            problems.append(Problem("The manifest has no replay command."))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        problems.append(Problem(f"ai-workflow/manifest.json can't be read as the template lays it out: {error!r}"))
    return problems + check_replay(folder)


def check_audit(entry, folder):
    problems = check_size(entry, folder) + check_documents(entry, folder) + check_export(folder)
    if problems:
        return problems
    with tempfile.TemporaryDirectory(prefix="bdi-", ignore_cleanup_errors=True) as temporary:
        clone, venv = Path(temporary) / "clone", Path(temporary) / "venv"
        git("clone", "-q", "--branch", git("branch", "--show-current", cwd=folder), str(REPO), str(clone), cwd=temporary)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        python = venv / PYTHON.relative_to(VENV)
        for arguments in (["-m", "pip", "install", "-q", "-r", "requirements.txt"], ["-m", "pytest", "-q"], ["-m", "investigator", "replay", "--all"]):
            output = []
            code = stream([str(python), *arguments], clone, stranger_env(venv), output.append)
            if code:
                problems.append(Problem(f"In a clean clone, `python {' '.join(arguments)}` exited with {code}:\n{tail(''.join(output))}"))
                break
        leaks = git("log", "--all", "--oneline", "-G", SECRET, cwd=clone)
        if leaks:
            problems.append(Problem(f"These commits hold text that looks like a key or token:\n{leaks}"))
    entry["live"].append({"command": "clean clone: install, pytest, replay --all, secret scan", "exit": 1 if problems else 0,
                          "last_line": problems[0].text.splitlines()[0][:300] if problems else "passed", "at": now().isoformat(timespec="seconds")})
    return problems


CHECKS = {
    "answer-key": check_answer_key,
    "data-core": lambda entry, folder: live(entry, folder, [], module="investigator.live_check") or save_live(folder, "Save the live check"),
    "query-tool": lambda entry, folder: [],  # the frozen acceptance tests run with pytest
    "engine": check_engine,
    "page": check_page,
    "one-change": check_one_change,
    "extras": lambda entry, folder: check_size(entry, folder) + check_replay(folder),
    "documents": check_documents,
    "audit": check_audit,
}


def check(stage, entry):
    folder = worktree_path(stage)
    if not folder.exists():
        return [Problem("The worktree is missing.")]
    progress.activity = "checking the result"
    print(f"[{now():%H:%M}] checking {stage.name}", flush=True)
    try:
        return check_common(stage, entry, folder) or CHECKS[stage.name](entry, folder)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:  # a file the session wrote isn't laid out as agreed
        return [Problem(f"The runner couldn't read something this stage wrote. {type(error).__name__}: {error}\n"
                        f"Compare it with “Fixed interfaces” in the spec. The runner was here:\n{tail(traceback.format_exc(), 8)}")]


# ---------------------------------------------------------------- one stage from start to merge

def stage_prompt(stage):
    text = (KIT / "prompts" / "_every-stage.md").read_text(encoding="utf-8").strip()
    text += "\n\n" + (KIT / "prompts" / f"{STAGES.index(stage) + 1:02}-{stage.name}.md").read_text(encoding="utf-8").strip()
    if progress.stage(stage.name).get("owner_note"):
        text += "\n\n" + progress.stage(stage.name)["owner_note"]
    minutes = progress.minutes()
    if stage.name in ("page", "one-change", "documents") and minutes > {"page": 285, "one-change": 330, "documents": 400}[stage.name]:
        text += "\n\n" + {
            "page": "The clock is behind. Build the breakdown table before the step chart, and keep styling plain. Leave out nothing marked Must.",
            "one-change": "The clock is behind. In `rerun`, name only the affected questions and one that already passed, and say in the reason that time was short.",
            "documents": "The clock is behind. Write each document at the shortest length that meets its requirement.",
        }[stage.name]
    return text


def owners_change():
    """With --my-change, the owner reads the first answers and picks the change. Returns the text for the prompt."""
    note = STATE / "my-change.md"
    raw = note.read_bytes() if note.exists() else b""
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace").strip()  # Windows PowerShell saves UTF-16
    if not text:
        raise Halt("Your turn: the first 15 live answers are ready.\n"
                   f"Read docs/eval-before.md and runs/eval-before/ in {REPO.name}. Write what you saw and the one change you want in {note}, then run the same command again.")
    write_text(REPO / "runs/eval-before/owner-change.md", text + "\n")
    commit("Record the owner's reading of the first answers and the change they chose", "runs/eval-before/owner-change.md")
    return ("The owner has read the first answers and chosen the change. It's in `runs/eval-before/owner-change.md`. Make that change and no other. "
            "You still read the runs and write the verdicts and decision.json. If your reading differs from the owner's, say so in `docs/decisions.md`.")


def run_stage(stage):
    entry = progress.stage(stage.name)
    if entry["status"] in ("done", "skipped", "dropped"):
        return
    progress.current = stage
    if entry["status"] == "waiting":
        if stage.latest_start and progress.minutes() > stage.latest_start:
            entry.update(status="skipped", reason=f"the clock was past {stage.latest_start} minutes")
            progress.notify(f"Skipped {stage.name}: {entry['reason']}.")
            log_stage(stage, entry)
            return
        if stage.name == "one-change":
            mine = progress.options.my_change or (STATE / "my-change.md").exists()  # a note counts even if the flag was left off
            entry["change_chosen_by"] = "owner" if mine else "build model"
            entry["owner_note"] = owners_change() if mine else ""
        entry.update(status="running", base=git("rev-parse", "HEAD"), effort=stage.effort)
        request(entry, stage_prompt(stage))
        progress.notify(f"Stage {STAGES.index(stage) + 1}/{len(STAGES)} started: {stage.title} ({MODEL}, {stage.effort}). Done about {progress.eta()}.")
    if entry["phase"] == "session":
        work(stage, entry)

    while problems := check(stage, entry):
        if all(p.soft for p in problems):  # it works but it's too long, which has its own tries and can't stop or drop a stage
            entry["size_repairs"] = entry.get("size_repairs", 0) + 1
            label = f"shortening {entry['size_repairs']} of {SIZE_REPAIRS}"
        else:
            entry["repairs"] += 1
            label = f"repair {entry['repairs']} of {stage.drop_after or REPAIRS}"
            if stage.drop_after and entry["repairs"] > stage.drop_after:
                drop(stage, entry, problems)
                return
            if entry["repairs"] > REPAIRS:
                entry["repairs"] = 0  # a rerun gets a fresh set
                raise Halt(f"Stage {stage.name} still fails after {REPAIRS} repairs.\n" + "\n\n".join(p.text for p in problems))
            if entry["repairs"] == 4:  # a new pair of eyes, at the higher effort
                entry.update(session=None, effort="xhigh")
        report = "\n\n".join(f"{i}. {p.text}" for i, p in enumerate(problems, 1))
        request(entry, f"The runner checked this stage and found problems. Fix the causes, commit, and finish with a clean tree.\n\n{report}")
        progress.notify(f"{stage.name}: {label}. {problems[0].text.splitlines()[0][:140]}")
        work(stage, entry)
    merge(stage, entry)


def drop(stage, entry, problems):
    """A stage the project can do without must not hold up the documents. Its work stays on its branch."""
    folder = worktree_path(stage)
    git("add", "-A", cwd=folder, check=False)
    git("commit", "-q", "--allow-empty", "-m", f"Unfinished: {stage.name}", cwd=folder, check=False)
    entry.update(status="dropped", reason=f"still failing after {stage.drop_after} repairs", unmet=[p.text for p in problems])
    progress.save()
    log_stage(stage, entry)
    remove_worktree(folder, keep_branch=True)
    progress.notify(f"Dropped {stage.name}: {entry['reason']}. Its work is on branch worktree-{worktree_name(stage)}, unmerged.")


def merge(stage, entry):
    step = MUST_RUN.get(stage.name)
    if step and not any(step in done["command"] and done["exit"] == 0 for done in entry["live"]):
        raise Halt(f"Stage {stage.name} can't merge, because `{step}` never ran and worked. That's a fault in this runner, not in the project.")
    branch = f"worktree-{worktree_name(stage)}"
    folder = worktree_path(stage)
    commit(f"Save results from {stage.name}", "runs", "docs", cwd=folder)
    if git("merge", "--ff-only", "-q", branch, check=False).returncode:
        raise Halt(f"`main` changed while {stage.name} was building, so its branch can't be merged as it is.\nRebase {branch} onto main, then run this again.")
    entry.update(status="done", commits=int(git("rev-list", "--count", f"{entry['base']}..HEAD")), finished=now().isoformat(timespec="seconds"))
    entry.pop("task", None)
    progress.save()
    log_stage(stage, entry)
    remove_merged_worktrees()
    if progress.options.push and git("remote"):
        pushed = git("push", "-q", "origin", "HEAD", check=False)
        if pushed.returncode:
            progress.notify(f"Push failed: {pushed.stderr.strip()[:200]}")
    left = [s for s in STAGES if progress.stage(s.name)["status"] == "waiting"]
    progress.notify(f"Stage {stage.name} done in {entry['clock'] / 60:.0f} min. " + (f"{len(left)} left, done about {progress.eta()}." if left else "That was the last one."))


def log_stage(stage, entry):
    """Update the committed build log after every stage, along with the copy of this runner."""
    stages = []
    for item in STAGES:
        data = progress.stage(item.name)
        if data["status"] in ("done", "skipped", "dropped"):
            stages.append({
                "stage": item.name, "status": data["status"], "model": MODEL, "effort": data.get("effort", item.effort),
                "claude_code": data.get("claude_code"), "command": data.get("command"),
                "clock_minutes": round(data["clock"] / 60, 1), "usage_limit_wait_minutes": round(data["waited"] / 60, 1),
                "sessions": data["sessions"], "repairs": repairs_so_far(data), "commits": data.get("commits", 0),
                "live_steps": data["live"], "answers_set_aside": data.get("set_aside", []), "unmet": data.get("unmet", []), "reason": data.get("reason"),
                **({"change_chosen_by": data["change_chosen_by"]} if "change_chosen_by" in data else {}),
            })
    write_json(REPO / "ai-workflow/build-log.json", {
        "clock_minutes": round(progress.data["clock"] / 60, 1),
        "usage_limit_wait_minutes": round(progress.data["waited"] / 60, 1),
        "stages": stages,
    })
    copy_runner()
    commit(f"Log build stage: {stage.name}", "ai-workflow")


def copy_runner():
    target = REPO / "ai-workflow/autobuild"
    (target / "prompts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(KIT / "autobuild.py", target / "autobuild.py")
    for prompt in (KIT / "prompts").glob("*.md"):
        shutil.copy2(prompt, target / "prompts" / prompt.name)


def remove_worktree(path, keep_branch=False):
    """Remove one worktree, and its branch unless told otherwise. The caller has checked that no work is lost."""
    git("worktree", "unlock", str(path), check=False)
    git("worktree", "remove", "--force", str(path), check=False)
    for attempt in range(5):  # Windows can hold a file open for a moment, and git then leaves the folder behind
        if not path.exists():
            break
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            time.sleep(2 * attempt + 1)
    git("worktree", "prune", check=False)
    if path.exists():
        print(f"         couldn't remove worktree {path.name} yet; the next stage tries again", flush=True)
    elif not keep_branch:
        git("branch", "-D", f"worktree-{path.name}", check=False)


def remove_merged_worktrees():
    """Headless runs leave their worktrees behind and locked. Remove the merged ones; never unmerged work."""
    folder = REPO / ".claude" / "worktrees"
    for path in sorted(folder.glob("*")) if folder.exists() else []:
        status = next((progress.stage(s.name)["status"] for s in STAGES if worktree_name(s) == path.name), None)
        if status == "running":
            continue
        if path.name == "bdi-00-check":  # setup's rehearsal, if Windows wouldn't delete it then
            remove_worktree(path)
            continue
        if status == "dropped":  # its work is committed on its branch, so only the folder goes
            remove_worktree(path, keep_branch=True)
            continue
        merged = git("merge-base", "--is-ancestor", f"worktree-{path.name}", "HEAD", check=False).returncode == 0
        changes = git("status", "--porcelain", cwd=path, check=False)
        broken = changes.returncode != 0 or not (path / ".git").exists()  # git's own record of it is already gone
        if merged and (broken or not changes.stdout.strip()):
            remove_worktree(path)
        else:
            print(f"         kept worktree {path.name}: it holds work that isn't merged", flush=True)
    git("worktree", "prune", check=False)


def time_spent():
    """Every part of the eight hours, in whole minutes. Planning counts too."""
    facts = read_json(STATE / "owner-facts.json", {})
    return {
        "Planning with AI help: the build spec, the frozen tests, the stage prompts and the build runner": round((facts.get("planning_hours") or 0) * 60),
        "Owner’s own work on the data": round(facts.get("data_prep_minutes") or 0),
        "The build: Claude Code sessions, checks and live runs": round(progress.data["clock"] / 60),
        "Owner’s review: choosing the change, judging answers and checking the documents": facts.get("review_minutes"),
    }


def spell(minutes):
    return f"{minutes // 60} h {minutes % 60:02} min" if minutes >= 60 else f"{minutes} min"


def write_time_block():
    """Put the final times into the README, between its markers. Running this again picks up review time added later."""
    spent = time_spent()
    block = "\n".join([
        "<!-- time -->",
        "| Time | Spent |",
        "| --- | --- |",
        *(f"| {what} | {'not recorded' if minutes is None else spell(round(minutes))} |" for what, minutes in spent.items()),
        f"| **Total, of the {CLOCK_HOURS} hours allowed** | **{spell(sum(round(m) for m in spent.values() if m))}** |",
        f"| Not counted: waiting for usage limits and outages | {spell(round(progress.data['waited'] / 60))} |",
        "<!-- /time -->",
    ])
    readme = REPO / "README.md"
    text = readme.read_text(encoding="utf-8")
    write_text(readme, re.sub(TIME_BLOCK, lambda _: block, text, count=1, flags=re.S))
    commit("Record the time spent", "README.md")


# ---------------------------------------------------------------- setup

def spec_rows():
    """Every order and refund: the seed's, then the ones the spec adds."""
    customers, orders, refunds = database_rows(KIT / "starter/data/seed.sqlite")
    owners = dict(customers) | {"C3": "small", "C4": "small", "C5": "mid"}
    for name, target, date, cents in re.findall(r"^\| (O\d+|RF\d+)\s*\| (\w+)\s*\| (\d{4}-\d\d-\d\d)\s*\| (\d+)", (KIT / "build-spec.md").read_text(encoding="utf-8"), re.M):
        (orders if name.startswith("O") else refunds).append((name, target, date, int(cents)))
    customer_of = {order[0]: order[1] for order in orders}
    return ([("gross", o[0], owners[o[1]], o[2], o[3]) for o in orders]
            + [("refunds", r[0], owners[customer_of[r[1]]], r[2], r[3]) for r in refunds])


def ask_number(prompt, default=None):
    while True:
        text = input(prompt).strip()
        if not text and default is not None:
            return default
        try:
            return float(text) if "." in text else int(text)
        except ValueError:
            print("  Please type a number.")


def hand_totals():
    """The owner adds up the rows. Nothing shows the right answer first."""
    rows = spec_rows()
    print("\nAdd up the test data by hand. This is the independent check on the answer key, and it takes about ten minutes.\n")
    for measure, title in (("gross", "Orders"), ("refunds", "Refunds")):
        print(f"{title} (cents)")
        for _, name, segment, date, cents in sorted((r for r in rows if r[0] == measure), key=lambda r: r[3]):
            print(f"  {date}  {name:<4} {segment:<6} {cents:>6}")
        print()
    if input("Press Enter to start, or type skip: ").strip().lower() == "skip":
        return {"checked_by_hand": False, "date": None, "totals": None}
    totals = {}
    for month in ("2026-07", "2026-08", "2026-09", "2026-10"):
        for segment in ("small", "large", "mid"):
            for measure in ("gross", "refunds"):
                right = sum(r[4] for r in rows if r[0] == measure and r[2] == segment and r[3].startswith(month))
                while (value := ask_number(f"  {month} {segment} {measure}: ")) != right:
                    print("  That isn't what the rows add up to here. Check your sum. If you're sure, stop with Ctrl+C: the spec is wrong.")
                totals.setdefault(month, {}).setdefault(segment, {})[measure] = value
    return {"checked_by_hand": True, "date": now().date().isoformat(), "totals": totals}


def owner_facts():
    print("\nFour facts only you know. They go into the usage note and the README, in your words.\n")
    planning = ask_number("Hours spent before the build on planning, the spec, the frozen tests and this runner, today included: ")
    data = ask_number("Minutes you've spent on the added rows, including the sums you just did: ")
    tools = input("AI assistants you used for planning or review, and what for: ").strip()
    prototype = input("Anything built before the clock, what it tested, and whether code was reused (Enter for the default): ").strip()
    return {
        "planning_hours": planning,
        "data_prep_minutes": data,
        "assistants_before_the_build": tools or None,
        "prototypes": prototype or "AI assistants tested the spec's rules on throwaway prototypes before the build. No prototype code was reused.",
        "written_before_the_build": "Claude (Opus 5.6) finalised ai-workflow/build-spec.md and wrote the runner, its stage prompts, CLAUDE.md, .claude/settings.json and tests/test_acceptance.py. "
                                    "It checked the frozen tests against a throwaway query tool and recalculation, which weren't reused.",
        "build": "Claude Code built the project unattended. The runner made every live call, checked each stage and merged it.",
    }


def make_repo(facts, totals):
    exists = (REPO / ".git").exists()
    if exists and any(s["status"] != "waiting" for s in progress.data["stages"].values()):
        print("The build has already started, so setup leaves the repository alone.")
        return
    starter = KIT / "starter"
    (REPO / "expected").mkdir(parents=True, exist_ok=True)
    shutil.copytree(starter / "data", REPO / "data/seed", dirs_exist_ok=True)
    shutil.copytree(KIT / "project", REPO, dirs_exist_ok=True)
    shutil.copytree(starter / "ai-workflow", REPO / "ai-workflow", dirs_exist_ok=True)
    (REPO / "ai-workflow/.env.example").unlink(missing_ok=True)
    shutil.copy2(KIT / "build-spec.md", REPO / "ai-workflow/build-spec.md")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((starter / "data").iterdir())}
    write_json(REPO / "expected/seed_hashes.json", hashes)
    write_json(REPO / "expected/owner_totals.json", totals)
    write_json(REPO / "ai-workflow/owner-facts.json", facts)
    write_json(REPO / "ai-workflow/build-log.json", {"clock_minutes": 0, "usage_limit_wait_minutes": 0, "stages": []})
    copy_runner()
    if not exists:
        git("init", "-q", "-b", "main")
    git("add", "-A")
    if git("diff", "--cached", "--quiet", check=False).returncode:
        git("commit", "-q", "-m", "Update the build spec, settings and build runner" if exists else "Add starter files, build spec, frozen tests and build runner")


def setup(_):
    (STATE / "ready").unlink(missing_ok=True)
    print("Checking this computer")
    if sys.version_info < (3, 11):
        raise Halt("Python 3.11 or later is needed. On Windows, start this with `py -3.13`.")
    for tool in ("git", "claude"):
        if not shutil.which(tool):
            raise Halt(f"`{tool}` isn't on your PATH.")
    for name in ("user.name", "user.email"):
        if git("config", name, cwd=KIT, check=False).returncode:
            raise Halt(f"Git has no {name}. Set it with `git config --global {name} \"…\"`.")
    version = subprocess.run([shutil.which("claude"), "--version"], capture_output=True, text=True).stdout
    if tuple(map(int, re.search(r"(\d+)\.(\d+)\.(\d+)", version).groups())) < MINIMUM_CLAUDE:
        raise Halt(f"Claude Code is {version.strip()}. Run `claude update` to get {'.'.join(map(str, MINIMUM_CLAUDE))} or later.")
    if os.environ.get("ANTHROPIC_API_KEY"):
        print("  ANTHROPIC_API_KEY is set in this window. The build hides it from Claude Code, but it's safer to remove it.")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(KIT / "project/requirements.txt")], check=True)

    if not (STATE / "owner-facts.json").exists():
        totals = hand_totals()
        facts = owner_facts()
        write_json(STATE / "owner-totals.json", totals)
        write_json(STATE / "owner-facts.json", facts)
    make_repo(read_json(STATE / "owner-facts.json"), read_json(STATE / "owner-totals.json"))

    if not (STATE / "api-key.bin").exists() or input("\nAn API key is saved. Press Enter to keep it, or type new: ").strip():
        save_key(getpass.getpass("\nAnthropic API key for the app's live runs (typing stays hidden): ").strip())
    print("\nChecking the API key with one small Sonnet 5.6 call")
    probe = ("import anthropic; r = anthropic.Anthropic().messages.create(model='claude-sonnet-5-6', max_tokens=1000, "
             "messages=[{'role': 'user', 'content': 'Reply with OK.'}]); print(r.stop_reason)")
    code, output = run_app(["-c", probe], KIT, load_key())
    if code:
        (STATE / "api-key.bin").unlink()
        raise Halt(f"The API key didn't work: {tail(output, 2)}")
    print("Checking Claude Code with the flags the build uses")
    check_claude()
    if not (STATE / "ntfy-topic.txt").exists():
        write_text(STATE / "ntfy-topic.txt", f"bdi-{secrets.token_hex(6)}\n")
    write_text(STATE / "ready", f"{now():%Y-%m-%d %H:%M}\n")
    print(f"\nReady. Start the build with:  {'py -3.13' if WINDOWS else 'python3'} autobuild.py run")
    print(f"For phone updates, subscribe to {(STATE / 'ntfy-topic.txt').read_text().strip()} in the ntfy app and add --ntfy")


def ask_claude(prompt, *target):
    """One short call with the build's own flags. Returns its first and last events."""
    events, errors = [], STATE / "check.stderr.txt"
    errors.unlink(missing_ok=True)
    code = stream([shutil.which("claude"), *claude_flags("low"), *target], REPO, claude_env(), events.append, stdin=prompt, error_log=errors)
    parsed = [json.loads(line) for line in events if line.startswith("{")]
    result = next((e for e in reversed(parsed) if e.get("type") == "result"), None)
    outcome, detail = classify(code, result, errors.read_text(encoding="utf-8", errors="replace"))
    if outcome != "done":
        raise Halt(f"Claude Code didn't answer ({outcome}): {detail}\nFix that, then run setup again.")
    return next((e for e in parsed if e.get("subtype") == "init"), {}), result


def check_claude():
    """A rehearsal of one tiny stage, so a problem on this computer shows now and not unattended."""
    folder, session, base = REPO / ".claude/worktrees/bdi-00-check", str(uuid.uuid4()), git("rev-parse", "HEAD")
    if folder.exists():
        remove_worktree(folder)
    start, result = ask_claude("Create a file named check.txt that contains OK, and commit it with the message Check. Use git from the shell. Do nothing else.",
                               "--worktree", folder.name, "--session-id", session)
    tools = set(start.get("tools", []))
    if start.get("permissionMode") != "auto":
        raise Halt(f"Claude Code started in {start.get('permissionMode')} mode, not auto mode. Check that your plan and settings allow it.")
    if not {"Read", "Edit", "Write", "Grep", "Glob"} <= tools or not tools & {"Bash", "PowerShell"}:
        raise Halt(f"Claude Code didn't get the tools it was given. It has: {', '.join(sorted(tools)) or 'none'}.")
    if Path(start.get("cwd", "")).resolve() != folder.resolve():
        raise Halt(f"Claude Code ran in {start.get('cwd')}, not in its worktree.")
    if git("rev-list", "--count", f"{base}..HEAD", cwd=folder) != "1":
        denied = ", ".join(d.get("tool_name", "") for d in result.get("permission_denials") or []) or "none"
        raise Halt(f"Claude Code couldn't make a commit in its worktree. Denied tools: {denied}. It said: {str(result.get('result'))[:300]}")
    again, _ = ask_claude("Reply with OK and nothing else.", "--resume", session)
    if Path(again.get("cwd", "")).resolve() != folder.resolve():
        raise Halt("A resumed session didn't go back to its worktree.")
    remove_worktree(folder)
    print(f"  Claude Code {start.get('claude_code_version')}, {start.get('model')}, auto mode, tools: {', '.join(sorted(tools))}")
    print("  It made a worktree, committed in it, resumed there and cleaned up." if not folder.exists()
          else "  It works, but Windows wouldn't delete the test worktree yet. The build will try again.")


# ---------------------------------------------------------------- run

@contextlib.contextmanager
def only_one():
    with open(STATE / "lock", "a+") as file:
        try:
            if WINDOWS:
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Halt("The build is already running in another window.") from None
        yield


def keep_awake(on):
    if WINDOWS:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def autostart(on, arguments=""):
    """On Windows, start again after a restart and sign-in. The file goes when the build ends or you stop it."""
    if not WINDOWS:
        return
    path = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/bdi-autobuild.cmd"
    if on:
        write_text(path, f'@echo off\r\ncd /d "{KIT}"\r\nstart "BDI build" "{sys.executable}" autobuild.py run {arguments}\r\n')
    else:
        path.unlink(missing_ok=True)


def run_steadily(stage):
    """Every step can be repeated, so a full disk, a locked file or a failed git command gets a few tries before the build stops."""
    for attempt in range(1, RESTARTS + 1):
        try:
            return run_stage(stage)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            with open(STATE / "errors.txt", "a", encoding="utf-8") as file:
                file.write(f"{now():%Y-%m-%d %H:%M} {stage.name}, try {attempt}\n{traceback.format_exc()}\n")
            if attempt == RESTARTS:
                raise
            progress.notify(f"{stage.name}: {type(error).__name__}, so the step starts again (try {attempt + 1} of {RESTARTS}). {str(error).splitlines()[0][:140] if str(error) else ''}")
            pause(BACKOFF[attempt - 1], "details are in state/errors.txt")


def run(options):
    if not (STATE / "ready").exists():
        raise Halt("Setup hasn't finished. Run it first, or again; it keeps the answers you've already given.")
    progress.options.every, progress.options.push, progress.options.my_change = options.every, options.push, options.my_change
    progress.options.ntfy = (STATE / "ntfy-topic.txt").read_text().strip() if options.ntfy else None
    with only_one():
        keep_awake(True)
        if not options.no_autostart:
            autostart(True, " ".join(f for f, used in (("--ntfy", options.ntfy), ("--push", options.push), ("--my-change", options.my_change)) if used))
        try:
            remove_merged_worktrees()
            for stage in STAGES:
                run_steadily(stage)
            write_time_block()
            if progress.options.push and git("remote"):
                git("push", "-q", "origin", "HEAD", check=False)
            progress.current = None
            progress.report(force=True)
            progress.notify(f"The build is finished. Time so far, planning included: {spell(sum(round(m) for m in time_spent().values() if m))} of {CLOCK_HOURS} hours.")
        except KeyboardInterrupt:
            print("\nPaused. Run the same command to carry on from here.")
        finally:
            progress.save()
            keep_awake(False)
            autostart(False)
        remove_merged_worktrees()


def status(_):
    text = STATE / "STATUS.md"
    print(text.read_text(encoding="utf-8") if text.exists() else "The build hasn't started.")


def main():
    global progress
    for output in (sys.stdout, sys.stderr):
        output.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup").set_defaults(action=setup)
    commands.add_parser("status").set_defaults(action=status)
    runner = commands.add_parser("run")
    runner.add_argument("--every", type=float, default=5, help="minutes between status lines")
    runner.add_argument("--ntfy", action="store_true", help="send stage updates to your phone through ntfy.sh")
    runner.add_argument("--push", action="store_true", help="push to the `origin` remote after each stage")
    runner.add_argument("--my-change", action="store_true", help="stop once after the first 15 answers so you can choose the change")
    runner.add_argument("--no-autostart", action="store_true", help="don't start again after a Windows restart")
    runner.set_defaults(action=run)
    options = parser.parse_args()
    STATE.mkdir(exist_ok=True)
    progress = Progress()
    try:
        options.action(options)
    except (Halt, RuntimeError) as stop:
        progress.save()
        progress.notify(f"Stopped. {str(stop).splitlines()[0]}")
        for line in str(stop).splitlines()[1:]:
            print(line)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
    except Exception as error:  # nobody is watching, so even a bug has to reach the phone
        with contextlib.suppress(OSError):
            progress.save()
        progress.notify(f"Stopped by an unexpected {type(error).__name__}. Run the same command again; it carries on from here.")
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
