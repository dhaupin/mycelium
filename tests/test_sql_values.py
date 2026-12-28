"""`VALUES` as a query and as a table source (T440).

`VALUES (1, 'a'), (2, 'b')` is a query with no target list. It answers rows
directly, names its columns by dialect (`column1` in PostgreSQL and SQLite,
`column_0` in MySQL), chains set operations, and stands in for a table through
`FROM (VALUES ...) AS t(a, b)`.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.dialect import get_dialect
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="postgres", payloads=None):
    db = MyceliumDB.open(
        tmp_path / "values.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k1", "k2"],
        [[1.0, 0.0], [0.0, 1.0]],
        payloads or [{"n": 1}, {"n": 2}],
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="t", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


def _run(engine, sql):
    result = engine.execute(sql)
    return [column.name for column in result.columns], result.rows


@pytest.mark.parametrize(
    "dialect, sql, columns",
    [
        ("postgres", "VALUES (1, 'a'), (2, 'b')", ["column1", "column2"]),
        ("sqlite", "VALUES (1, 'a'), (2, 'b')", ["column1", "column2"]),
        (
            "mysql",
            "VALUES ROW(1, 'a'), ROW(2, 'b')",
            ["column_0", "column_1"],
        ),
    ],
)
def test_standalone_values_names_columns_per_dialect(
    tmp_path, dialect, sql, columns
):
    db, engine = _engine(tmp_path, dialect)
    try:
        names, rows = _run(engine, sql)
        assert names == columns
        assert rows == ((1, "a"), (2, "b"))
    finally:
        db.close()


def test_values_derived_table_with_column_aliases(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _run(
            engine,
            "SELECT t.id, t.name FROM (VALUES (1, 'a'), (2, 'b')) AS t(id, name)"
            " WHERE t.name = 'b'",
        )
        assert names == ["id", "name"]
        assert rows == ((2, "b"),)
    finally:
        db.close()


def test_values_derived_table_joins_a_real_table(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _run(
            engine,
            "SELECT v.label, t.id FROM (VALUES ('first', 'k1'), ('second', 'k2'))"
            " AS v(label, id) JOIN t ON t.id = v.id ORDER BY t.id",
        )
        assert names == ["label", "id"]
        assert rows == (("first", "k1"), ("second", "k2"))
    finally:
        db.close()


def test_values_supports_order_by_and_limit(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _run(engine, "VALUES (2), (1), (3) ORDER BY column1 DESC LIMIT 2")
        assert names == ["column1"]
        assert rows == ((3,), (2,))
    finally:
        db.close()


def test_values_orders_by_output_position(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _run(engine, "VALUES (1, 'b'), (2, 'a') ORDER BY 2")
        assert rows == ((2, "a"), (1, "b"))
        _, rows = _run(engine, "VALUES (1), (2), (3) ORDER BY 1 DESC LIMIT 2")
        assert rows == ((3,), (2,))
        _, rows = _run(engine, "VALUES (1, 2) ORDER BY 1 DESC, 2 ASC")
        assert rows == ((1, 2),)
    finally:
        db.close()


def test_values_positional_order_is_checked_against_width(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as error:
            _run(engine, "VALUES (1) ORDER BY 2")
        assert error.value.code == "42P10"
        assert "position 2 is not in select list" in str(error.value)
    finally:
        db.close()


def test_values_set_operation_orders_by_output_position(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _run(engine, "VALUES (2) UNION ALL VALUES (1) ORDER BY 1")
        assert rows == ((1,), (2,))
        _, rows = _run(
            engine, "VALUES (1) UNION ALL VALUES (2) ORDER BY 1 DESC LIMIT 1"
        )
        assert rows == ((2,),)
    finally:
        db.close()


@pytest.mark.parametrize(
    "dialect, sql, rows",
    [
        ("mysql", "VALUES ROW(2), ROW(1) ORDER BY 1 DESC", ((2,), (1,))),
        ("sqlite", "VALUES (1, 2), (3, 4) ORDER BY 2 DESC", ((3, 4), (1, 2))),
    ],
)
def test_values_ordinal_order_in_other_dialects(tmp_path, dialect, sql, rows):
    db, engine = _engine(tmp_path, dialect=dialect)
    try:
        _, got = _run(engine, sql)
        assert got == rows
    finally:
        db.close()


@pytest.mark.parametrize(
    "dialect, sql",
    [
        ("postgres", "VALUES (1) ORDER BY 2"),
        ("sqlite", "VALUES (1) ORDER BY 2"),
        ("mysql", "VALUES ROW(1) ORDER BY 2"),
    ],
)
def test_values_rejects_an_ordinal_past_the_width(tmp_path, dialect, sql):
    db, engine = _engine(tmp_path, dialect=dialect)
    try:
        with pytest.raises(SQLError) as error:
            _run(engine, sql)
        assert error.value.code == "42P10"
    finally:
        db.close()


def test_values_chains_set_operations(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _run(engine, "VALUES (1) UNION ALL VALUES (2)")
        assert rows == ((1,), (2,))
        _, rows = _run(engine, "VALUES (1) UNION VALUES (1)")
        assert rows == ((1,),)
        _, rows = _run(engine, "SELECT 3 UNION ALL VALUES (4) ORDER BY 1")
        assert rows == ((3,), (4,))
    finally:
        db.close()


def test_values_is_a_cte_body(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _run(
            engine, "WITH x AS (VALUES (1), (2)) SELECT sum(column1) FROM x"
        )
        assert names == ["sum"]
        assert rows == ((3,),)
    finally:
        db.close()


def test_values_feeds_insert_select(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "INSERT INTO t (id, v, n) SELECT column1, column2, column3"
            " FROM (VALUES ('k9', '[1, 0]', 9)) AS v"
        )
        _, rows = _run(engine, "SELECT n FROM t WHERE id = 'k9'")
        assert rows == ((9,),)
    finally:
        db.close()


def test_values_rejects_rows_of_different_width(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("VALUES (1, 2), (3)")
        assert "same length" in str(excinfo.value)
    finally:
        db.close()


def test_values_rejects_an_empty_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("VALUES ()")
        assert "at least one column" in str(excinfo.value)
    finally:
        db.close()


def test_values_rejects_too_many_alias_columns(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT * FROM (VALUES (1, 2)) AS t(a, b, c)")
        assert "columns specified" in str(excinfo.value)
    finally:
        db.close()


def test_mysql_requires_the_row_prefix(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("VALUES (1, 'a')")
        assert "ROW(...)" in str(excinfo.value)
    finally:
        db.close()


def test_explain_reports_the_values_strategy(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        (value,), = engine.execute("EXPLAIN VALUES (1, 'a'), (2, 'b')").rows
        assert '"strategy":"values"' in value
        assert '"rows":2' in value
    finally:
        db.close()


def test_values_row_spelling_is_a_dialect_field():
    assert get_dialect("postgres").values_rows == "bare"
    assert get_dialect("sqlite").values_rows == "bare"
    assert get_dialect("mysql").values_rows == "row"
    assert get_dialect("postgres").values_columns.format(1) == "column1"
    assert get_dialect("postgres").values_column_base == 1
    assert get_dialect("sqlite").values_column_base == 1
    assert get_dialect("mysql").values_columns.format(0) == "column_0"
    assert get_dialect("mysql").values_column_base == 0
