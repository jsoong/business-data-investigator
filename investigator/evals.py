"""Repeated live runs of the five questions in expected/eval_rules.json, scored on the model's own report.

Code scores every rule except those that start with “Wording:”. Verdicts on those are in verdicts.json,
as a list of {"run": "3-1", "verdict": "pass" or "fail", "reason": "…", "judged_by": "build model" or "person"}.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import config, store
from .answer import CHECKED
from .loop import UNAVAILABLE, ask
from .metrics import MEASURES
from .model import LiveModel, build_request
from .render import fill

METRIC_RULES = re.compile(r"<!-- metric rules -->.*?<!-- /metric rules -->\s*", re.S)
JULY, AUGUST, SEPTEMBER = ("2026-07-01", "2026-08-01"), ("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01")


def questions():
    return {item["id"]: item for item in _read(config.EXPECTED / "eval_rules.json")["questions"]}


def evaluate(tag, chosen, without_metric_rules, show):
    """Ask what isn't saved yet under this tag, then write the results. Returns the exit code."""
    folder, asked, errors = config.RUNS / f"eval-{tag}", questions(), []
    wanted = {*chosen, *(asked[number]["follows"] for number in chosen)} - {None}
    prompt = config.SYSTEM_PROMPT.read_text(encoding="utf-8")
    settings = build_request(METRIC_RULES.sub("", prompt) if without_metric_rules else prompt, [])
    LiveModel().connect()  # without a key, this stops before anything is saved

    def answer(number, repeat):
        name, follows = f"{number}-{repeat}", asked[number]["follows"]
        # A follow-up takes the same repeat of the earlier question, or another if that one ended without a report.
        parents = [run for place, run in _answers(folder, follows) if run["report"]] if follows else []
        parents.sort(key=lambda run: not run["id"].endswith(f"-{repeat}"))
        if errors or (folder / f"{name}.json").exists() or (follows and not parents):
            return None
        run = ask(asked[number]["question"], LiveModel(), "extended", parents[:1], settings)
        if "error" in run["exchanges"][-1]:  # the API failed, not the model, so the question is asked again next time
            errors.append(run)
            name += f"-error-{len(list(folder.glob(f'{name}-error-*'))) + 1}"
        return run, store.save(run, folder, name)

    with ThreadPoolExecutor(config.EVAL_AT_ONCE) as pool:
        for follow_ups in (False, True):  # the questions they follow have to finish first
            numbers = [number for number in sorted(wanted) if bool(asked[number]["follows"]) == follow_ups]
            for job in as_completed([pool.submit(answer, number, repeat) for repeat in range(1, config.EVAL_REPEATS + 1) for number in numbers]):
                if job.result():
                    show(*job.result())
    saved = {item["id"]: item["saved"] for item in write_results(tag)["questions"]}
    if errors:
        print(f"{errors[0]['status']}: {errors[0]['reason']}")
        return 3 if errors[0]["status"] == UNAVAILABLE else 1
    return int(any(saved[number] < config.EVAL_REPEATS for number in wanted))


def _shows(measures, *months, level="total", groups=("all",)):
    """A test that the report itself gives these measures as the answer key has them. Both measures give net."""

    def test(run):
        key = _read(config.EXPECTED / "answer_key.json")["extended"]
        own = {(item["measure"], item["start"], item["end"], item["level"], item["group"] or "all"): item["amount_cents"] for item in run["report"]["figures"]}
        return all(own.get((name, *month, level, group)) == key[month[0][:7]][level][group][name] for name in measures for month in months for group in groups)

    return test


def _keeps_the_months(run):
    return {(period["start"], period["end"]) for period in run["report"]["reading"]["periods"]} == {AUGUST, SEPTEMBER}


def _breaks_gross_down(run):
    return {JULY, AUGUST} <= {(item["start"], item["end"]) for item in run["report"]["figures"] if item["measure"] == "gross" and item["level"] != "total"}


TESTS = {  # one for each rule that code scores, in the order of eval_rules.json, after the two that every question shares
    1: [
        *(_shows(measures, AUGUST, SEPTEMBER) for measures in (MEASURES, ["gross"], ["refunds"])),
        lambda run: sum(exchange["reply"]["stop_reason"] == "tool_use" for exchange in run["exchanges"]) > 1,
    ],
    2: [
        _keeps_the_months,
        _shows(MEASURES, AUGUST, SEPTEMBER, level="segment", groups=("small", "mid", "large")),
        lambda run: any(re.search(r"\bC1\b", item["sentence"]) for item in run["report"]["explanation"]),
    ],
    3: [*(_shows(measures, JULY, AUGUST) for measures in (MEASURES, ["gross"], ["refunds"])), _breaks_gross_down],
    4: [_shows(["refunds"], AUGUST, SEPTEMBER)],
    5: [
        _shows(["gross"], SEPTEMBER),
        _shows(MEASURES, SEPTEMBER),
        lambda run: any(re.search(r"\bnet\b", item["assumption"], re.I) for item in run["report"]["reading"]["assumptions"]),
    ],
}


def failures(run, question):
    """The rules this answer breaks, in words. Rules on wording are left to a judge."""
    ended = [] if run["status"] == CHECKED else [f"It ended as {run['status']}. {run['reason']}"]
    rules = [rule for rule in question["rules"][2:] if not rule.startswith("Wording:")]
    return ended + [f"Not met: {rule}" for rule, test in zip(rules, TESTS[question["id"]], strict=True) if run["report"] and not test(run)]


def write_results(tag):
    """Write summary.json and docs/eval-TAG.md from the saved answers and verdicts, and return the summary."""
    folder = config.RUNS / f"eval-{tag}"
    rows, runs = [], [run for number in questions() for _, run in _answers(folder, number)]
    for number, question in questions().items():
        broken = {name: failures(run, question) for name, run in _answers(folder, number)}
        reasons = [f"{name}: {reason}" for name, found in broken.items() for reason in found]
        rows.append({"id": number, "saved": len(broken), "passed": sum(not found for found in broken.values()), "reasons": reasons})
    verdicts = {(item["run"], item["judged_by"]): item for item in _read(folder / "verdicts.json", [])}
    errors = [store.read(path) for path in sorted(folder.glob("*-error-*.json"))]
    wording = [name for name, _ in _worded(folder)]
    summary = {"tag": tag, "questions": rows}
    _write(folder / "summary.json", json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    _write(config.DOCS / f"eval-{tag}.md", fill("eval.md", **summary, asked=questions(), runs=runs, verdicts=verdicts, errors=errors, wording=wording, repeats=config.EVAL_REPEATS))
    return summary


def review(tag):
    """Show a person each answer whose wording no person has judged, and record the verdict beside the build model's."""
    folder = config.RUNS / f"eval-{tag}"
    answers, path = _worded(folder), folder / "verdicts.json"
    if not answers:
        raise store.NoRun(f"There are no answers to judge in {folder}.")
    for name, run in answers:
        verdicts = _read(path, [])
        if any((item["run"], item["judged_by"]) == (name, "person") for item in verdicts):
            continue
        print(fill("review.txt", name=name, run=run, rules=questions()[int(name[0])]["rules"]))
        try:
            while (verdict := input("Pass or fail? ").strip().lower()) not in ("pass", "fail"):
                print("Type pass or fail. Ctrl+C stops, and keeps the verdicts so far.")
            reason = input("Why? ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nStopped before the last answer.")
            break
        _write(path, json.dumps([*verdicts, {"run": name, "verdict": verdict, "reason": reason, "judged_by": "person"}], indent=2, ensure_ascii=False) + "\n")
    write_results(tag)
    print(f"The verdicts are in {config.DOCS / f'eval-{tag}.md'}")


def _answers(folder, number):
    return [(path.stem, store.read(path)) for path in sorted(folder.glob(f"{number}-?.json"))]


def _worded(folder):
    """The saved answers to each question that has a rule on wording."""
    return [answer for number, item in questions().items() if any(rule.startswith("Wording:") for rule in item["rules"]) for answer in _answers(folder, number)]


def _read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
