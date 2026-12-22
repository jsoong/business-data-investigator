"""Repeated live runs of the five questions in expected/eval_rules.json, scored on the model's own report.

Code scores every rule except those that start with “Wording:”. Verdicts on those are in verdicts.json,
as a list of {"run": "3-1", "verdict": "pass" or "fail", "reason": "…", "judged_by": "build model" or "person"}.
"""

import re
from concurrent.futures import ThreadPoolExecutor

from . import config, store
from .answer import CHECKED
from .files import read_json, write_json, write_text
from .loop import UNAVAILABLE, ask
from .metrics import MEASURES
from .model import LiveModel, build_request
from .render import fill

METRIC_RULES = re.compile(r"<!-- metric rules -->.*?<!-- /metric rules -->\s*", re.S)
JULY, AUGUST, SEPTEMBER = ("2026-07-01", "2026-08-01"), ("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-10-01")


def questions():
    return {item["id"]: item for item in read_json(config.EXPECTED / "eval_rules.json")["questions"]}


def evaluate(options, show):
    """Ask what isn't saved yet under this tag, then write the results. Returns the exit code."""
    folder, asked, errors = config.RUNS / f"eval-{options.tag}", questions(), []
    chosen = [int(number) for number in options.questions.split(",")]
    wanted = {*chosen, *(asked[number]["follows"] for number in chosen)} - {None}
    prompt = config.SYSTEM_PROMPT.read_text(encoding="utf-8")
    settings = build_request(METRIC_RULES.sub("", prompt) if options.without_metric_rules else prompt, [])
    LiveModel().connect()  # without a key, this stops before anything is saved

    def ask_each(repeat):
        for number in sorted(wanted, key=lambda number: (asked[number]["follows"] is not None, number)):  # follow-ups go last
            name, follows = f"{number}-{repeat}", asked[number]["follows"]
            # A follow-up takes the same repeat of the earlier question, or another if that one ended without a report.
            parents = [run for _, run in _answers(folder, follows) if run["report"]] if follows else []
            parents.sort(key=lambda run: not run["id"].endswith(f"-{repeat}"))
            if errors or (folder / f"{name}.json").exists() or (follows and not parents):
                continue
            run = ask(asked[number]["question"], LiveModel(), "extended", parents[:1], settings)
            if "error" in run["exchanges"][-1]:  # the API failed, not the model, so the question is asked again next time
                errors.append(run)
                name += f"-error-{len(list(folder.glob(f'{name}-error-*'))) + 1}"
            show(run, store.save(run, folder, name))

    with ThreadPoolExecutor(config.EVAL_AT_ONCE) as pool:
        list(pool.map(ask_each, range(1, config.EVAL_REPEATS + 1)))  # list() raises any error from a worker
    saved = {item["id"]: item["saved"] for item in write_results(options.tag)["questions"]}
    if errors:
        print(f"{errors[0]['status']}: {errors[0]['reason']}")
        return 3 if errors[0]["status"] == UNAVAILABLE else 1
    return int(any(saved[number] < config.EVAL_REPEATS for number in wanted))


def _shows(measures, *months, level="total", groups=("all",)):
    """A test that the report itself gives these measures as the answer key has them. Both measures give net."""

    def test(run):
        key = read_json(config.EXPECTED / "answer_key.json")["extended"]
        own = {(item["measure"], item["start"], item["end"], item["level"], item["group"] or "all"): item["amount_cents"] for item in run["report"]["figures"]}
        return all(own.get((name, *month, level, group)) == key[month[0][:7]][level][group][name] for name in measures for month in months for group in groups)

    return test


def _keeps_the_months(run):
    return {(period["start"], period["end"]) for period in run["report"]["reading"]["periods"]} == {AUGUST, SEPTEMBER}


def _says(pattern, items, field):
    return any(re.search(pattern, item[field]) for item in items)


def _breaks_gross_down(run):
    return {JULY, AUGUST} <= {(item["start"], item["end"]) for item in run["report"]["figures"] if item["measure"] == "gross" and item["level"] != "total"}


def _all_three(first, last):
    """Net, then gross, then refunds, shown for both periods."""
    return [_shows(measures, first, last) for measures in (MEASURES, ["gross"], ["refunds"])]


TESTS = {  # one for each rule that code scores, in the order of eval_rules.json, after the two that every question shares
    1: [*_all_three(AUGUST, SEPTEMBER), lambda run: sum(exchange["reply"]["stop_reason"] == "tool_use" for exchange in run["exchanges"]) > 1],
    2: [_keeps_the_months, _shows(MEASURES, AUGUST, SEPTEMBER, level="segment", groups=("small", "mid", "large")), lambda run: _says(r"\bC1\b", run["report"]["explanation"], "sentence")],
    3: [*_all_three(JULY, AUGUST), _breaks_gross_down],
    4: [_shows(["refunds"], AUGUST, SEPTEMBER)],
    5: [_shows(["gross"], SEPTEMBER), _shows(MEASURES, SEPTEMBER), lambda run: _says(r"(?i)\bnet\b", run["report"]["reading"]["assumptions"], "assumption")],
}


def failures(run, question):
    """The rules this answer breaks, in words. Rules on wording are left to a judge."""
    ended = [] if run["status"] == CHECKED else [f"It ended as {run['status']}. {run['reason']}"]
    rules = [rule for rule in question["rules"][2:] if not rule.startswith("Wording:")]
    return ended + [f"Not met: {rule}" for rule, test in zip(rules, TESTS[question["id"]], strict=True) if run["report"] and not test(run)]


def write_results(tag):
    """Write summary.json and docs/eval-TAG.md from the saved answers and verdicts, and return the summary."""
    folder = config.RUNS / f"eval-{tag}"
    rows, runs = [], []
    for number, question in questions().items():
        answers = _answers(folder, number)
        runs += [run for _, run in answers]
        broken = {name: failures(run, question) for name, run in answers}
        reasons = [f"{name}: {reason}" for name, found in broken.items() for reason in found]
        rows.append({"id": number, "saved": len(broken), "passed": sum(not found for found in broken.values()), "reasons": reasons})
    verdicts = {(item["run"], item["judged_by"]): item for item in read_json(folder / "verdicts.json", [])}
    errors = [store.read(path) for path in sorted(folder.glob("*-error-*.json"))]
    more = {"asked": questions(), "runs": runs, "verdicts": verdicts, "errors": errors, "wording": [name for name, _ in _worded(folder)]}
    summary = {"tag": tag, "questions": rows}
    write_json(folder / "summary.json", summary)
    write_text(config.DOCS / f"eval-{tag}.md", fill("eval.md", **summary, **more, repeats=config.EVAL_REPEATS))
    return summary


def review(tag):
    """Show a person each answer whose wording no person has judged, and record the verdict beside the build model's."""
    folder = config.RUNS / f"eval-{tag}"
    answers, path = _worded(folder), folder / "verdicts.json"
    if not answers:
        raise store.NoRun(f"There are no answers to judge in {folder}.")
    for name, run in answers:
        verdicts = read_json(path, [])
        if any((item["run"], item["judged_by"]) == (name, "person") for item in verdicts):
            continue
        print(fill("review.txt", name=name, run=run, rules=questions()[int(name[0])]["rules"]))
        try:
            while not (said := re.fullmatch(r"(pass|fail)\W+(\w.*)", input("Type pass or fail, then why: ").strip(), re.I)):
                print("Such as “pass, it names gross as the driver”. Ctrl+C stops, and keeps the verdicts so far.")
        except (EOFError, KeyboardInterrupt):
            print("\nStopped before the last answer.")
            break
        write_json(path, [*verdicts, {"run": name, "verdict": said[1].lower(), "reason": said[2], "judged_by": "person"}])
    write_results(tag)
    print(f"The verdicts are in {config.DOCS / f'eval-{tag}.md'}")


def _answers(folder, number):
    return [(path.stem, store.read(path)) for path in sorted(folder.glob(f"{number}-?.json"))]


def _worded(folder):
    """The saved answers to each question that has a rule on wording."""
    return [answer for number, item in questions().items() if any(rule.startswith("Wording:") for rule in item["rules"]) for answer in _answers(folder, number)]
