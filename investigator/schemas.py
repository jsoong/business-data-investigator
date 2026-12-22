"""The one tool the model may call, and the report it must return. Both are kept as JSON beside this file.

The API rejects number ranges and list limits in a schema, and may still return a reply that doesn't
match, so `read_report` checks the shape again. Every list item ends with a short field, because
the API can stop a list after an item that ends in long text.
"""

import json
import math
from pathlib import Path

from . import config
from .files import read_json
from .load_checks import is_date

HERE = Path(__file__).parent
REPORT_SCHEMA = read_json(HERE / "report_schema.json")
RUN_QUERY_TOOL = read_json(HERE / "run_query_tool.json")
RUN_QUERY_TOOL["description"] = RUN_QUERY_TOOL["description"].format(attempts=config.QUERY_ATTEMPTS, rows=config.RESULT_ROWS)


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
    """Yield each difference between a value and a schema. It covers only the keywords these schemas use."""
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
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < math.inf
        return is_number and (name == "number" or value == int(value))
    return isinstance(value, {"object": dict, "array": list, "string": str}[name])
