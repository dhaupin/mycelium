"""Small JSON payload predicates for local filtered search.

This is deliberately not SQL and not full-text search. A predicate is a JSON
object whose field values are either a literal, an operator object, or one of
the top-level ``$and``/``$or`` combinators. Missing fields never match a field
operator; ``$exists: false`` is the explicit way to select them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Callable

Predicate = Callable[[Any], bool]

_MEMBERSHIP = {"$in", "$nin"}
_COMPARISONS = {"$eq", "$ne", "$gt", "$gte", "$lt", "$lte"}
_COMBINATORS = {"$and", "$or"}


def _json_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    if left is None or right is None:
        return left is right
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(
            _json_equal(a, b) for a, b in zip(left, right)
        )
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return left.keys() == right.keys() and all(
            _json_equal(left[key], right[key]) for key in left
        )
    return left == right


def _ordered(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return True
    return isinstance(left, str) and isinstance(right, str)


def _validate_field(expected: Any) -> None:
    if not isinstance(expected, Mapping):
        return
    operators = [key for key in expected if isinstance(key, str) and key.startswith("$")]
    if not operators:
        return
    if len(operators) != len(expected):
        raise ValueError("filter operator objects cannot mix field names and operators")
    for operator, value in expected.items():
        if operator == "$exists":
            if not isinstance(value, bool):
                raise ValueError("$exists needs a boolean")
        elif operator in _MEMBERSHIP:
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"{operator} needs a list")
        elif operator not in _COMPARISONS:
            raise ValueError(f"unknown filter operator: {operator}")


def _field_matches(actual: Any, expected: Any) -> bool:
    if isinstance(expected, Mapping):
        operators = [key for key in expected if isinstance(key, str) and key.startswith("$")]
        if operators:
            return all(_operator_matches(actual, key, value) for key, value in expected.items())
    return _json_equal(actual, expected)


def _operator_matches(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "$exists":
        if not isinstance(expected, bool):
            raise ValueError("$exists needs a boolean")
        return (actual is not _MISSING) is expected
    if actual is _MISSING:
        return False
    if operator in _MEMBERSHIP:
        if not isinstance(expected, (list, tuple)):
            raise ValueError(f"{operator} needs a list")
        found = any(_json_equal(actual, entry) for entry in expected)
        return found if operator == "$in" else not found
    if operator == "$eq":
        return _json_equal(actual, expected)
    if operator == "$ne":
        return not _json_equal(actual, expected)
    if operator not in _COMPARISONS:
        raise ValueError(f"unknown filter operator: {operator}")
    if not _ordered(actual, expected):
        return False
    if operator == "$gt":
        return actual > expected
    if operator == "$gte":
        return actual >= expected
    if operator == "$lt":
        return actual < expected
    return actual <= expected


class _Missing:
    pass


_MISSING = _Missing()


def _field(payload: Any, name: str) -> Any:
    if not isinstance(payload, Mapping):
        return _MISSING
    return payload.get(name, _MISSING)


def _compile_node(where: Mapping) -> Predicate:
    if not isinstance(where, Mapping):
        raise ValueError("filter must be a JSON object")
    checks: list[Predicate] = []
    for key, value in where.items():
        if not isinstance(key, str):
            raise ValueError("filter field names must be strings")
        if key in _COMBINATORS:
            if not isinstance(value, list):
                raise ValueError(f"{key} needs a list of filter objects")
            children = [_compile_node(child) for child in value]
            if key == "$and":
                def check_and(payload, children=children):
                    for child in children:
                        if not child(payload):
                            return False
                    return True

                checks.append(check_and)
            else:
                def check_or(payload, children=children):
                    for child in children:
                        if child(payload):
                            return True
                    return False

                checks.append(check_or)
            continue
        if key.startswith("$"):
            raise ValueError(f"unknown top-level filter operator: {key}")
        _validate_field(value)
        if not isinstance(value, Mapping):
            def check_scalar(payload, key=key, value=value):
                if not isinstance(payload, Mapping):
                    return False
                actual = payload.get(key, _MISSING)
                if actual is _MISSING:
                    return False
                if type(actual) is type(value) and not isinstance(
                    actual, (bool, list, tuple, Mapping)
                ):
                    return actual == value
                return _json_equal(actual, value)

            checks.append(check_scalar)
        else:
            operators = [
                name
                for name in value
                if isinstance(name, str) and name.startswith("$")
            ]
            if len(operators) == 1 and operators[0] == "$eq":
                expected = value["$eq"]

                def check_eq(payload, key=key, expected=expected):
                    if not isinstance(payload, Mapping):
                        return False
                    actual = payload.get(key, _MISSING)
                    if actual is _MISSING:
                        return False
                    if type(actual) is type(expected) and not isinstance(
                        actual, (bool, list, tuple, Mapping)
                    ):
                        return actual == expected
                    return _json_equal(actual, expected)

                checks.append(check_eq)
            else:
                checks.append(
                    lambda payload, key=key, value=value: _field_matches(
                        _field(payload, key), value
                    )
                )
    if not checks:
        return lambda payload: True
    if len(checks) == 1:
        return checks[0]

    def check_all(payload):
        for check in checks:
            if not check(payload):
                return False
        return True

    return check_all


def compile_where(where: Mapping | None) -> Predicate | None:
    """Validate ``where`` and return a payload predicate, or ``None``."""
    if where is None:
        return None
    if not isinstance(where, Mapping):
        raise ValueError("filter must be a JSON object")
    return _compile_node(where)


def matches(payload: Any, where: Mapping | None) -> bool:
    """Return whether ``payload`` satisfies ``where``."""
    predicate = compile_where(where)
    return True if predicate is None else predicate(payload)
