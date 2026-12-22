"""The one tool the model may call, and the report it must return.

The API rejects number ranges and list limits in a schema, and may still return a reply that doesn't
match, so `read_report` checks the shape again. Every list item ends with a short field, because
the API can stop a list after an item that ends in long text.
"""

import json
import math

from . import config
from .load_checks import is_date
from .metrics import LEVELS, MEASURES


def _object(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _list(**properties):
    return {"type": "array", "items": _object(**properties)}


def _text(description):
    return {"type": "string", "description": description}


def _text_or_null(description):
    return {"type": ["string", "null"], "description": description}


def _choice(values, description):
    return {"type": "string", "enum": list(values), "description": description}


def _date(description):
    return {"type": "string", "format": "date", "description": description}


START = _date("First date included, YYYY-MM-DD")
END = _date("First date after the period, so it is excluded, YYYY-MM-DD")
QUERY_ID = _text("The query whose result holds this value, such as Q1")
COLUMN = _text("The result column that holds this value, exactly as the query named it")

RUN_QUERY_TOOL = {
    "name": "run_query",
    "description": (
        "Run one read-only SQLite SELECT on the tables customers, orders and refunds. "
        "The reply holds query_id, status, columns, rows, error and attempts_left. "
        f"Each question allows {config.QUERY_ATTEMPTS} attempts, and failed or refused queries use one too. "
        f"A result is cut off after {config.RESULT_ROWS} rows, and its status then says cut_off."
    ),
    "strict": True,
    "input_schema": _object(
        sql=_text("One SELECT statement"),
        purpose=_text("One short line: what this query checks, and which earlier result prompted it"),
    ),
}

REPORT_SCHEMA = _object(
    reading=_object(
        metric=_choice(["net", *MEASURES], "What the question's measure was taken to mean"),
        periods=_list(start=START, end=END),
        assumptions=_list(assumption=_text("One assumption, without units"), topic=_text("One or two words")),
    ),
    figures=_list(
        measure=_choice(MEASURES, "Never net or a change"),
        start=START,
        end=END,
        level=_choice(LEVELS, "What the figure covers"),
        group=_text_or_null("The segment, customer ID or order ID. Null for the total"),
        amount_cents={"type": "integer", "description": "Whole cents, as the query returned it"},
        query_id=QUERY_ID,
        column=COLUMN,
    ),
    other_figures=_list(
        label=_text("What was counted or worked out"),
        value={"type": "number"},
        unit=_text("Such as orders or percent"),
        group=_text_or_null("The group it covers. Null for everything"),
        query_id=QUERY_ID,
        column=COLUMN,
    ),
    partial_levels=_list(
        groups_left_out={"type": "array", "items": {"type": "string"}, "description": "Groups left out on purpose"},
        measure=_choice(MEASURES, "The measure they were left out of"),
        start=START,
        end=END,
        level=_choice([level for level in LEVELS if level != "total"], "The level the groups belong to"),
    ),
    explanation=_list(
        sentence=_text("One plain sentence on what moved, with no amounts"),
        measure=_choice(["net", *MEASURES], "The measure the sentence is about"),
    ),
    unknowns=_list(
        unknown=_text("What the records can't show"),
        evidence=_text("The evidence that would settle it"),
        topic=_text("One or two words"),
    ),
    next_check=_text("One sentence on what to check next"),
)


def read_report(text):
    """Return the report and a list of what is wrong with its format. The report is None if it isn't JSON."""
    try:
        report = json.loads(text)
    except ValueError as error:
        return None, [f"The report isn't valid JSON: {error}"]
    problems = list(_mismatches(report, REPORT_SCHEMA, "report"))
    if not problems and len(report["explanation"]) > config.EXPLANATION_ITEMS:
        problems.append(f"report.explanation has more than {config.EXPLANATION_ITEMS} items")
    if not problems and not report["reading"]["periods"]:
        problems.append("report.reading.periods is empty")
    return report, problems


def _mismatches(value, schema, place):
    """Yield each difference between a value and a schema. It covers only the keywords used above."""
    types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    if not any(_has_type(value, name) for name in types):
        yield f"{place} isn't {' or '.join(types)}"
    elif "enum" in schema and value not in schema["enum"]:
        yield f"{place} isn't one of {', '.join(schema['enum'])}"
    elif schema.get("format") == "date" and not is_date(value):
        yield f"{place} isn't a real date written YYYY-MM-DD"
    elif isinstance(value, dict):
        for name in sorted(schema["properties"].keys() ^ value.keys()):
            yield f"{place}.{name} is {'not expected' if name in value else 'missing'}"
        for name in schema["properties"].keys() & value.keys():
            yield from _mismatches(value[name], schema["properties"][name], f"{place}.{name}")
        if {"start", "end"} <= value.keys() and str(value["start"]) >= str(value["end"]):
            yield f"{place}.end isn't after its start"
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from _mismatches(item, schema["items"], f"{place}[{number}]")


def _has_type(value, name):
    if name == "null":
        return value is None
    if name in ("integer", "number"):  # Python counts True as a number, and accepts NaN in JSON
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        return is_number and (name == "number" or value == int(value))
    return isinstance(value, {"object": dict, "array": list, "string": str}[name])
