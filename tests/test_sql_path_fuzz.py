"""Fast SQL paths must answer what the row path answers (T293-SQL)."""

import random

import pytest

from experiments import sql_path_fuzz
from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError, parse
from mycelium_ext.adapters.sql.planner import to_json_filter

DIALECTS = ("postgres", "mysql", "sqlite")


@pytest.mark.parametrize("dialect", DIALECTS)
def test_fast_paths_match_the_row_path(dialect):
    for seed in (1, 2, 3):
        report = sql_path_fuzz.run_seed(seed, 300, 60, (dialect,))
        assert report["failures"] == [], report["failures"]


@pytest.fixture()
def nullable(tmp_path):
    """One row with a null value, one that never carried the field, one value."""
    db = MyceliumDB.open(
        tmp_path / "nullable.npz", dim=2, compact=False, auto_flush=False
    )
    db.put_many(
        ["k0", "k1", "k2"],
        [[1.0, 0.0] for _ in range(3)],
        [{"s": None}, {"other": 1}, {"s": "a"}],
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="t", key="id", vector="v"),
        dialect="postgres",
    )
    try:
        yield db, engine
    finally:
        db.close()


@pytest.mark.parametrize(
    "predicate, rows, counted",
    [
        ("s IS NULL", ["k0", "k1"], 2),
        ("s IS NOT NULL", ["k2"], 1),
        ("s = NULL", [], 0),
        ("s <> NULL", [], 0),
        ("s <> 'a'", [], 0),
        ("s <> 'zz'", ["k2"], 1),
        ("s IN ('a', NULL)", ["k2"], 1),
        ("s NOT IN ('a')", [], 0),
        ("s NOT IN ('a', NULL)", [], 0),
        ("s IS NULL OR s IS NOT NULL", ["k0", "k1", "k2"], 3),
    ],
)
def test_null_semantics(nullable, predicate, rows, counted):
    _db, engine = nullable
    page = engine.execute(f"SELECT id FROM t WHERE {predicate} ORDER BY id").rows
    assert [row[0] for row in page] == rows
    count = engine.execute(f"SELECT count(*) FROM t WHERE {predicate}").rows
    assert count[0][0] == counted


def test_absent_field_is_null_in_a_key_range(nullable):
    _db, engine = nullable
    rows = engine.execute(
        "SELECT id FROM t WHERE id >= 'k0' AND s IS NULL ORDER BY id"
    ).rows
    assert [row[0] for row in rows] == ["k0", "k1"]


@pytest.mark.parametrize(
    "where, expected",
    [
        ("s = 'a'", {"s": "a"}),
        ("s <> 'a'", {"$and": [{"s": {"$ne": None}}, {"s": {"$ne": "a"}}]}),
        ("s = NULL", None),
        ("s <> NULL", None),
        ("s IN ('a', NULL)", {"s": {"$in": ["a"]}}),
        ("s IN ()", {"s": {"$in": []}}),
        ("s IS NULL", {"$or": [{"s": None}, {"s": {"$exists": False}}]}),
        ("s IS NOT NULL", {"s": {"$ne": None}}),
        ("s NOT IN ('a')", None),
    ],
)
def test_pushed_filter_is_exact(nullable, where, expected):
    db, _engine = nullable
    table = Catalog.from_store(db, table="t", key="id", vector="v").table("t")
    statement = parse(f"SELECT * FROM t WHERE {where}")
    assert to_json_filter(statement.where, table, None) == expected


EDGE_STATEMENTS = [
    "SELECT 1/0",
    "SELECT 1%0",
    "SELECT sum(n) FROM t WHERE n > 1000000",
    "SELECT avg(n), min(n), max(n) FROM t WHERE n > 1000000",
    "SELECT 9223372036854775807 + 1",
    "SELECT 1e308 * 10",
    "SELECT id FROM t LIMIT 0",
    "SELECT id FROM t LIMIT -1",
    "SELECT id FROM t LIMIT 1 OFFSET -1",
    "SELECT id FROM t LIMIT 99999999999999999999",
    "SELECT id FROM t LIMIT 1.5",
    "SELECT id FROM t LIMIT NULL",
    "SELECT id FROM t WHERE s IN ()",
    "SELECT id FROM t WHERE s IN (NULL)",
    "SELECT id FROM t WHERE n BETWEEN 5 AND 1",
    "SELECT n, count(*) FROM t GROUP BY n HAVING count(*) > 0",
    "SELECT n FROM t GROUP BY 3",
    "SELECT id, ntile(0) OVER (ORDER BY id) FROM t",
    "SELECT substr('abc', 0, 2)",
    "SELECT substr('abc', 2, -1)",
    "SELECT repeat('ab', -1)",
    "SELECT CAST('abc' AS INTEGER)",
    "SELECT CAST(1e400 AS INTEGER)",
    "SELECT json_extract('not json', '$.a')",
    "SELECT json_extract('{\"a\":1}', '$[')",
    "SELECT id FROM t ORDER BY missing_column",
    "SELECT (SELECT n FROM t) FROM t",
    "SELECT",
    "SELECT * FROM",
    "SELECT * FROM missing_table",
    "SELECT id FROM t WHERE",
    "INSERT INTO t (id) VALUES ('x')",
    "DELETE FROM t WHERE",
    "SELECT * FROM t; DROP TABLE t",
    "SELECT /* unterminated",
    "SELECT 'unterminated",
    "SELECT id FROM t WHERE id = 'k0' AND",
    "SELECT (" * 120 + "1" + ")" * 120,
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) "
    "SELECT count(*) FROM r",
]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_edge_statements_never_escape(nullable, dialect):
    db, _engine = nullable
    engine = Engine(
        db,
        Catalog.from_store(db, table="t", key="id", vector="v"),
        dialect=dialect,
    )
    for sql in EDGE_STATEMENTS:
        try:
            engine.execute(sql)
        except (SQLError, SQLSyntaxError):
            continue
        except BaseException as error:  # noqa: BLE001 - escaping errors are the point
            raise AssertionError(f"{sql!r} raised {type(error).__name__}: {error}")


def test_the_fuzz_covers_writes():
    """A read-only generator would leave the write shortcuts untested."""
    rng = random.Random(7)
    statements = [sql_path_fuzz.make_statement(rng) for _ in range(400)]
    assert any(sql.startswith("DELETE") for sql in statements)
    assert any(sql.startswith("UPDATE") for sql in statements)

def test_the_fuzz_sees_a_write_change_the_store():
    """A write must reach the store the harness reads, or nothing is compared."""
    db, engine = sql_path_fuzz.build(1, 40, "postgres")
    table = engine.catalog.table("t")
    column = next(
        item.name for item in table.columns if item.name not in ("id", "v")
    )
    try:
        before = sql_path_fuzz.store_state(db)
        engine.execute(f"DELETE FROM t WHERE {column} IS NOT NULL")
        after = sql_path_fuzz.store_state(db)
        assert len(after) < len(before)
    finally:
        db.close()
