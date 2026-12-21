"""A filter's plan estimate is a bound, not a materialized key set."""

import json

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.planner import build_select_plan

ROWS = 40


@pytest.fixture()
def store(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "estimate.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        [f"k{number:03d}" for number in range(ROWS)],
        [[1, 0, 0, 0]] * ROWS,
        [{"n": number % 4, "s": f"g{number % 3}"} for number in range(ROWS)],
    )
    db.build_payload_index()
    try:
        yield db
    finally:
        db.close()


@pytest.mark.parametrize(
    "where, expected",
    (
        ({"n": 2}, 10),
        ({"n": {"$gte": 2}}, 20),
        ({"n": {"$gte": 1, "$lt": 3}}, 20),
        ({"$and": [{"n": {"$gte": 1}}, {"n": {"$lt": 3}}]}, 30),
        ({"$and": [{"n": 2}, {"s": "g1"}]}, 10),
        ({"n": 2, "s": "g1"}, 10),
        ({"$or": [{"n": 2}, {"s": "g1"}]}, 23),
    ),
)
def test_the_estimate_bounds_a_filter(store, where, expected):
    assert store.store.payload_estimate_count(where) == expected


@pytest.mark.parametrize(
    "where",
    (
        {"$and": []},
        {"$or": []},
        {},
        "not a filter",
    ),
)
def test_an_unbounded_filter_has_no_estimate(store, where):
    assert store.store.payload_estimate_count(where) is None


def test_a_two_range_plan_builds_no_key_set(store):
    catalog = Catalog.from_store(store)
    engine = Engine(store, catalog)
    table = engine._table("documents")
    statement = engine._parse_cached(
        "SELECT id, n FROM documents WHERE n >= 1 AND n < 3 LIMIT 5"
    )

    def refuse(*args, **kwargs):
        raise AssertionError("the plan materialized a key set")

    store.store.payload_candidates = refuse
    store.store.payload_candidate_count = refuse
    plan = build_select_plan(
        store, statement, {}, table, 5, 0, engine.budget, engine.adapter
    )
    assert plan.estimated_candidates == 30


def test_the_estimate_is_an_upper_bound(store):
    catalog = Catalog.from_store(store)
    engine = Engine(store, catalog)
    plan = json.loads(
        engine.execute(
            "EXPLAIN SELECT id, n FROM documents WHERE n >= 1 AND n < 3"
        ).rows[0][0]
    )
    estimated = plan["estimated_candidates"]
    matched = len(
        engine.execute(
            "SELECT id, n FROM documents WHERE n >= 1 AND n < 3"
        ).rows
    )
    assert estimated >= matched
