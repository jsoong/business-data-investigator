"""Every check on an answer. A report's figures pass through here before anything is shown.

- Match: the figure appears in the result of the query it cites.
- Recalculate: metrics.py gets the same figure from the raw rows.
- Add up: the groups of a breakdown add up to the recalculated total.
- Counts and rates: the value appears in its query, and isn't money. Nothing works it out again.
"""

import calendar
import re

from .load_checks import load
from .metrics import MEASURES, amounts, figure, recorded_dates

BREAKDOWN = ("measure", "start", "end", "level")
MONEY = re.compile(r"[$€£¢]|(?<![a-z])(?:cents?|dollars?|usd|amounts?|gross|net|sales|revenue)(?![a-z])", re.I)


def missing_from(database, report, inherited):
    """What a report lacks before it can be checked, in words. A period with no records needs no totals."""
    recorded = [period for period in periods_of(report) if recorded_dates(database, *period)]
    given = {_place(item) for item in [*report["figures"], *inherited]}
    missing = [f"total {measure} from {start} up to {end}" for start, end in recorded for measure in MEASURES if (measure, start, end, "total", None) not in given]
    if recorded and not report["figures"]:
        missing.append("at least one figure of its own")
    return missing


def run_checks(database, report, inherited, log):
    """Return the figures with what each check found, and the verdict of each check. A made-up group is recalculated as None.

    `inherited` holds the totals of the answer this one follows. They fill in for totals the report
    left out, and they are checked again like the rest. `log` holds every query in the conversation.
    """
    queries = {query["query_id"]: query for query in log}
    periods, own = periods_of(report), {_place(item) for item in report["figures"]}
    borrowed = [item for item in inherited if (item["start"], item["end"]) in periods and _place(item) not in own]
    figures = [
        {**item, "amount_cents": int(item["amount_cents"]), "inherited": item in borrowed, "match": _matches(item, queries), "recalculated": amounts(database, *_place(item)[:4]).get(item["group"])}
        for item in [*report["figures"], *borrowed]
    ]
    levels = list(_add_up(database, figures, report["partial_levels"]))
    checks = [
        {"name": "Match", "passed": all(item["match"] for item in figures)},
        {"name": "Recalculate", "passed": all(item["recalculated"] == item["amount_cents"] for item in figures)},
        {"name": "Add up", "passed": all(level["passed"] for level in levels), "levels": levels},
    ]
    if report["other_figures"]:
        counts = [{**item, "match": item["value"] in _cells(item, queries) and not is_money(item), "note": "traced, not recalculated"} for item in report["other_figures"]]
        checks.append({"name": "Counts and rates", "passed": all(item["match"] for item in counts), "counts": counts})
    return figures, checks


def periods_of(report):
    """The start and end of each period in a report, in order."""
    return sorted({(period["start"], period["end"]) for period in report["reading"]["periods"]})


def _place(item):
    """What a figure measures. Two figures with the same place must have the same amount."""
    return tuple(item[name] for name in (*BREAKDOWN, "group"))


def _cells(item, queries):
    """The values in the column an item cites. For a group, only those in rows that hold its name."""
    query = queries.get(item["query_id"], {"columns": [], "rows": []})
    rows = [row for row in query["rows"] if item["group"] is None or item["group"] in row]
    return [row[place] for place, column in enumerate(query["columns"]) if column == item["column"] for row in rows]


def _matches(item, queries):
    """True if the cited query holds the amount. 7500.0 counts as 7500, and text never counts.

    A query often returns no row for a group with nothing in a period, so a zero also matches a
    complete result without one. Recalculate still has to confirm that it is zero.
    """
    if item["amount_cents"] in _cells(item, queries):
        return True
    query = queries.get(item["query_id"])
    complete = query is not None and query["status"] in ("worked", "no_rows") and item["column"] in query["columns"]
    return item["amount_cents"] == 0 and complete


def is_money(count):
    """True if a count or rate is really an amount, by its unit and column. Amounts belong in `figures`, where they are recalculated."""
    unit = count["unit"].strip() or count["label"]
    return not re.search("%|per ?cent", unit, re.I) and bool(MONEY.search(f"{unit} {count['column']}"))


def _add_up(database, figures, partial_levels):
    """Compare each breakdown with its total. A gap passes only if the groups named as left out hold exactly that much."""
    breakdowns = {}
    for item in figures:
        if item["level"] != "total" and item["recalculated"] is not None:
            breakdowns.setdefault(_place(item)[:4], {})[item["group"]] = item["amount_cents"]
    for place, groups in breakdowns.items():
        total, added, held = figure(database, *place[:3], "total", None), sum(groups.values()), amounts(database, *place)
        left_out = [group for item in partial_levels if tuple(item[name] for name in BREAKDOWN) == place for group in item["groups_left_out"]]
        named = sum(held.get(group, 0) for group in {*left_out} - groups.keys())
        yield {**dict(zip(BREAKDOWN, place)), "added": added, "total": total, "gap": total - added, "left_out": left_out, "passed": total - added in (0, named)}


class NumberFilter:
    """Replaces every number in the model's sentences, and counts them. Dates, years and IDs stay.

    A year is one near the records, or of a period with nothing recorded, because 2000 is more likely an amount.
    An ID is one the records hold, or a query's. A day needs its month: “5 September”.
    """

    def __init__(self, database, report):
        records = load(database)
        names = {*records.segments, *records.segments.values(), *records.orders, *(refund.refund_id for refund in records.refunds)}
        ids = [re.escape(name) for name in sorted(names, key=len, reverse=True) if re.search(r"[^\W\d]", name)]
        near = {int(day[:4]) + step for day in recorded_dates(database) for step in (-1, 0, 1)}
        near |= {int(start[:4]) for start, end in periods_of(report) if not recorded_dates(database, start, end)}
        year = "|".join(f"{number:04}" for number in sorted(near))
        month = "(?:" + "|".join([*calendar.month_name[1:], *calendar.month_abbr[1:], "Sept"]) + r")\.?"
        day = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
        things = r"(?!\s*(?:orders|refunds|customers|times|more|fewer|less)\b)"  # in “In August 14 orders”, 14 is a count
        written = rf"(?:{month} {day}|{day} (?:of )?{month})"
        dates = [rf"(?:{year})-(?:0[1-9]|1[0-2])(?:-\d\d)?", rf"{written},? (?:{year})", rf"{written}{things}", year]
        unit = r"\s*(?:%|per ?cent|cents?\b|dollars?\b|USD)"
        keep = rf"(?<!\w)(?:(?:{'|'.join([*ids, r'Q\d+'])})(?!\w)|(?:{'|'.join(dates)})(?!\w|[.,]\d|{unit}))"
        digit = "[\\d\u00bc-\u00be\u2150-\u215e]"  # and fractions such as ½
        number = rf"(?:(?<!\w)[-−+]\s?)?(?:[$€£]\s?[-−]?)?\w*{digit}\w*(?:[.,:/]?{digit}\w*)*(?:\s?%)?"
        self._pattern = re.compile(f"({keep})|{number}")
        self.removed = 0

    def __call__(self, value):
        """Clean a text, or every text inside a list or dict."""
        if isinstance(value, dict):
            return {name: self(part) for name, part in value.items()}
        if isinstance(value, list):
            return [self(part) for part in value]
        return self._pattern.sub(self._replace, value) if isinstance(value, str) else value

    def _replace(self, found):
        self.removed += not found[1]
        return found[1] or "[number removed]"
