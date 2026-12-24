"""A plain SELECT's shape is computed once, and the answer is the same either way.

Two static walks (`_needs_qualified`, `_needed_columns`) ran on every SELECT and
were 38% of a 20-key IN select. Both are pure functions of an immutable
statement and the table it reads, and the parse cache hands back the SAME
statement object for repeated SQL, so `_select_shape` remembers the pair.

The legs pin three things: the memoised answer equals the uncached walk on every
shape that matters, a statement that changes shape is not served a stale answer,
and the memo is actually used (a second call returns the stored tuple).
"""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

DDL = (
    "CREATE TABLE IF NOT EXISTS kv ("
    "key VARCHAR(255) PRIMARY KEY, value TEXT NOT NULL, n INT)"
)

SHAPES = [
    "SELECT key FROM kv",
    "SELECT key, value FROM kv WHERE key = $1",
    "SELECT key, value FROM kv WHERE key IN ($1,$2)",
    "SELECT value FROM kv ORDER BY key",
    "SELECT count(*) FROM kv",
    "SELECT kv.key FROM kv",
    "SELECT key, (SELECT count(*) FROM kv) FROM kv",
]


def _engine(tmp_path, name="shape.myc"):
    db = MyceliumDB.open(
        tmp_path / name, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    catalog = Catalog.from_store(db, table="kv", key="key", vector=None)
    return db, Engine(db, catalog, dialect="postgres")


@pytest.fixture()
def engine(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(DDL)
    for i in range(5):
        engine.execute(
            "INSERT INTO kv (key, value, n) VALUES ($1,$2,$3)", ["k%d" % i, "v%d" % i, i]
        )
    yield engine
    db.close()


@pytest.mark.parametrize("sql", SHAPES)
def test_memoised_shape_matches_the_uncached_walk(engine, sql):
    table = engine._table("kv")
    statement = engine._parse_cached(sql)
    qualify, needed = engine._select_shape(statement, table)

    assert qualify is engine._needs_qualified(statement)
    expected = None if qualify else engine._needed_columns(statement, table)
    assert needed == (None if expected is None else frozenset(expected))


@pytest.mark.parametrize("sql", SHAPES)
def test_the_answer_does_not_change_the_rows(engine, sql):
    params = ["k1", "k2"] if "$2" in sql else (["k1"] if "$1" in sql else [])
    first = engine.execute(sql, params)
    for _ in range(3):
        again = engine.execute(sql, params)
        assert again.rows == first.rows


def test_the_memo_is_used_and_keyed_by_table(engine):
    sql = "SELECT key, value FROM kv WHERE key = $1"
    statement = engine._parse_cached(sql)
    table = engine._table("kv")

    engine._select_shape(statement, table)
    assert engine._plan_memo, "the first call must record the shape"
    cached = engine._select_shape(statement, table)
    assert cached is engine._select_shape(statement, table), "a hit returns the stored tuple"

    # A DIFFERENT table for the same statement must not read the first table's
    # answer -- the key carries both identities.
    other = engine.catalog.table("other") if _has_table(engine, "other") else None
    if other is None:
        engine.execute("CREATE TABLE other (key VARCHAR(255) PRIMARY KEY, value TEXT)")
        other = engine._table("other")
    shape = engine._select_shape(statement, other)
    assert shape == (engine._needs_qualified(statement), frozenset({"key", "value"}))


def test_a_statement_that_changes_shape_is_not_served_a_stale_answer(tmp_path):
    db, engine = _engine(tmp_path, "stale.myc")
    try:
        engine.execute(DDL)
        engine.execute("INSERT INTO kv (key, value, n) VALUES ($1,$2,$3)", ["k0", "v0", 0])
        narrow = engine.execute("SELECT key FROM kv WHERE key = $1", ["k0"])
        wide = engine.execute("SELECT key, value, n FROM kv WHERE key = $1", ["k0"])
        assert [tuple(row) for row in narrow.rows] == [("k0",)]
        assert [tuple(row) for row in wide.rows] == [("k0", "v0", 0)]
    finally:
        db.close()


def test_ddl_clears_the_memo(tmp_path):
    db, engine = _engine(tmp_path, "ddl.myc")
    try:
        engine.execute(DDL)
        engine.execute("INSERT INTO kv (key, value, n) VALUES ($1,$2,$3)", ["k0", "v0", 0])
        engine.execute("SELECT key, value FROM kv WHERE key = $1", ["k0"])
        assert engine._point_plan_memo
        engine.execute("SELECT key, value FROM kv WHERE n = $1", [0])
        assert engine._plan_memo
        engine.execute("ALTER TABLE kv ADD COLUMN extra TEXT")
        assert not engine._plan_memo, "a table's shape changed, so the memo must go"
        assert not engine._point_plan_memo, "a point plan is stale once a column moves"
        rows = engine.execute("SELECT key, extra FROM kv WHERE key = $1", ["k0"]).rows
        assert [tuple(row) for row in rows] == [("k0", None)]
    finally:
        db.close()


def _has_table(engine, name):
    try:
        engine.catalog.table(name)
    except Exception:  # noqa: BLE001 -- absence is the answer
        return False
    return True
