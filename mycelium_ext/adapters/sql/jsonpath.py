"""JSON path walking for the mutator functions.

MySQL spells a path `$.a[0].b`; PostgreSQL takes one argument per step. The
walker works on parsed tokens, so both spellings share one implementation
instead of two path parsers drifting apart.

A mutator only touches paths that already exist. MySQL does not create
intermediate objects, so `JSON_SET('{"a": 1}', '$.b.c', 2)` leaves the document
alone rather than inventing a `b`; the same rule keeps the PostgreSQL setter
honest.
"""

from __future__ import annotations

import copy

from .errors import SQLError

MAX_COMPONENTS = 256


def parse_mysql_path(path) -> list:
    """`$.a[0]."b c"` to `['a', 0, 'b c']`."""
    if path is None:
        raise SQLError("JSON path is required", "22023")
    text = str(path).strip()
    if not text.startswith("$"):
        raise SQLError(f"invalid JSON path: {path!r}", "22023")
    tokens: list = []
    index = 1
    while index < len(text):
        char = text[index]
        if char == ".":
            index += 1
            if index < len(text) and text[index] == '"':
                end = text.find('"', index + 1)
                if end < 0:
                    raise SQLError(f"invalid JSON path: {path!r}", "22023")
                tokens.append(text[index + 1:end])
                index = end + 1
                continue
            start = index
            while index < len(text) and text[index] not in ".[":
                index += 1
            if start == index:
                raise SQLError(f"invalid JSON path: {path!r}", "22023")
            key = text[start:index]
            if key == "*":
                raise SQLError("wildcards are not valid in a mutator path", "42000")
            tokens.append(key)
            continue
        if char == "[":
            end = text.find("]", index)
            if end < 0:
                raise SQLError(f"invalid JSON path: {path!r}", "22023")
            inner = text[index + 1:end].strip()
            if inner == "*":
                raise SQLError("wildcards are not valid in a mutator path", "42000")
            if inner.startswith('"') and inner.endswith('"') and len(inner) >= 2:
                tokens.append(inner[1:-1])
            else:
                try:
                    tokens.append(int(inner))
                except ValueError:
                    raise SQLError(f"invalid JSON path: {path!r}", "22023") from None
            index = end + 1
            continue
        raise SQLError(f"invalid JSON path: {path!r}", "22023")
    if len(tokens) > MAX_COMPONENTS:
        raise SQLError("JSON path has too many components", "54000")
    return tokens


def _child(value, token):
    if isinstance(value, dict) and isinstance(token, str):
        return value.get(token, _MISSING)
    if isinstance(value, list) and isinstance(token, int):
        if -len(value) <= token < len(value):
            return value[token]
    return _MISSING


class _Missing:
    def __repr__(self) -> str:
        return "<missing>"


_MISSING = _Missing()


def get_path(document, tokens):
    current = document
    for token in tokens:
        current = _child(current, token)
        if current is _MISSING:
            return _MISSING
    return current


def set_path(document, tokens, value):
    """Set an existing path. A missing parent leaves the document unchanged."""
    document = copy.deepcopy(document)
    if not tokens:
        return copy.deepcopy(value)
    parent = get_path(document, tokens[:-1])
    if parent is _MISSING:
        return document
    last = tokens[-1]
    if isinstance(parent, dict) and isinstance(last, str):
        parent[last] = copy.deepcopy(value)
    elif isinstance(parent, list) and isinstance(last, int) and -len(parent) <= last < len(parent):
        parent[last] = copy.deepcopy(value)
    return document


def remove_path(document, tokens):
    document = copy.deepcopy(document)
    if not tokens:
        return None
    parent = get_path(document, tokens[:-1])
    if parent is _MISSING:
        return document
    last = tokens[-1]
    if isinstance(parent, dict) and isinstance(last, str):
        parent.pop(last, None)
    elif isinstance(parent, list) and isinstance(last, int) and -len(parent) <= last < len(parent):
        del parent[last]
    return document


def keys_at(document):
    """Key names for an object, `None` for anything else, as MySQL reports it."""
    if isinstance(document, dict):
        return list(document.keys())
    return None
