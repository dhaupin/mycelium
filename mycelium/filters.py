"""Small JSON payload predicates for local filtered search.

This is deliberately not SQL and not full-text search. A predicate is a JSON
object whose field values are either a literal, an operator object, or one of
the top-level ``$and``/``$or`` combinators. Missing fields never match a field
operator; ``$exists: false`` is the explicit way to select them.
"""

from __future__ import annotations

from collections.abc import Mapping
from operator import ge, gt, le, lt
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


class _Missing:
    pass


_MISSING = _Missing()


def _compile_equality(expected: Any) -> Predicate:
    if expected is None:
        return lambda actual: actual is None
    if isinstance(expected, bool):
        return lambda actual: isinstance(actual, bool) and actual == expected
    if isinstance(expected, str):
        return lambda actual: isinstance(actual, str) and actual == expected
    if isinstance(expected, (int, float)):
        def equal_number(actual):
            return (
                isinstance(actual, (int, float))
                and not isinstance(actual, bool)
                and actual == expected
            )

        return equal_number
    return lambda actual: _json_equal(actual, expected)


def _compile_membership_found(entries: tuple) -> Predicate:
    strings: set = set()
    numbers: set = set()
    booleans: set = set()
    has_none = False
    scalar = True
    for entry in entries:
        if entry is None:
            has_none = True
        elif isinstance(entry, bool):
            booleans.add(entry)
        elif isinstance(entry, str):
            strings.add(entry)
        elif isinstance(entry, float) and entry != entry:
            scalar = False
            break
        elif isinstance(entry, (int, float)):
            numbers.add(entry)
        else:
            scalar = False
            break
    if scalar:
        def found_scalar(actual):
            kind = type(actual)
            if kind is str:
                return actual in strings
            if kind is bool:
                return actual in booleans
            if actual is None:
                return has_none
            if kind is int or kind is float:
                return actual in numbers
            if isinstance(actual, str):
                return actual in strings
            if isinstance(actual, bool):
                return actual in booleans
            if isinstance(actual, (int, float)):
                return actual in numbers
            return any(_json_equal(actual, entry) for entry in entries)

        return found_scalar

    def found_general(actual):
        return any(_json_equal(actual, entry) for entry in entries)

    return found_general


_COMPARE = {"$gt": gt, "$gte": ge, "$lt": lt, "$lte": le}


def _compile_operator(operator: str, expected: Any) -> Predicate:
    if operator == "$exists":
        if not isinstance(expected, bool):
            raise ValueError("$exists needs a boolean")
        wanted = expected

        def check_exists(actual):
            return (actual is not _MISSING) is wanted

        return check_exists
    if operator in _MEMBERSHIP:
        if not isinstance(expected, (list, tuple)):
            raise ValueError(f"{operator} needs a list")
        found = _compile_membership_found(tuple(expected))
        if operator == "$in":
            def check_in(actual):
                if actual is _MISSING:
                    return False
                return found(actual)

            return check_in

        def check_nin(actual):
            if actual is _MISSING:
                return False
            return not found(actual)

        return check_nin
    if operator == "$eq":
        equal = _compile_equality(expected)

        def check_eq(actual):
            return actual is not _MISSING and equal(actual)

        return check_eq
    if operator == "$ne":
        equal = _compile_equality(expected)

        def check_ne(actual):
            return actual is not _MISSING and not equal(actual)

        return check_ne
    compare = _COMPARE.get(operator)
    if compare is None:
        raise ValueError(f"unknown filter operator: {operator}")
    if isinstance(expected, bool):
        return lambda actual: False
    if isinstance(expected, (int, float)):
        def compare_number(actual, compare=compare, expected=expected):
            if not isinstance(actual, (int, float)) or isinstance(actual, bool):
                return False
            return bool(compare(actual, expected))

        return compare_number
    if isinstance(expected, str):
        def compare_string(actual, compare=compare, expected=expected):
            return isinstance(actual, str) and bool(compare(actual, expected))

        return compare_string
    return lambda actual: False


def _compile_operators(operators: Mapping) -> Predicate:
    compiled = [
        _compile_operator(name, operand)
        for name, operand in operators.items()
    ]
    if len(compiled) == 1:
        return compiled[0]

    def check_operators(actual):
        for check in compiled:
            if not check(actual):
                return False
        return True

    return check_operators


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
            operators = any(
                isinstance(name, str) and name.startswith("$")
                for name in value
            )
            if operators:
                matcher = _compile_operators(value)

                def check_operators(payload, key=key, matcher=matcher):
                    if not isinstance(payload, Mapping):
                        return matcher(_MISSING)
                    return matcher(payload.get(key, _MISSING))

                checks.append(check_operators)
            else:
                def check_object(payload, key=key, value=value):
                    if not isinstance(payload, Mapping):
                        return False
                    actual = payload.get(key, _MISSING)
                    if actual is _MISSING:
                        return False
                    return _json_equal(actual, value)

                checks.append(check_object)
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
