"""The answer, written by code from checked figures. The model's own sentences follow, with their numbers removed.

Code writes the headline, net and every change, so no amount depends on the model's wording.
"""

from datetime import date, timedelta

from .checks import NumberFilter
from .load_checks import load
from .metrics import LEVELS, MEASURES, amounts, net, recorded_dates

CHECKED = "Checked"
CHECK_FAILED = "Check failed"
NO_RECORDS = "No records"

NAMES = {"net": "net sales", "gross": "gross", "refunds": "refunds"}
BY_CODE = "worked out by code, not queried"
ONE_DAY = timedelta(days=1)


def money(cents):
    return f"{'−' if cents < 0 else ''}${abs(cents) // 100:,}.{abs(cents) % 100:02}"


def period_name(start, end):
    """Words that fit after “in”: “September 2026”, or “the period 2026-09-01 to 2026-09-14”."""
    first, after = date.fromisoformat(start), date.fromisoformat(end)
    last = after - ONE_DAY
    whole_month = first.day == after.day == 1 and (first.year, first.month) == (last.year, last.month)
    return f"{first:%B %Y}" if whole_month else f"the period {first} to {last}"


def write_answer(database, report, figures, checks):
    """Return the run's status, its reason and its answer."""
    periods = [_describe(database, *place) for place in sorted({(period["start"], period["end"]) for period in report["reading"]["periods"]})]
    recorded = [period for period in periods if period["first_record"]]
    notes = [*_notes(periods), *load(database).warnings]
    answer = {"headline": None, "metric": report["reading"]["metric"], "periods": periods, "notes": notes}
    if not recorded:
        answer["headline"] = f"Nothing is recorded in {' or '.join(period['name'] for period in periods)}."
        return {"status": NO_RECORDS, "reason": answer["headline"], "answer": answer}

    clean = NumberFilter(database, report)
    failed = [check["name"] for check in checks if not check["passed"]]
    if failed:
        answer.update(headline="A figure failed a check, so the explanation is held back.", failures=[{**item, "what": clean(item["what"])} for item in _failures(figures, checks)])
        return {"status": CHECK_FAILED, "reason": f"Failed: {', '.join(failed)}.", "answer": answer}

    compared = [recorded[0], recorded[-1]] if recorded[0]["end"] <= recorded[-1]["start"] else []
    table = _table(figures, periods, compared)
    counts = [count for check in checks for count in check.get("counts", [])]
    notes += _gaps(checks, clean)
    answer.update(
        headline=_headline(answer["metric"], table[0], periods, compared),
        compared=[period["name"] for period in compared],
        table=table,
        drivers=list(_drivers(database, figures, *compared)) if compared else [],
        counts=[{**count, "label": clean(count["label"]), "unit": clean(count["unit"])} for count in counts],
        assumptions=clean(report["reading"]["assumptions"]),
        explanation=clean(report["explanation"]),
        unknowns=clean(report["unknowns"]),
        next_check=clean(report["next_check"]),
    )
    answer["numbers_removed"] = clean.removed
    return {"status": CHECKED, "answer": answer}


def _describe(database, start, end):
    days = recorded_dates(database, start, end) or [None]
    return {"start": start, "end": end, "name": period_name(start, end), "first_record": days[0], "last_record": days[-1]}


def _notes(periods):
    """Records often stop before a month ends, so only a longer period with a single recorded day gets a warning."""
    for period in periods:
        first = period["first_record"]
        if not first:
            yield f"Nothing is recorded in {period['name']}."
        elif first == period["last_record"] and date.fromisoformat(period["end"]) - date.fromisoformat(period["start"]) > ONE_DAY:
            yield f"Every record in {period['name']} is dated {first}, so the data may cover only part of it."


def _gaps(checks, clean):
    """What a partial breakdown leaves out. The report named the groups, or Add up would have failed."""
    for level in (level for check in checks for level in check.get("levels", []) if level["gap"]):
        when = period_name(level["start"], level["end"])
        yield f"The {level['level']}s shown leave out {money(level['gap'])} of {level['measure']} in {when}: {', '.join(clean(level['left_out']))}."


def _failures(figures, checks):
    """Everything that failed, with the reported and the recalculated amount side by side."""

    def failure(check, item, what, reported, recalculated):
        found = "no such group" if recalculated is None else money(recalculated)
        return {"check": check, "what": f"{what} in {period_name(item['start'], item['end'])}", "reported": money(reported), "recalculated": found}

    for item in figures:
        what = f"{item['group'] or 'total'} {item['measure']}"
        if item["recalculated"] != item["amount_cents"]:
            yield failure("Recalculate", item, what, item["amount_cents"], item["recalculated"])
        if not item["match"]:
            yield failure("Match", item, f"{what} from {item['query_id']}", item["amount_cents"], item["recalculated"])
    for check in checks:
        for level in check.get("levels", []):
            if not level["passed"]:
                yield failure(check["name"], level, f"{level['measure']} added up by {level['level']}", level["added"], level["total"])
        for count in check.get("counts", []):
            if not count["match"]:
                yield {"check": check["name"], "what": f"{count['label']} from {count['query_id']}", "reported": str(count["value"]), "recalculated": "not recalculated"}


def _table(figures, periods, compared):
    """Gross, refunds and net by period for the total and each group reported. An amount nobody reported is None."""
    places = [(period["start"], period["end"]) for period in periods]
    known = {(item["level"], item["group"], item["measure"], item["start"], item["end"]): item["amount_cents"] for item in figures}
    groups = {("total", None)} | {place[:2] for place in known if place[3:] in places}
    rows = []
    for level, group in sorted(groups, key=lambda row: (LEVELS.index(row[0]), row[1] or "")):
        cells = []
        for place in places:
            gross, refunds = (known.get((level, group, measure, *place)) for measure in MEASURES)
            cells.append({"net": net(gross, refunds), "gross": gross, "refunds": refunds})
        before, after = (cells[periods.index(period)] for period in compared) if compared else ({}, {})
        rows.append({"level": level, "group": group, "amounts": cells, "change": {name: _change(before[name], after[name]) for name in after}})
    return rows


def _change(before, after):
    return None if before is None or after is None else after - before


def _headline(metric, total, periods, compared):
    """The measure asked about, then the other two, so gross always stands beside net."""
    lead, *others = sorted(NAMES, key=lambda name: name != metric)  # a stable sort, so only the first one moves
    cells = {period["name"]: cells for period, cells in zip(periods, total["amounts"]) if period["first_record"]}
    if not compared:
        return " ".join(_sentences(f"{_was(lead, one)} in {when}", *(_was(name, one) for name in others)) for when, one in cells.items())
    first, last = (period["name"] for period in compared)
    before, after, change = cells[first], cells[last], total["change"][lead]
    opening = f"{NAMES[lead]} {_moved(change)} in {last}, to {money(after[lead])}" if change else f"{NAMES[lead]} stayed at {money(after[lead])} in {last}"
    against = "" if compared[0]["end"] == compared[1]["start"] else f", compared with {first}"
    return _sentences(opening + against, *(_went(name, before[name], after[name]) for name in others))


def _sentences(lead, second, third):
    return " ".join(f"{text[0].upper()}{text[1:]}." for text in (lead, f"{second}, and {third}"))


def _was(name, cells):
    return f"{NAMES[name]} {'was' if name == 'gross' else 'were'} {money(cells[name])}"


def _moved(change):
    return f"{'rose' if change > 0 else 'fell'} {money(abs(change))}"


def _went(name, before, after):
    return f"{NAMES[name]} " + (f"{'rose' if after > before else 'fell'} from {money(before)} to {money(after)}" if before != after else f"stayed at {money(after)}")


def _drivers(database, figures, first, last):
    """Name who is behind more than half of the change in the measure that moved most, and which order holds most refunds.

    Every figure was recalculated, so these amounts equal the model's wherever it reported them. The
    note marks those it didn't.
    """
    reported = {(item["measure"], item["level"], item["group"], item["start"], item["end"]) for item in figures}

    def change(measure, level):
        before, after = (amounts(database, measure, period["start"], period["end"], level) for period in (first, last))
        return {group: after[group] - before[group] for group in after}

    def driver(level, group, periods, text):
        by_model = all((measure, level, group, period["start"], period["end"]) in reported for period in periods)
        return {"level": level, "group": group, "measure": measure, "text": text, "note": None if by_model else BY_CODE}

    measure = max(MEASURES, key=lambda name: abs(change(name, "total")[None]))
    total = change(measure, "total")[None]
    for customer, moved in sorted(change(measure, "customer").items()):
        if moved * total > 0 and 2 * abs(moved) > abs(total):
            share = f"{customer} accounts for {money(abs(moved))} of the {money(abs(total))} {'rise' if total > 0 else 'fall'} in {NAMES[measure]}."
            offset = f"{customer}’s {NAMES[measure]} {_moved(moved)}; the total {_moved(total)}."
            yield driver("customer", customer, (first, last), offset if abs(moved) > abs(total) else share)
    if measure == "refunds":
        refunds = amounts(database, measure, last["start"], last["end"], "order")
        for order, held in sorted(refunds.items()):
            if 2 * held > sum(refunds.values()):
                yield driver("order", order, (last,), f"Order {order} holds {money(held)} of the {money(sum(refunds.values()))} refunded in {last['name']}.")
