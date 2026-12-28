"""T460-PERF-0PBFP: fast compiled payload filters keep exact semantics."""

from __future__ import annotations

import math
import random
from collections import OrderedDict
from collections.abc import Mapping

import pytest

from mycelium import filters as F
from mycelium.filters import compile_where, matches


def _reference_where(where):
    """Reference compiler using the original operator helpers."""

    if not isinstance(where, Mapping):
        raise ValueError("filter must be a JSON object")
    checks = []
    for key, value in where.items():
        if not isinstance(key, str):
            raise ValueError("filter field names must be strings")
        if key in F._COMBINATORS:
            if not isinstance(value, list):
                raise ValueError(f"{key} needs a list of filter objects")
            children = [_reference_where(child) for child in value]
            if key == "$and":
                def check_and(payload, children=children):
                    return all(child(payload) for child in children)

                checks.append(check_and)
            else:
                def check_or(payload, children=children):
                    return any(child(payload) for child in children)

                checks.append(check_or)
            continue
        if key.startswith("$"):
            raise ValueError(f"unknown top-level filter operator: {key}")
        if not isinstance(value, Mapping):
            def check_scalar(payload, key=key, value=value):
                if not isinstance(payload, Mapping):
                    return False
                actual = payload.get(key, F._MISSING)
                if actual is F._MISSING:
                    return False
                if type(actual) is type(value) and not isinstance(
                    actual, (bool, list, tuple, Mapping)
                ):
                    return actual == value
                return F._json_equal(actual, value)

            checks.append(check_scalar)
        else:
            F._validate_field(value)
            operators = any(
                isinstance(name, str) and name.startswith("$")
                for name in value
            )
            if operators:
                matcher = F._compile_operators(value)

                def check_operators(payload, key=key, matcher=matcher):
                    if not isinstance(payload, Mapping):
                        return matcher(F._MISSING)
                    return matcher(payload.get(key, F._MISSING))

                checks.append(check_operators)
            else:
                def check_object(payload, key=key, value=value):
                    if not isinstance(payload, Mapping):
                        return False
                    actual = payload.get(key, F._MISSING)
                    if actual is F._MISSING:
                        return False
                    return F._json_equal(actual, value)

                checks.append(check_object)
    if not checks:
        return lambda payload: True
    if len(checks) == 1:
        return checks[0]

    def check_all(payload):
        return all(check(payload) for check in checks)

    return check_all


class _CustomEqual:
    """Non-JSON value that can compare equal to some Python objects."""

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return other == self.value


class _CustomMapping(Mapping):
    def __init__(self, data):
        self._data = dict(data)

    def __getitem__(self, key):
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def __eq__(self, other):
        return isinstance(other, Mapping) and dict(other) == self._data


PAYLOADS = [
    {},
    {"n": 0},
    {"n": 1},
    {"n": 1.0},
    {"n": True},
    {"n": None},
    {"n": "1"},
    {"n": 499},
    {"n": 500},
    {"n": 899},
    {"n": 900},
    {"n": float("nan")},
    {"n": float("inf")},
    {"tenant": "t7", "n": 600},
    {"tenant": "t8", "n": 600},
    {"tenant": "t7", "n": 900},
    {"tenant": None, "n": None},
    {"s": "abc"},
    {"s": "abd"},
    {"s": "ABC"},
    {"s": ""},
    {"tag": [1, 2]},
    {"tag": (1, 2)},
    {"tag": {"x": 1}},
    {"tag": {"x": True}},
    {"deep": {"a": [1, 2.0, {"b": "c"}]}},
    None,
    "not-a-mapping",
    [1, 2],
    7,
    OrderedDict([("n", 500), ("tenant", "t7")]),
    _CustomMapping({"n": 500, "tenant": "t7"}),
    _CustomEqual(5),
]

CONDITIONS = [
    {"n": 5},
    {"n": 1},
    {"n": 1.0},
    {"n": True},
    {"n": None},
    {"n": "1"},
    {"n": {"$eq": 1}},
    {"n": {"$eq": 1.0}},
    {"n": {"$eq": True}},
    {"n": {"$eq": None}},
    {"n": {"$eq": "1"}},
    {"n": {"$ne": 1}},
    {"n": {"$ne": True}},
    {"n": {"$ne": None}},
    {"n": {"$eq": 1, "$ne": 2}},
    {"n": {"$in": [1, 2, 3]}},
    {"n": {"$in": [1.0, True, None, "1"]}},
    {"n": {"$in": [{"x": 1}, [1, 2], (1, 2)]}},
    {"n": {"$in": [float("nan"), 1]}},
    {"n": {"$in": []}},
    {"n": {"$nin": [1, 2, 3]}},
    {"n": {"$nin": [float("nan"), 1]}},
    {"n": {"$nin": []}},
    {"n": {"$exists": True}},
    {"n": {"$exists": False}},
    {"n": {"$gt": 5}},
    {"n": {"$gte": 500}},
    {"n": {"$lt": 900}},
    {"n": {"$lte": 500}},
    {"n": {"$gte": 500, "$lt": 900}},
    {"n": {"$gt": 500, "$lte": 900}},
    {"n": {"$gte": 0, "$lte": 1000, "$ne": 500}},
    {"n": {"$gt": True}},
    {"n": {"$gt": None}},
    {"n": {"$gte": []}},
    {"n": {"$gt": float("nan"), "$lt": 900}},
    {"n": {"$gt": float("inf")}},
    {"s": {"$gte": "abc", "$lt": "abd"}},
    {"s": {"$gt": "abc", "$lte": "ABC"}},
    {"s": {"$gte": 5}},
    {"n": {"$gte": 500, "$lte": "z"}},
    {"n": {"$gte": 500, "$lte": "z", "$ne": 7}},
    {"n": {"$exists": True, "$gte": 500}},
    {"n": {"$exists": False}},
    {"tenant": "t7", "n": {"$gte": 500, "$lt": 900}},
    {"tenant": "t7", "n": {"$in": [500, 600, 900]}},
    {"tenant": {"$exists": True}, "n": {"$gte": 500, "$lt": 900}},
    {"tag": [1, 2]},
    {"tag": (1, 2)},
    {"tag": {"x": 1}},
    {"tag": {"x": True}},
    {"deep": {"a": [1, 2.0, {"b": "c"}]}},
    {},
    {"$and": []},
    {"$or": []},
    {"$and": [{"n": {"$gte": 500}}, {"tenant": "t7"}]},
    {"$or": [{"n": 5}, {"tenant": "t7"}]},
    {"$or": [{"n": {"$exists": False}}, {"tag": {"x": 1}}]},
    {"$and": [{"n": {"$gte": 500}}, {"$or": [{"s": "abc"}, {"n": 600}]}]},
    {"$and": [{"x": {"$exists": False}}, {"y": {"$exists": False}}]},
]


def test_optimized_filters_match_the_reference_compiler():
    for where in CONDITIONS:
        expected = _reference_where(where)
        actual = compile_where(where)
        for payload in PAYLOADS:
            assert actual(payload) == expected(payload), (where, payload)
            assert matches(payload, where) == expected(payload), (where, payload)


def test_optimized_filters_preserve_invalid_filter_errors():
    invalid = [
        [],
        {"$and": {}},
        {"$and": [1]},
        {"a": {"$eq": 1, "b": 2}},
        {"a": {"$in": "x"}},
        {"a": {"$exists": 1}},
        {"a": {"$wat": 1}},
        {"$wat": []},
        {1: 2},
        {"$or": [{"a": {"$gte": 1}}, {"b": {"$exists": "yes"}}]},
    ]
    for where in invalid:
        with pytest.raises(ValueError) as expected_error:
            _reference_where(where)
        with pytest.raises(ValueError) as actual_error:
            compile_where(where)
        assert str(actual_error.value) == str(expected_error.value)


def test_randomized_differential_against_reference_compiler():
    rng = random.Random(460)
    values = [
        None,
        True,
        False,
        0,
        1,
        2,
        1.0,
        2.5,
        "1",
        "a",
        "b",
        float("nan"),
        [],
        [1, 2],
        [1, 2.0],
        (1, 2),
        {},
        {"x": 1},
        {"x": True},
    ]
    scalar_choices = values
    range_values = [0, 1, 2, 500, 1.0, 2.5, "a", "b", "", True, None, float("nan")]
    payloads = []
    for _ in range(20):
        payload = {}
        for name in ("a", "b", "c"):
            if rng.random() < 0.85:
                payload[name] = rng.choice(values)
        payloads.append(payload)
    payloads.extend(PAYLOADS[:6])

    def random_field():
        value = rng.choice(range_values + [{"$in": [rng.choice(values) for _ in range(3)]}])
        if rng.random() < 0.45:
            return value
        ops = {}
        for _ in range(rng.randint(1, 3)):
            op = rng.choice(
                ["$eq", "$ne", "$in", "$nin", "$exists", "$gt", "$gte", "$lt", "$lte"]
            )
            if op == "$exists":
                ops[op] = rng.choice([True, False])
            elif op in ("$in", "$nin"):
                ops[op] = [rng.choice(values) for _ in range(rng.randint(0, 4))]
            elif op in ("$gt", "$gte", "$lt", "$lte"):
                ops[op] = rng.choice(range_values)
            else:
                ops[op] = rng.choice(scalar_choices)
        # Add a harmless numeric range often, so multi-range specialization is covered.
        if rng.random() < 0.4:
            ops["$gte"] = rng.choice([0, 1, 500, 1.0])
            ops["$lt"] = rng.choice([2, 900, 2.5])
        return ops

    def random_where(depth=0):
        where = {}
        for _ in range(rng.randint(0, 3)):
            name = rng.choice(["a", "b", "c", "missing"])
            where[name] = random_field()
        if depth < 2 and rng.random() < 0.35:
            comb = rng.choice(["$and", "$or"])
            where[comb] = [random_where(depth + 1) for _ in range(rng.randint(0, 2))]
        return where

    for _ in range(250):
        where = random_where()
        expected = _reference_where(where)
        actual = compile_where(where)
        for payload in payloads:
            assert actual(payload) == expected(payload), (where, payload)
