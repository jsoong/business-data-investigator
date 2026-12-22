"""The page, the exports and the evaluation report. All of them come from templates/, so they can't disagree.

Nothing here works out a figure. It arranges what the run already holds.
"""

import json
from datetime import date, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .metrics import DEFINITIONS


def money(cents, plus=""):
    """Dollars from cents. A change passes “+” as `plus`, so that a rise shows its sign too."""
    return f"{'−' if cents < 0 else plus if cents else ''}${abs(cents) // 100:,}.{abs(cents) % 100:02}"


def period_name(start, end):
    """Words that fit after “in”: “September 2026”, or “the period 2026-09-01 to 2026-09-14”."""
    first, after = date.fromisoformat(start), date.fromisoformat(end)
    last = after - timedelta(days=1)
    whole_month = first.day == after.day == 1 and (first.year, first.month) == (last.year, last.month)
    return f"{first:%B %Y}" if whole_month else f"the period {first} to {last}"


TEMPLATES = Environment(loader=FileSystemLoader(Path(__file__).with_name("templates")), autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)
TEMPLATES.filters.update(money=money)
TEMPLATES.globals.update(definitions=DEFINITIONS, period_name=period_name)


def fill(template, **values):
    text = TEMPLATES.get_template(template).render(**values)
    return text.encode("utf-8", "backslashreplace").decode("utf-8")  # half a character can't be sent or saved


def answer_page(runs, **values):
    """The page for the last run of a conversation. `original` and `differences` describe a replay."""
    run, answer = runs[-1], runs[-1]["answer"] or {}
    cited = {(item["level"], item["group"], item["measure"], item["start"], item["end"]): item["query_id"] for item in run["figures"]}
    values["total_queries"] = sorted({query for (level, *_), query in cited.items() if level == "total"})
    if answer.get("compared"):
        values["steps"] = _steps(answer)
        values["last"] = next(period for period in answer["periods"] if period["name"] == answer["compared"][-1])
    return fill("answer.html", run=run, earlier=runs[:-1], sources=cited, **values)


def _steps(answer):
    """Where each bar of the chart starts and ends, from the first period's net to the last's. A rise in refunds lowers net."""
    total = answer["table"][0]
    net = {period["name"]: cells["net"] for period, cells in zip(answer["periods"], total["amounts"])}
    first, last = answer["compared"]
    middle = net[first] + total["change"]["gross"]
    return [(f"{first} net", 0, net[first]), ("Change in gross", net[first], middle), ("Change in refunds", middle, net[last]), (f"{last} net", 0, net[last])]


def exports(runs):
    """The two reports on a saved answer, by file ending. The model's raw report stays out, because its sentences weren't cleaned."""
    *earlier, run = [{name: value for name, value in run.items() if name not in ("exchanges", "report")} for run in runs]
    for asked in (*earlier, run):  # the answer holds the same counts, with the numbers in their labels removed
        asked["checks"] = [{name: value for name, value in check.items() if name != "counts"} for check in asked["checks"]]
    document = {"definitions": DEFINITIONS, **run, "earlier_questions": earlier}
    text = json.dumps(document, indent=1, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8")
    return {"html": answer_page(runs, exported=True), "json": text + "\n"}


def file_name(run, ending):
    return f"{run['id'].replace(':', '').strip('/').replace('/', '-')}.{ending}"
