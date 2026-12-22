"""The page, the exports and the evaluation report. All of them come from templates/, so they can't disagree.

Nothing here works out a figure. It arranges what the run already holds.
"""

import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .answer import money, period_name
from .metrics import DEFINITIONS, MEASURES

MODES = {"live": "Live", "replayed": "Replayed", "simulated": "Simulated"}
EXPORTED = ("id", "question", "data", "mode", "parent", "status", "reason", "answer", "checks", "figures", "queries")
EXPORTED += ("asked_at", "seconds", "model", "prompt_hash", "code_version", "database_hash_before", "database_hash_after")


def signed(cents):
    return f"+{money(cents)}" if cents > 0 else money(cents)


TEMPLATES = Environment(loader=FileSystemLoader(Path(__file__).with_name("templates")), autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)
TEMPLATES.filters.update(money=money, signed=signed)
TEMPLATES.globals.update(modes=MODES, definitions=DEFINITIONS, period_name=period_name)


def fill(template, **values):
    text = TEMPLATES.get_template(template).render(**values)
    return text.encode("utf-8", "backslashreplace").decode("utf-8")  # half a character can't be sent or saved


def answer_page(runs, **values):
    """The page for the last run of a conversation. `original` and `differences` describe a replay."""
    run = runs[-1]
    sources = {(item["level"], item["group"], item["measure"], item["start"]): item["query_id"] for item in run["figures"]}
    answer = run["answer"] or {}
    return fill(
        "answer.html",
        run=run,
        earlier=runs[:-1],
        sources=sources,
        total_queries=sorted({query for (level, *_), query in sources.items() if level == "total"}),
        last_start=next((period["start"] for period in answer.get("periods", []) if period["name"] in answer.get("compared", [])[-1:]), None),
        has_gaps=any(cell[measure] is None for row in answer.get("table", []) for cell in row["amounts"] for measure in MEASURES),
        steps=list(_steps(answer)) if answer.get("compared") else [],
        **values,
    )


def _steps(answer):
    """The bars from the first period's net to the last's, with heights as parts of 100. A rise in refunds lowers net."""
    total = answer["table"][0]
    net = {period["name"]: cells["net"] for period, cells in zip(answer["periods"], total["amounts"])}
    first, last = answer["compared"]
    middle = net[first] + total["change"]["gross"]
    spans = [(f"{first} net", 0, net[first]), ("Change in gross", net[first], middle), ("Change in refunds", middle, net[last]), (f"{last} net", 0, net[last])]
    top, bottom = (pick(0, *(end for _, _, end in spans)) for pick in (max, min))
    scale = 100 / ((top - bottom) or 1)
    for number, (label, start, end) in enumerate(spans):
        change = number in (1, 2)
        place = {"top": (top - max(start, end)) * scale, "height": abs(end - start) * scale, "level": (top - end) * scale}
        yield {"label": label, "text": (signed if change else money)(end - start), "change": change, **place}


def exports(runs):
    """The two reports on a saved answer, by file ending. The model's raw report stays out, because its sentences weren't cleaned."""
    *earlier, run = [{name: run[name] for name in EXPORTED} for run in runs]
    document = {"definitions": DEFINITIONS, **run, "earlier_questions": earlier}
    text = json.dumps(document, indent=1, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8")
    return {"html": answer_page(runs, exported=True), "json": text + "\n"}


def file_name(run, ending):
    return f"{run['id'].replace(':', '').strip('/').replace('/', '-')}.{ending}"
