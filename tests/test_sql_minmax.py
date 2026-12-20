"""``min``/``max`` answer from the key order or the payload index."""

import pytest

from mycelium import MyceliumDB
from mycelium.payload_index import EXTREME_UNKNOWN, PayloadIndex, ordered_extreme
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

DIALECTS = ("postgres", "mysql", "sqlite")

QUERIES = (
    "SELECT min(n) FROM t",
    "SELECT max(n) FROM t",
    "SELECT min(s) FROM t",
    "SELECT max(s) FROM t",
    "SELECT min(id) FROM t",
    "SELECT max(id) FROM t",
    "SELECT min(n) FROM t WHERE s = 'b'",
    "SELECT max(n) FROM t WHERE s = 'b'",
    "SELECT min(n) FROM t WHERE n > 10",
    "SELECT max(n) FROM t WHERE n <= 10",
    "SELECT min(n) FROM t WHERE n <> 3",
    "SELECT max(n) FROM t WHERE n IN (1, 2, 3)",
    "SELECT min(n) FROM t WHERE s IS NOT NULL",
    "SELECT min(n) + 1 FROM t",
    "SELECT min(n), max(n) FROM t",
)


def rows(count=50, payloads=None):
    keys = [f"k{index:03d}" for index in range(count)]
    if payloads is None:
        payloads = [
            {"n": (index * 7) % 50, "s": "abc"[index % 3]}
            for index in range(count)
        ]
    return keys, [[1.0, float(index)] for index in range(count)], payloads


def build(path, indexed, payloads=None, keys=None):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    count = len(keys) if keys is not None else (
        50 if payloads is None else len(payloads)
    )
    built_keys, vectors, built_payloads = rows(count, payloads)
    db.put_many(keys if keys is not None else built_keys, vectors, built_payloads)
    if indexed:
        db.build_payload_index()
    return db, Catalog.from_store(db, table="t", key="id", vector="v")


def answer(db, catalog, dialect, sql):
    return [tuple(row) for row in Engine(db, catalog, dialect=dialect).execute(sql).rows]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("sql", QUERIES)
def test_the_indexed_answer_matches_the_row_path(tmp_path, dialect, sql):
    fast_db, fast_catalog = build(tmp_path / "fast.npz", indexed=True)
    slow_db, slow_catalog = build(tmp_path / "slow.npz", indexed=False)
    try:
        fast = answer(fast_db, fast_catalog, dialect, sql)
        slow = answer(slow_db, slow_catalog, dialect, sql)
    finally:
        fast_db.close()
        slow_db.close()
    assert fast == slow


@pytest.mark.parametrize("dialect", DIALECTS)
def test_the_index_answers_an_unfiltered_extreme_without_rows(tmp_path, dialect):
    db, catalog = build(tmp_path / "m.npz", indexed=True)
    try:
        engine = Engine(db, catalog, dialect=dialect)
        assert answer(db, catalog, dialect, "SELECT min(n) FROM t") == [(0,)]
        assert answer(db, catalog, dialect, "SELECT max(n) FROM t") == [(49,)]
        assert answer(db, catalog, dialect, "SELECT min(s) FROM t") == [("a",)]
        assert answer(db, catalog, dialect, "SELECT max(s) FROM t") == [("c",)]
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_an_empty_table_answers_null(tmp_path, dialect):
    db, catalog = build(tmp_path / "empty.npz", indexed=True, payloads=[{"n": 1}])
    db.delete_many(["k000"])
    try:
        engine = Engine(db, catalog, dialect=dialect)
        assert answer(db, catalog, dialect, "SELECT min(n) FROM t") == [(None,)]
        assert answer(db, catalog, dialect, "SELECT max(id) FROM t") == [(None,)]
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_null_only_column_answers_null(tmp_path, dialect):
    payloads = [{"n": None, "s": "a"} for _ in range(5)]
    db, catalog = build(tmp_path / "nulls.npz", indexed=True, payloads=payloads)
    try:
        engine = Engine(db, catalog, dialect=dialect)
        assert answer(db, catalog, dialect, "SELECT min(n) FROM t") == [(None,)]
        assert answer(db, catalog, dialect, "SELECT max(n) FROM t") == [(None,)]
        assert answer(db, catalog, dialect, "SELECT min(s) FROM t") == [("a",)]
    finally:
        db.close()


def test_a_mixed_type_column_is_not_answered_by_the_index():
    index = PayloadIndex(
        ["a", "b"],
        [{"n": 1}, {"n": "2"}],
    )
    assert ordered_extreme(index, "n") is EXTREME_UNKNOWN
    assert ordered_extreme(index, "n", True) is EXTREME_UNKNOWN
    # One kind answers; an unknown field has no value at all.
    single = PayloadIndex(["a", "b"], [{"n": 3}, {"n": 1}])
    assert ordered_extreme(single, "n") == 1
    assert ordered_extreme(single, "n", True) == 3
    assert ordered_extreme(single, "missing") is EXTREME_UNKNOWN


def test_an_integer_key_extreme_is_numeric(tmp_path):
    """SQLite declared integer keys order numerically, not as text."""
    db = MyceliumDB.open(
        tmp_path / "big.npz", dim=2, compact=False, auto_flush=False,
        log=False, fsync=False,
    )
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="v")
        engine = Engine(db, catalog, dialect="sqlite")
        engine.execute(
            "CREATE TABLE big (id INTEGER PRIMARY KEY, v VECTOR, n INTEGER)"
        )
        engine.execute(
            "INSERT INTO big (id, v, n) VALUES "
            "(9, '[1,0]', 1), (10, '[1,0]', 1), (100, '[1,0]', 1), (11, '[1,0]', 1)"
        )
        assert [tuple(row) for row in engine.execute(
            "SELECT min(id) FROM big"
        ).rows] == [(9,)]
        assert [tuple(row) for row in engine.execute(
            "SELECT max(id) FROM big"
        ).rows] == [(100,)]
    finally:
        db.close()
