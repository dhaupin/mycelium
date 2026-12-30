"""PostgreSQL `to_json`/`to_jsonb` (T481).

`to_json(value)` renders one value as JSON text. The value may be a scalar, a
`ROW(...)`, an array, a column, or a table alias, and `NULL` renders as JSON
`null`. The function is PostgreSQL only: MySQL and SQLite answer `42883`.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture
def engines(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "to-json.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k1", "k2"],
        [[1.0, 0.0], [0.0, 1.0]],
        [{"n": 1, "s": "a", "tag": None}, {"n": 2, "s": "b", "tag": "x"}],
    )
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    built = {
        dialect: Engine(db, catalog, dialect=dialect)
        for dialect in ("postgres", "mysql", "sqlite")
    }
    try:
        yield built
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, expected",
    [
        ("SELECT to_json(1)", "1"),
        ("SELECT to_json(1.5)", "1.5"),
        ("SELECT to_json('a')", '"a"'),
        ("SELECT to_json(TRUE)", "true"),
        ("SELECT to_json(NULL)", "null"),
        ("SELECT to_json(ARRAY[1, 2])", "[1,2]"),
        ("SELECT to_json(ROW(1, 'a'))", '{"f1":1,"f2":"a"}'),
        ("SELECT to_jsonb(ROW(1, 'a'))", '{"f1":1,"f2":"a"}'),
        ("SELECT to_json(ROW(1, ARRAY[2, 3]))", '{"f1":1,"f2":[2,3]}'),
    ],
)
def test_to_json_renders_one_value(engines, sql, expected):
    assert engines["postgres"].execute(sql).rows == ((expected,),)


def test_to_json_reads_a_column_and_a_table_row(engines):
    assert engines["postgres"].execute(
        "SELECT to_json(n) FROM t ORDER BY id"
    ).rows == (("1",), ("2",))
    assert engines["postgres"].execute(
        "SELECT to_json(t) FROM t ORDER BY id LIMIT 1"
    ).rows == (('{"id":"k1","v":null,"n":1,"s":"a","tag":null}',),)


def test_to_json_keeps_the_column_name(engines):
    result = engines["postgres"].execute("SELECT to_json(ROW(1))")
    assert [column.name for column in result.columns] == ["to_json"]


def test_to_json_takes_exactly_one_argument(engines):
    for sql in ("SELECT to_json()", "SELECT to_json(1, 2)"):
        with pytest.raises(SQLError) as error:
            engines["postgres"].execute(sql)
        assert error.value.code == "42883"


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_to_json_is_postgres_only(engines, dialect):
    with pytest.raises(SQLError) as error:
        engines[dialect].execute("SELECT to_json(1)")
    assert error.value.code == "42883"
