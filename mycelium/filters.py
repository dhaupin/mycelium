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
_RANGE_OPERATORS = ("$gt", "$gte", "$lt", "$lte")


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


# ---------------------------------------------------------------------------
# Fast compiled matchers. These keep the exact semantics of the general
# helpers above, but avoid nested per-operator closures and repeated type
# checks for the common scalar and range filter shapes.
# ---------------------------------------------------------------------------


def _scalar_matcher(value: Any) -> Predicate:
    if value is None:
        def check_none(actual):
            return actual is None

        return check_none
    value_type = type(value)
    if value_type is bool:
        def check_bool(actual, expected=value):
            return type(actual) is bool and actual == expected

        return check_bool
    if value_type is str:
        def check_str(actual, expected=value):
            if actual is _MISSING:
                return False
            kind = type(actual)
            if kind is str:
                return actual == expected
            if isinstance(actual, str):
                return actual == expected
            if (
                actual is None
                or kind is bool
                or kind is int
                or kind is float
                or kind is list
                or kind is tuple
                or kind is dict
            ):
                return False
            return _json_equal(actual, expected)

        return check_str
    if value_type is int or value_type is float:
        def check_number(actual, expected=value, expected_type=value_type):
            if actual is _MISSING:
                return False
            kind = type(actual)
            if kind is expected_type or kind is int or kind is float:
                return actual == expected
            if (
                actual is None
                or kind is bool
                or kind is str
                or kind is list
                or kind is tuple
                or kind is dict
            ):
                return False
            if isinstance(actual, bool):
                return False
            return _json_equal(actual, expected)

        return check_number

    def check_general(actual, expected=value, expected_type=value_type):
        if actual is _MISSING:
            return False
        if type(actual) is expected_type and not isinstance(
            actual, (bool, list, tuple, Mapping)
        ):
            return actual == expected
        return _json_equal(actual, expected)

    return check_general


def _object_matcher(value: Mapping) -> Predicate:
    def check_object(actual, expected=value):
        return actual is not _MISSING and _json_equal(actual, expected)

    return check_object


def _equality_matcher(expected: Any) -> Predicate:
    if expected is None:
        return lambda actual: actual is None
    if isinstance(expected, bool):
        return lambda actual, expected=expected: (
            isinstance(actual, bool) and actual == expected
        )
    if isinstance(expected, str):
        return lambda actual, expected=expected: (
            isinstance(actual, str) and actual == expected
        )
    if isinstance(expected, (int, float)):
        def check_number(actual, expected=expected):
            kind = type(actual)
            if kind is int or kind is float:
                return actual == expected
            return (
                isinstance(actual, (int, float))
                and not isinstance(actual, bool)
                and actual == expected
            )

        return check_number

    def check_general(actual, expected=expected):
        return _json_equal(actual, expected)

    return check_general


def _membership_matcher(entries: tuple, negate: bool) -> Predicate:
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
        def check_scalar(actual, negate=negate, entries=entries):
            if actual is _MISSING:
                return False
            kind = type(actual)
            if kind is str:
                found = actual in strings
            elif kind is bool:
                found = actual in booleans
            elif actual is None:
                found = has_none
            elif kind is int or kind is float:
                found = actual in numbers
            elif isinstance(actual, str):
                found = actual in strings
            elif isinstance(actual, bool):
                found = actual in booleans
            elif isinstance(actual, (int, float)):
                found = actual in numbers
            else:
                found = any(_json_equal(actual, entry) for entry in entries)
            return not found if negate else found

        return check_scalar

    def check_general(actual, negate=negate, entries=entries):
        if actual is _MISSING:
            return False
        found = any(_json_equal(actual, entry) for entry in entries)
        return not found if negate else found

    return check_general


def _single_range_matcher(operator: str, expected: Any) -> Predicate:
    if isinstance(expected, bool) or not isinstance(
        expected, (int, float, str)
    ):
        return lambda actual: False
    if isinstance(expected, str):
        def check_string(actual, operator=operator, expected=expected):
            if type(actual) is str:
                pass
            elif not isinstance(actual, str):
                return False
            if operator == "$gt":
                return actual > expected
            if operator == "$gte":
                return actual >= expected
            if operator == "$lt":
                return actual < expected
            return actual <= expected

        return check_string
    if expected != expected:
        return lambda actual: False

    def check_number(actual, operator=operator, expected=expected):
        kind = type(actual)
        if kind is not int and kind is not float:
            if isinstance(actual, bool) or not isinstance(actual, (int, float)):
                return False
        if operator == "$gt":
            return actual > expected
        if operator == "$gte":
            return actual >= expected
        if operator == "$lt":
            return actual < expected
        return actual <= expected

    return check_number


def _multi_range_matcher(operators: Mapping) -> Predicate:
    items = list(operators.items())
    bad_operand = False
    all_numbers = True
    all_strings = True
    for _operator, operand in items:
        if isinstance(operand, bool) or not isinstance(
            operand, (int, float, str)
        ):
            bad_operand = True
            break
        if isinstance(operand, str):
            all_numbers = False
        else:
            if operand != operand:
                bad_operand = True
                break
            all_strings = False
    if bad_operand:
        return lambda actual: False
    if all_numbers:
        def check_numbers(actual, items=items):
            kind = type(actual)
            if kind is not int and kind is not float:
                if isinstance(actual, bool) or not isinstance(
                    actual, (int, float)
                ):
                    return False
            for operator, operand in items:
                if operator == "$gt":
                    if not actual > operand:
                        return False
                elif operator == "$gte":
                    if not actual >= operand:
                        return False
                elif operator == "$lt":
                    if not actual < operand:
                        return False
                elif not actual <= operand:
                    return False
            return True

        return check_numbers
    if all_strings:
        def check_strings(actual, items=items):
            if type(actual) is not str and not isinstance(actual, str):
                return False
            for operator, operand in items:
                if operator == "$gt":
                    if not actual > operand:
                        return False
                elif operator == "$gte":
                    if not actual >= operand:
                        return False
                elif operator == "$lt":
                    if not actual < operand:
                        return False
                elif not actual <= operand:
                    return False
            return True

        return check_strings
    checks = [
        _single_range_matcher(operator, operand)
        for operator, operand in items
    ]

    def check_mixed(actual, checks=checks):
        for check in checks:
            if not check(actual):
                return False
        return True

    return check_mixed


def _single_operator_matcher(operator: str, expected: Any) -> Predicate:
    if operator == "$exists":
        wanted = expected

        def check_exists(actual, wanted=wanted):
            return (actual is not _MISSING) is wanted

        return check_exists
    if operator in _MEMBERSHIP:
        return _membership_matcher(tuple(expected), operator == "$nin")
    if operator == "$eq":
        equal = _equality_matcher(expected)

        def check_eq(actual, equal=equal):
            return actual is not _MISSING and equal(actual)

        return check_eq
    if operator == "$ne":
        equal = _equality_matcher(expected)

        def check_ne(actual, equal=equal):
            return actual is not _MISSING and not equal(actual)

        return check_ne
    if operator in _RANGE_OPERATORS:
        return _single_range_matcher(operator, expected)
    return _compile_operator(operator, expected)


def _operator_matcher(operators: Mapping) -> Predicate:
    items = list(operators.items())
    if len(items) == 1:
        return _single_operator_matcher(items[0][0], items[0][1])
    if all(operator in _RANGE_OPERATORS for operator, _ in items):
        return _multi_range_matcher(operators)
    checks = [
        _single_operator_matcher(operator, expected)
        for operator, expected in items
    ]

    def check_operators(actual, checks=checks):
        for check in checks:
            if not check(actual):
                return False
        return True

    return check_operators


def _compile_node(where: Mapping) -> Predicate:
    if not isinstance(where, Mapping):
        raise ValueError("filter must be a JSON object")
    # Each item is (tag, key, matcher/check, missing_result). tag 0 is a field
    # matcher and tag 1 is a compiled combinator child check.
    items = []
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

                items.append((1, None, check_and, True))
            else:
                def check_or(payload, children=children):
                    for child in children:
                        if child(payload):
                            return True
                    return False

                items.append((1, None, check_or, False))
            continue
        if key.startswith("$"):
            raise ValueError(f"unknown top-level filter operator: {key}")
        if isinstance(value, Mapping):
            _validate_field(value)
            operators = any(
                isinstance(name, str) and name.startswith("$")
                for name in value
            )
            if operators:
                matcher = _operator_matcher(value)
                items.append((0, key, matcher, bool(matcher(_MISSING))))
            else:
                items.append((0, key, _object_matcher(value), False))
        else:
            items.append((0, key, _scalar_matcher(value), False))
    if not items:
        return lambda payload: True
    if all(item[0] == 0 for item in items):
        fields = tuple(
            (key, matcher, missing_result)
            for _tag, key, matcher, missing_result in items
        )
        if len(fields) == 1:
            key, matcher, missing_result = fields[0]

            def check_one(payload, key=key, matcher=matcher, missing=missing_result):
                if type(payload) is dict:
                    return matcher(payload.get(key, _MISSING))
                if isinstance(payload, Mapping):
                    return matcher(payload.get(key, _MISSING))
                return missing

            return check_one

        def check_fields(payload, fields=fields):
            if type(payload) is dict:
                for key, matcher, _missing in fields:
                    if not matcher(payload.get(key, _MISSING)):
                        return False
                return True
            if isinstance(payload, Mapping):
                for key, matcher, _missing in fields:
                    if not matcher(payload.get(key, _MISSING)):
                        return False
                return True
            for _key, _matcher, missing in fields:
                if not missing:
                    return False
            return True

        return check_fields

    def check_items(payload, items=items):
        if type(payload) is dict:
            for tag, key, matcher, _missing in items:
                if tag == 0:
                    if not matcher(payload.get(key, _MISSING)):
                        return False
                elif not matcher(payload):
                    return False
            return True
        if isinstance(payload, Mapping):
            for tag, key, matcher, _missing in items:
                if tag == 0:
                    if not matcher(payload.get(key, _MISSING)):
                        return False
                elif not matcher(payload):
                    return False
            return True
        for tag, _key, matcher, missing in items:
            if tag == 0:
                if not missing:
                    return False
            elif not matcher(payload):
                return False
        return True

    return check_items


def compile_where(where: Mapping | None) -> Predicate | None:
    """Validate ``where`` and return a payload predicate, or ``None``."""
    if where is None:
        return None
    if not isinstance(where, Mapping):
        raise ValueError("filter must be a JSON object")
    try:
        return _compile_node(where)
    except RecursionError:
        raise ValueError("filter is nested too deeply") from None


def matches(payload: Any, where: Mapping | None) -> bool:
    """Return whether ``payload`` satisfies ``where``."""
    predicate = compile_where(where)
    return True if predicate is None else predicate(payload)
