"""How every file here is read and written: UTF-8 with LF endings, on every system."""

import json


def read_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")  # for half a character, which JSON can escape
    return path


def write_json(path, value):
    return write_text(path, json.dumps(value, indent=1, ensure_ascii=False) + "\n")
