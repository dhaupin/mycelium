"""Plain literal-prefix ``LIKE`` queries served from the payload index.

The payload index keeps a sorted string list per field. A case-sensitive
``LIKE 'literal%'`` is the exact half-open range ``literal <= s < next``,
so count uses bisect slice sizes and scans read only the rows they return.
Every shortcut answer is compared with the normal scan path.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

VALUES = (
    "name1",
    "name10",
    "name19",
    "name1x",
    "name1~",
    "name1_",
    "name1%",
    "name1\\tail",
    "name2",
    "name0",
    "name20",
    "Name1",
    "name",
    "",
    "",
)


def build(path, *, index=True, extra_payloads=()):
    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    payloads = [{"s": value, "n": number} for number, value in enumerate(VALUES)]
    payloads.append({"n": 100})
    payloads.append({"s": None, "n": 101})
    payloads.extend(extra_payloads)
    keys = [f"k{number:03d}" for number in range(len(payloads))]
    vectors = [[0.0, 0.0]] * len(payloads)
    db.put_many(keys, vectors, payloads)
    if index:
        db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector=None)
    return db, catalog


def answer(db, catalog, dialect, sql, params=None):
    engine = Engine(db, catalog, dialect=dialect)
    result = engine.execute(sql, params) if params is not None else engine.execute(sql)
    return [tuple(row) for row in result.rows], engine


def scan_answer(db, catalog, dialect, sql, params=None):
    engine = Engine(db, catalog, dialect=dialect)
    engine._like_prefix_filter = lambda *args, **kwargs: None
    result = engine.execute(sql, params) if params is not None else engine.execute(sql)
    return [tuple(row) for row in result.rows]


SAFE_STATEMENTS = (
    "SELECT count(*) FROM t WHERE s LIKE 'name1%'",
    "SELECT count(*) FROM t WHERE s LIKE 'name%'",
    "SELECT count(*) FROM t WHERE s LIKE 'name'",
    "SELECT count(*) FROM t WHERE s LIKE ''",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' ORDER BY s LIMIT 3 OFFSET 2",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' ORDER BY s DESC LIMIT 2 OFFSET 1",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' ORDER BY s, id LIMIT 3 OFFSET 2",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3 OFFSET 2",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' ORDER BY id LIMIT 3",
    "SELECT count(*) FROM t WHERE s LIKE 'name1%' AND n >= 3",
    "SELECT id, s FROM t WHERE s LIKE 'name1%' AND n >= 3 ORDER BY id",
    "SELECT count(*) FROM t WHERE s LIKE 'name1%' OR s = 'name2'",
)


@pytest.mark.parametrize("sql", SAFE_STATEMENTS)
def test_like_prefix_queries_match_the_scan_path(tmp_path, sql):
    db, catalog = build(tmp_path / "safe.npz")
    try:
        expected = scan_answer(db, catalog, "postgres", sql)
        rows, engine = answer(db, catalog, "postgres", sql)
    finally:
        db.close()
    assert rows == expected
    assert engine._last_plan["where_pushdown"] is True
    assert engine._last_plan["fallback"] is None
    assert engine._last_plan["where"] is not None


def test_like_prefix_parameter_pattern_is_pushed(tmp_path):
    db, catalog = build(tmp_path / "param.npz")
    sql = "SELECT count(*) FROM t WHERE s LIKE $1"
    params = ["name1%"]
    try:
        expected = scan_answer(db, catalog, "postgres", sql, params)
        rows, engine = answer(db, catalog, "postgres", sql, params)
    finally:
        db.close()
    assert rows == expected
    assert engine._last_plan["where"] == {
        "s": {"$gte": "name1", "$lt": "name2"}
    }


def test_like_prefix_count_uses_the_index_without_keys_or_rows(
    tmp_path, monkeypatch
):
    db, catalog = build(tmp_path / "count-index.npz")
    try:
        expected = scan_answer(
            db,
            catalog,
            "postgres",
            "SELECT count(*) FROM t WHERE s LIKE 'name1%'",
        )
        store = db.store

        def fail(*args, **kwargs):
            raise AssertionError("count materialized a key set or read a row")

        monkeypatch.setattr(store, "payload_plan", fail)
        monkeypatch.setattr(store, "payload_candidates", fail)
        monkeypatch.setattr(store, "_payload_ref", fail)
        monkeypatch.setattr(store, "_iter_payload_refs", fail)
        rows, engine = answer(
            db,
            catalog,
            "postgres",
            "SELECT count(*) FROM t WHERE s LIKE 'name1%'",
        )
    finally:
        db.close()
    assert rows == expected
    assert rows == [(8,)]
    assert engine._last_plan["where"] == {
        "s": {"$gte": "name1", "$lt": "name2"}
    }


def test_like_prefix_ordered_page_reads_only_the_page(tmp_path):
    db, catalog = build(tmp_path / "like-page.npz")
    sql = (
        "SELECT id, s FROM t WHERE s LIKE 'name1%' "
        "ORDER BY s LIMIT 3 OFFSET 2"
    )
    try:
        expected = scan_answer(db, catalog, "postgres", sql)
        engine = Engine(db, catalog, dialect="postgres")
        reads = []
        original = db._get_many_refs

        def traced(keys):
            batch = list(keys)
            reads.append(batch)
            return original(batch)

        db._get_many_refs = traced
        rows = [tuple(row) for row in engine.execute(sql).rows]
    finally:
        db.close()
    assert rows == expected
    assert len(reads) == 1
    assert reads[0] == [row[0] for row in rows]


def test_like_prefix_unordered_page_reads_at_most_one_lookahead(tmp_path):
    db, catalog = build(tmp_path / "like-scan-page.npz")
    sql = "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3"
    try:
        expected = scan_answer(db, catalog, "postgres", sql)
        engine = Engine(db, catalog, dialect="postgres")
        reads = []
        original = db.store._payload_ref

        def traced(key):
            reads.append(key)
            return original(key)

        db.store._payload_ref = traced
        rows = [tuple(row) for row in engine.execute(sql).rows]
    finally:
        db.close()
    assert rows == expected
    assert reads
    assert len(reads) <= 4


def _build_wide(path, count=200):
    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:04d}" for number in range(count)]
    payloads = [
        {"s": f"name{number % 50}", "n": number} for number in range(count)
    ]
    db.put_many(keys, [[0.0, 0.0]] * count, payloads)
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector=None)
    return db, catalog, keys, payloads


def test_wide_like_scan_page_skips_the_candidate_set(tmp_path, monkeypatch):
    db, catalog, keys, payloads = _build_wide(tmp_path / "wide-like.npz")
    try:
        sql = "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3"
        offset_sql = "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3 OFFSET 2"
        expected = scan_answer(db, catalog, "postgres", sql)
        expected_offset = scan_answer(db, catalog, "postgres", offset_sql)

        def fail(*args, **kwargs):
            raise AssertionError("wide LIKE scan page built a candidate set")

        monkeypatch.setattr(db.store, "payload_candidates", fail)
        rows, engine = answer(db, catalog, "postgres", sql)
        offset_rows, _ = answer(db, catalog, "postgres", offset_sql)
        where = {"s": {"$gte": "name1", "$lt": "name2"}}
        expected_keys = [
            key
            for key, payload in zip(keys, payloads)
            if payload["s"].startswith("name1")
        ]
        page = db.scan(where=where, limit=3)
        reverse = db.scan(where=where, limit=3, reverse=True)
    finally:
        db.close()
    assert rows == expected
    assert offset_rows == expected_offset
    assert engine._last_plan["where"] == where
    assert [item.key for item in page.items] == expected_keys[:3]
    assert page.has_more is True
    assert [item.key for item in reverse.items] == expected_keys[::-1][:3]
    assert reverse.has_more is True


FALLBACK_STATEMENTS = (
    ("postgres", "SELECT count(*) FROM t WHERE s LIKE '%name'"),
    ("postgres", "SELECT id, s FROM t WHERE s LIKE 'name_%' ORDER BY id"),
    ("postgres", "SELECT count(*) FROM t WHERE s LIKE 'name1%x'"),
    ("postgres", "SELECT count(*) FROM t WHERE s LIKE '%'"),
    ("postgres", r"SELECT count(*) FROM t WHERE s LIKE 'name1\%'"),
    ("postgres", r"SELECT count(*) FROM t WHERE s LIKE 'name1!%' ESCAPE '!'"),
    ("postgres", "SELECT count(*) FROM t WHERE s ILIKE 'name1%'"),
    ("postgres", "SELECT count(*) FROM t WHERE s NOT LIKE 'name1%'"),
    ("mysql", "SELECT count(*) FROM t WHERE s LIKE 'name1%'"),
    ("sqlite", "SELECT id, s FROM t WHERE s LIKE 'name1%' ORDER BY id"),
)


@pytest.mark.parametrize("dialect, sql", FALLBACK_STATEMENTS)
def test_like_fallbacks_match_the_scan_path(tmp_path, dialect, sql):
    db, catalog = build(tmp_path / f"fallback-{dialect}.npz")
    try:
        expected = scan_answer(db, catalog, dialect, sql)
        rows, engine = answer(db, catalog, dialect, sql)
    finally:
        db.close()
    assert rows == expected
    assert engine._last_plan["where"] is None
    assert engine._last_plan["fallback"] == "where_not_pushable"


def test_unindexed_store_keeps_the_scan(tmp_path):
    db, catalog = build(tmp_path / "unindexed.npz", index=False)
    sql = "SELECT count(*) FROM t WHERE s LIKE 'name1%'"
    try:
        expected = scan_answer(db, catalog, "postgres", sql)
        rows, engine = answer(db, catalog, "postgres", sql)
        index = db.store._payload_index
    finally:
        db.close()
    assert rows == expected
    assert engine._last_plan["where"] is None
    assert index is None


def test_prefixed_store_keeps_the_scan(tmp_path):
    prefixed = MyceliumDB.open(
        tmp_path / "prefixed.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        setup = Engine(
            prefixed,
            Catalog.from_store(prefixed, table="docs", key="id", vector=None),
        )
        setup.execute(
            "CREATE TABLE alpha (id TEXT PRIMARY KEY, s TEXT, n INTEGER)"
        )
        setup.execute(
            "INSERT INTO alpha (id, s, n) VALUES ('a1', 'name1', 1)"
        )
        setup.execute(
            "INSERT INTO alpha (id, s, n) VALUES ('a2', 'name10', 2)"
        )
        prefixed.build_payload_index()
        sql = "SELECT count(*) FROM alpha WHERE s LIKE 'name1%'"
        catalog = Catalog.from_store(prefixed, table="docs", key="id", vector=None)
        expected = scan_answer(prefixed, catalog, "postgres", sql)
        rows, engine = answer(prefixed, catalog, "postgres", sql)
    finally:
        prefixed.close()
    assert rows == expected == [(2,)]
    assert engine._last_plan["where"] is None


def test_mixed_key_store_keeps_the_scan(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "mixed.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put_many(
            ["plain1", "alpha\x1fone"],
            [[0.0, 0.0]] * 2,
            [{"s": "name1"}, {"s": "name1x"}],
        )
        db.build_payload_index()
        catalog = Catalog.from_store(db, table="docs", key="id", vector=None)
        sql = "SELECT count(*) FROM docs WHERE s LIKE 'name1%'"
        expected = scan_answer(db, catalog, "postgres", sql)
        rows, engine = answer(db, catalog, "postgres", sql)
    finally:
        db.close()
    assert rows == expected == [(1,)]
    assert engine._last_plan["where"] is None


def test_transaction_overlay_keeps_the_scan_and_sees_staged_rows(tmp_path):
    db, catalog = build(tmp_path / "txn.npz")
    try:
        transaction = db.transaction()
        try:
            transaction.put(
                "k999", [0.0, 0.0], {"s": "name1z", "n": 999}
            )
            sql = "SELECT id FROM t WHERE s LIKE 'name1%' ORDER BY id"
            expected = scan_answer(transaction, catalog, "postgres", sql)
            rows, engine = answer(transaction, catalog, "postgres", sql)
        finally:
            transaction.rollback()
    finally:
        db.close()
    assert rows == expected
    assert [row[0] for row in rows][-1] == "k999"
    assert engine._last_plan["where"] is None


def test_mixed_payload_kinds_keep_the_scan(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "kinds.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put_many(
            ["k001", "k002", "k003"],
            [[0.0, 0.0]] * 3,
            [{"s": "name1"}, {"s": 101}, {"s": "name10"}],
        )
        db.build_payload_index()
        catalog = Catalog.from_store(db, table="t", key="id", vector=None)
        sql = "SELECT id FROM t WHERE s LIKE '1%' ORDER BY id"
        expected = scan_answer(db, catalog, "postgres", sql)
        rows, engine = answer(db, catalog, "postgres", sql)
    finally:
        db.close()
    assert rows == expected
    assert engine._last_plan["where"] is None
