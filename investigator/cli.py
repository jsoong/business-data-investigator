"""The commands. Exit codes: 0 it worked, 1 something didn't match, 2 called wrongly, 3 model unavailable."""

import argparse
import re
import shutil
import sys
from pathlib import Path

from . import config, evals, store
from .app import create_app
from .answer import CHECKED
from .load_checks import BadData
from .loop import UNAVAILABLE, CannotAsk, ask
from .model import LiveModel, ModelUnavailable, ScriptedModel
from .render import exports, file_name
from .simulate import QUESTION, SCENARIOS, prepared

DEMO = {  # name: the question, and the run it follows
    "1-net-sales": (QUESTION, None),
    "2-segments": ("Which segments were behind it?", "1-net-sales"),
    "3-refunds": ("Why did customers ask for more refunds in September 2026?", None),
}


def main(arguments=None):
    sys.stdout.reconfigure(encoding="utf-8")  # redirected output on Windows can't hold “−” otherwise
    options = _parser().parse_args(arguments)
    try:
        return options.command(options)
    except store.NoRun as error:
        print(error)
        return 2
    except (BadData, CannotAsk) as error:
        print(error)
        return 1
    except ModelUnavailable as error:
        print(f"{UNAVAILABLE}: {error}")
        return 3


def _parser():
    parser = argparse.ArgumentParser(prog="python -m investigator", description="Ask why sales changed, and check every figure.")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    def command(function, name, about):
        added = commands.add_parser(name, help=about, description=about)
        added.set_defaults(command=function)
        return added

    asking = command(ask_one, "ask", "Ask one question and save the run. Needs a key.")
    asking.add_argument("question", type=_question)
    asking.add_argument("--data", choices=config.DATABASES, default=config.DEFAULT_DATA, help="a follow-up stays on its parent's data")
    asking.add_argument("--parent", metavar="RUN", help="the run this question follows")
    asking.add_argument("--out", metavar="FOLDER", type=Path, default=config.RUNS)
    command(demo, "demo", "Ask the three demo questions and replace runs/demo/. Needs a key.")
    command(simulate, "simulate", "Write runs/simulated/ with a scripted model.")
    replaying = command(replay, "replay", "Run the queries and checks of saved runs again. Needs no key.").add_mutually_exclusive_group(required=True)
    replaying.add_argument("run", nargs="?", metavar="RUN", help="a path, or an ID such as demo/1-net-sales")
    replaying.add_argument("--all", action="store_true", help="every run under runs/")
    exporting = command(export, "export", "Write a saved run as an HTML and a JSON report. Needs no key.")
    exporting.add_argument("run", metavar="RUN")
    exporting.add_argument("--out", metavar="FOLDER", type=Path, required=True)
    serving = command(serve, "serve", "Open the page on this computer.")
    serving.add_argument("--port", type=int, default=config.PORT)
    evaluating = command(evaluate, "eval", "Ask the five evaluation questions three times each, and score them. Needs a key.")
    evaluating.add_argument("--tag", type=_tag, required=True)
    evaluating.add_argument("--questions", type=_numbers, default=list(evals.TESTS), metavar="1,3")
    evaluating.add_argument("--without-metric-rules", action="store_true", help="an experiment: leave the metric rules out of the prompt")
    command(review, "review", "Judge the wording of saved evaluation answers.").add_argument("--tag", type=_tag, required=True)
    return parser


def _question(text):
    if not text.strip():
        raise argparse.ArgumentTypeError("the question is empty")
    return text.strip()


def _tag(text):
    if not re.fullmatch(r"[\w-]+", text):  # it becomes part of a folder and a file name
        raise argparse.ArgumentTypeError("use letters, digits, - and _ only")
    return text


def _numbers(text):
    if not re.fullmatch(r"[1-5](,[1-5])*", text):
        raise argparse.ArgumentTypeError("use numbers from 1 to 5, such as 1,3")
    return sorted({int(number) for number in text.split(",")})


def ask_one(options):
    parents = store.conversation(options.parent) if options.parent else []
    run = ask(options.question, LiveModel(), options.data, parents)
    _show(run, store.save(run, options.out))
    return _exit_code([run])


def demo(options):
    folder, runs = config.RUNS / "demo", {}
    for name, (question, follows) in DEMO.items():
        if follows and not runs[follows]["report"]:
            print(f"Not asked, because {follows} has no report: {question}")
            continue
        run = ask(question, LiveModel(), parents=[runs[follows]] if follows else [])
        if not runs and run["status"] == UNAVAILABLE:  # keep the last demo until there is an answer to replace it
            _show(run, "Not saved, so runs/demo/ is unchanged")
            return 3
        if not runs:
            shutil.rmtree(folder, ignore_errors=True)
        runs[name] = run
        _show(run, store.save(run, folder, name))
        if run["status"] == UNAVAILABLE:
            break
    return _exit_code(runs.values())


def simulate(options):
    unexpected = 0
    for name, scenario in SCENARIOS.items():
        run = ask(QUESTION, ScriptedModel(prepared(scenario["replies"])), scenario["data"])
        _show(run, store.save(run, config.RUNS / "simulated", name))
        unexpected += run["status"] != scenario["ends_as"]
    return int(unexpected > 0)


def replay(options):
    runs = store.all_runs() if options.all else [run["id"] for run in store.conversation(options.run)]
    failed = 0
    for run in runs:
        unexpected = 0
        for field, saved, new in store.replay(run):
            known = store.known_difference(run, field)
            unexpected += not known
            print(f"  {run}: {field} was {str(saved)[:80]}, now {str(new)[:80]}" + (f". Expected since {known['commit']}: {known['reason']}" if known else ""))
        print(f"{'DIFFERENT' if unexpected else 'Same'}: {run}")
        failed += unexpected > 0
    print(f"{len(runs)} saved runs replayed, {failed} with a difference." if runs else "There are no saved runs to replay.")
    return int(failed > 0 or not runs)


def export(options):
    runs = store.conversation(options.run)
    options.out.mkdir(parents=True, exist_ok=True)
    for ending, text in exports(runs).items():
        path = options.out / file_name(runs[-1], ending)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path)
    return 0


def serve(options):
    create_app().run(config.HOST, options.port, debug=False)
    return 0


def evaluate(options):
    return evals.evaluate(options.tag, options.questions, options.without_metric_rules, _show)


def review(options):
    evals.review(options.tag)
    return 0


def _show(run, path):
    """The outcome goes last, because the last line has to say why a model was unavailable."""
    print(f"{path} ({run['mode']})")
    for failure in (run["answer"] or {}).get("failures", []):
        print(f"  {failure['check']}: {failure['what']}. Reported: {failure['reported']}. Recalculated: {failure['recalculated']}")
    print(f"{run['status']}: {run['reason'] or run['answer']['headline']}", flush=True)


def _exit_code(runs):
    statuses = {run["status"] for run in runs}
    return 3 if UNAVAILABLE in statuses else int(statuses != {CHECKED})
