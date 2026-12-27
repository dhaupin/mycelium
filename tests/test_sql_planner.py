import json

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import parse
from mycelium_ext.adapters.sql.planner import (
    build_select_plan,
    to_json_filter_parts,
)


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "planner.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    db.put("d", [0.8, 0.6, 0, 0], {"tenant": "t1", "title": "delta", "price": 40})
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    try:
        yield Engine(db, catalog)
    finally:
        db.close()


def explain(engine, sql, params=None):
    result = engine.execute(sql, params)
    assert result.tag == "EXPLAIN"
    return json.loads(result.rows[0][0])


def test_explain_reports_vector_plan_without_executing(engine):
    plan = explain(
        engine,
        "EXPLAIN SELECT id FROM documents WHERE tenant = 't1' "
        "ORDER BY embedding <-> $1 LIMIT 2",
        [[1, 0, 0, 0]],
    )
    assert plan["strategy"] == "vector_search"
    assert plan["where"] == {"tenant": "t1"}
    assert plan["where_pushdown"] is True
    assert plan["k"] == 2
    assert plan["estimated_candidates"] == 3
    assert plan["execution"] is None
    assert engine._last_explain is None


def test_explain_analyze_reports_execution_and_search_stats(engine):
    plan = explain(
        engine,
        "EXPLAIN ANALYZE SELECT id FROM documents WHERE tenant = 't1' "
        "ORDER BY embedding <-> $1 LIMIT 2",
        [[1, 0, 0, 0]],
    )
    assert plan["execution"]["rows"] == 2
    assert plan["execution"]["tag"] == "SELECT 2"
    assert plan["execution"]["search"]["index"] == "flat"
    assert plan["execution"]["search"]["candidates"] == 3
    assert plan["execution"]["latency_ms"] >= 0


def test_filtered_vector_plan_matches_exact_order(engine):
    query = [0.7, 0.7, 0, 0]
    exact = engine.execute(
        "SELECT id FROM documents WHERE tenant = 't1' "
        "ORDER BY embedding <-> $1",
        [query],
    )
    limited = engine.execute(
        "SELECT id FROM documents WHERE tenant = 't1' "
        "ORDER BY embedding <-> $1 LIMIT 2",
        [query],
    )
    assert limited.rows == exact.rows[:2]
    assert limited.tag == "SELECT 2"


def test_explain_counts_compound_filter_without_materializing_candidates(
    engine, monkeypatch
):
    store = engine.db.store

    def fail(where):
        raise AssertionError("payload_candidates materialized a key set")

    monkeypatch.setattr(store, "payload_candidates", fail)
    plan = explain(
        engine,
        "EXPLAIN SELECT id FROM documents WHERE tenant <> 't1' LIMIT 2",
    )
    assert plan["strategy"] == "scan"
    assert plan["where_pushdown"] is True
    assert plan["estimated_candidates"] == 1
    rows = engine.execute(
        "SELECT id FROM documents WHERE tenant <> 't1' LIMIT 2"
    ).rows
    assert [row[0] for row in rows] == ["c"]


def test_string_parameter_is_coerced_for_filter_pushdown(engine):
    plan = explain(
        engine,
        "EXPLAIN SELECT id FROM documents WHERE price >= $1 "
        "ORDER BY embedding <-> $2 LIMIT 2",
        ["15", [1, 0, 0, 0]],
    )
    assert plan["where"] == {"price": {"$gte": 15}}
    result = engine.execute(
        "SELECT id FROM documents WHERE price >= $1 "
        "ORDER BY embedding <-> $2 LIMIT 2",
        ["15", [1, 0, 0, 0]],
    )
    assert [row[0] for row in result.rows] == ["d", "b"]


def test_unsupported_predicate_falls_back_to_scan(engine):
    plan = explain(
        engine,
        "EXPLAIN SELECT id FROM documents WHERE title LIKE 'b%' "
        "ORDER BY embedding <-> $1 LIMIT 1",
        [[1, 0, 0, 0]],
    )
    assert plan["strategy"] == "scan"
    assert plan["fallback"] == "where_not_pushable"
    result = engine.execute(
        "SELECT id FROM documents WHERE title LIKE 'b%' "
        "ORDER BY embedding <-> $1 LIMIT 1",
        [[1, 0, 0, 0]],
    )
    assert result.rows == (("b",),)


def test_cosine_and_missing_limit_fall_back_to_scan(engine):
    cosine = explain(
        engine,
        "EXPLAIN SELECT id FROM documents "
        "ORDER BY vector_distance(embedding, $1, 'cosine') LIMIT 1",
        [[1, 0, 0, 0]],
    )
    assert cosine["strategy"] == "scan"
    assert cosine["fallback"] == "metric_not_indexed"
    no_limit = explain(
        engine,
        "EXPLAIN SELECT id FROM documents ORDER BY embedding <-> $1",
        [[1, 0, 0, 0]],
    )
    assert no_limit["strategy"] == "scan"
    assert no_limit["fallback"] == "no_limit"


def test_scan_plan_pushes_supported_filter(engine):
    plan = explain(
        engine, "EXPLAIN SELECT id FROM documents WHERE tenant = 't1' LIMIT 2"
    )
    assert plan["strategy"] == "scan"
    assert plan["where"] == {"tenant": "t1"}
    assert plan["where_pushdown"] is True
    assert engine.execute(
        "SELECT id FROM documents WHERE tenant = 't1' LIMIT 2"
    ).tag == "SELECT 2"


def test_explain_options(engine):
    plan = explain(
        engine,
        "EXPLAIN (ANALYZE, VERBOSE, FORMAT JSON) "
        "SELECT id FROM documents LIMIT 1",
    )
    assert plan["verbose"] is True
    assert plan["execution"]["rows"] == 1


def test_planner_keeps_the_dialect_keyword(engine):
    statement = parse(
        "SELECT id FROM documents WHERE price > 15 LIMIT 2", "sqlite"
    )
    table = engine.catalog.table("documents")
    plan = build_select_plan(
        engine.db, statement, [], table, 2, 0, dialect="sqlite"
    )
    assert plan.limit == 2
    assert plan.strategy == "scan"


def test_a_range_builds_the_index_it_needs(tmp_path):
    """The first range query builds the index and pushes the range.

    Before this, a range on a fresh store fell back to a row scan and the scan
    never built the index, so every later range query took the same slow path.
    """
    db = MyceliumDB.open(
        tmp_path / "range.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        engine.execute("INSERT INTO t (id, n) VALUES (1, 1)")
        engine.execute("INSERT INTO t (id, n) VALUES (2, 2)")
        engine.execute("SELECT id FROM t WHERE n > 1")
        assert engine._last_plan["where"] == {"n": {"$gt": 1}}
        assert db.payload_index_stats()["built"] is True
        assert engine.execute("SELECT id FROM t WHERE n > 1").rows == ((2,),)
    finally:
        db.close()


def test_a_query_without_a_range_does_not_build_the_index(tmp_path):
    """Only the range gate builds the index; a key lookup must not pay for it."""
    db = MyceliumDB.open(
        tmp_path / "norange.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        engine.execute("INSERT INTO t (id, n) VALUES (1, 1)")
        engine.execute("SELECT id FROM t WHERE id = 1")
        assert db.payload_index_stats()["built"] is False
        engine.execute("SELECT id FROM t ORDER BY id LIMIT 1")
        assert db.payload_index_stats()["built"] is False
    finally:
        db.close()


def test_a_mixed_column_keeps_the_exact_scan(tmp_path):
    """Text sorts above every number, so a mixed column cannot use the range."""
    db = MyceliumDB.open(
        tmp_path / "mixed.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        engine.execute("INSERT INTO t (id, n) VALUES (1, 1)")
        engine.execute("INSERT INTO t (id, n) VALUES (2, 'abc')")
        engine.execute("SELECT id FROM t WHERE n > 1")
        assert engine._last_plan["where"] is None
        assert engine.execute("SELECT id FROM t WHERE n > 1").rows == ((2,),)
    finally:
        db.close()


@pytest.fixture()
def selective_engine(tmp_path):
    """Twelve rows, three of them in one tenant, so a partial filter narrows."""
    db = MyceliumDB.open(
        tmp_path / "selective.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:02d}" for number in range(12)]
    vectors = [[1, 0, 0, 0]] * 12
    payloads = [
        {"tenant": "t1" if number % 4 == 0 else f"t{number}", "n": number}
        for number in range(12)
    ]
    db.put_many(keys, vectors, payloads)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog)
    try:
        yield engine
    finally:
        db.close()




def test_a_partial_filter_keeps_only_the_translatable_conjuncts(selective_engine):
    plan = explain(
        selective_engine,
        "EXPLAIN SELECT id FROM documents "
        "WHERE tenant = 't1' AND lower(tenant) = 't1'",
    )
    assert plan["where_pushdown"] is False
    assert plan["where"] is None
    assert plan["where_partial"] == {"tenant": "t1"}
    assert plan["fallback"] == "where_not_pushable"


def test_a_non_selective_partial_filter_is_dropped(selective_engine):
    # `n > 0` keeps eleven of twelve rows, so the candidate set costs more than
    # the plain scan and the plan keeps the old full-scan shape.
    plan = explain(
        selective_engine,
        "EXPLAIN SELECT id FROM documents WHERE n > 0 AND lower(tenant) <> ''",
    )
    assert plan["where_pushdown"] is False
    assert plan["where"] is None
    assert "where_partial" not in plan
    assert plan["fallback"] == "where_not_pushable"


def test_a_complete_predicate_carries_no_partial_filter(engine):
    plan = explain(engine, "EXPLAIN SELECT id FROM documents WHERE tenant = 't1'")
    assert plan["where"] == {"tenant": "t1"}
    assert "where_partial" not in plan
    plan = explain(
        engine, "EXPLAIN SELECT id FROM documents WHERE lower(title) = 'alpha'"
    )
    assert plan["where"] is None
    assert "where_partial" not in plan


def test_to_json_filter_parts_splits_only_top_level_ands(engine):
    table = engine.catalog.table("documents")
    statement = parse(
        "SELECT id FROM documents WHERE tenant = 't1' AND price > 10"
    )
    translated, complete = to_json_filter_parts(
        statement.where, table, {}, engine.adapter
    )
    assert translated == {"$and": [{"tenant": "t1"}, {"price": {"$gt": 10}}]}
    assert complete is True
    statement = parse(
        "SELECT id FROM documents "
        "WHERE tenant = 't1' AND (price > 10 OR lower(title) = 'alpha')"
    )
    translated, complete = to_json_filter_parts(
        statement.where, table, {}, engine.adapter
    )
    # An OR is one conjunct: it cannot be split, so only the AND keys survive.
    assert translated == {"tenant": "t1"}
    assert complete is False
    statement = parse("SELECT id FROM documents WHERE lower(title) = 'alpha'")
    assert to_json_filter_parts(statement.where, table, {}, engine.adapter) == (
        None,
        False,
    )
