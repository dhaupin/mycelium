"""A multi-column subquery is a row value (T461-SQL-978HA).

`(a, b) = (SELECT x, y ...)` compares whole rows. The subquery keeps the
ordinary scalar rules: one row at most, an empty result is unknown, and the
column count must match the left operand. MySQL and SQLite stay scalar-only, so
`Dialect.row_subquery` gates the shape.

The same pass gives `ROW(...) IS [NOT] NULL` its PostgreSQL meaning, all fields
null / all fields non-null, and keeps duplicate field names in `row_to_json`.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "rows.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k1", "k2"],
        [[1.0, 0.0], [0.0, 1.0]],
        [{"n": 1, "t": "a"}, {"n": 2, "t": "b"}],
    )
    db.flush()
    engine = Engine(
        db,
        Catalog.from_store(db, table="t", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


def _rows(engine, sql):
    return engine.execute(sql).rows


def _error(engine, sql):
    with pytest.raises(SQLError) as caught:
        engine.execute(sql)
    return caught.value


@pytest.mark.parametrize(
    "sql, expected",
    [
        ("SELECT (SELECT 1, 2)", "(1,2)"),
        ("SELECT (SELECT 1, NULL)", "(1,)"),
        ("SELECT (SELECT 'a', 'b c')", "(a,b c)"),
    ],
)
def test_a_multi_column_subquery_answers_a_row_value(tmp_path, sql, expected):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, sql) == ((expected,),)
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, expected",
    [
        ("SELECT (1, 2) = (SELECT 1, 2)", True),
        ("SELECT (1, 2) = (SELECT 1, 3)", False),
        ("SELECT (1, 2) < (SELECT 1, 3)", True),
        ("SELECT (2, 0) >= (SELECT 1, 9)", True),
        ("SELECT (1, 2) IS DISTINCT FROM (SELECT 1, 3)", True),
        ("SELECT (1, 2) IS DISTINCT FROM (SELECT 1, 2)", False),
    ],
)
def test_row_comparison_against_a_subquery(tmp_path, sql, expected):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, sql)[0][0] is expected
    finally:
        db.close()


def test_a_null_field_makes_the_comparison_unknown(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT (1, NULL) = (SELECT 1, NULL)") == ((None,),)
        assert _rows(engine, "SELECT (1, 2) = (SELECT 1, NULL)") == ((None,),)
    finally:
        db.close()


def test_an_empty_subquery_compares_as_unknown(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT (1, 2) = (SELECT 1, 2 WHERE false)") == (
            (None,),
        )
    finally:
        db.close()


def test_a_multi_row_subquery_is_21000(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "SELECT (1, 2) = (SELECT 1, 2 UNION ALL SELECT 3, 4)")
        assert error.code == "21000"
    finally:
        db.close()


def test_column_counts_must_match(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _error(engine, "SELECT (1, 2) = (SELECT 1, 2, 3)").code == "42601"
        # PostgreSQL answers 42601 "subquery has too few columns" here; the
        # engine cannot see the expected width at the subquery, so it keeps
        # the row/non-row mismatch.
        assert _error(engine, "SELECT (1, 2) = (SELECT 1)").code == "42804"
    finally:
        db.close()


def test_a_row_subquery_reads_the_outer_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "SELECT id FROM t WHERE (n, t) = (SELECT n, t FROM t WHERE id = 'k1')",
        ) == (("k1",),)
        assert _rows(
            engine,
            "SELECT n FROM t WHERE (n, t) = (SELECT max(n), 'b' FROM t)",
        ) == ((2,),)
    finally:
        db.close()


def test_a_row_subquery_cannot_act_as_a_boolean(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _error(engine, "SELECT 1 WHERE (SELECT 1, 2)").code == "42804"
    finally:
        db.close()


def test_arithmetic_on_a_row_subquery_is_42883(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _error(engine, "SELECT (SELECT 1, 2) + 1").code == "42883"
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, expected",
    [
        ("SELECT ROW(NULL, NULL) IS NULL", True),
        ("SELECT ROW(1, NULL) IS NULL", False),
        ("SELECT ROW(1, 2) IS NOT NULL", True),
        ("SELECT ROW(1, NULL) IS NOT NULL", False),
        ("SELECT ROW(NULL, NULL) IS NOT NULL", False),
        ("SELECT (SELECT NULL, NULL) IS NULL", True),
        ("SELECT (SELECT 1, 2) IS NOT NULL", True),
    ],
)
def test_row_is_null_is_all_fields(tmp_path, sql, expected):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, sql)[0][0] is expected
    finally:
        db.close()


def test_row_to_json_keeps_duplicate_field_names(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT ROW_TO_JSON((SELECT 1, 2))") == (
            ('{"?column?":1,"?column?":2}',),
        )
        assert _rows(engine, "SELECT ROW_TO_JSON(ROW(1, 'a'))") == (
            ('{"f1":1,"f2":"a"}',),
        )
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, expected",
    [
        ("SELECT (1, 2) = ANY (SELECT 1, 2)", True),
        ("SELECT (1, 2) = ANY (SELECT 1, 3 UNION ALL SELECT 1, 2)", True),
        ("SELECT (1, 2) <> ALL (SELECT 1, 3 UNION ALL SELECT 1, 4)", True),
        ("SELECT (1, 2) = ANY (SELECT 1, 3)", False),
        ("SELECT (1, 2) = ANY (SELECT 1, 2 WHERE false)", False),
        ("SELECT (1, 2) = ALL (SELECT 1, 2 WHERE false)", True),
    ],
)
def test_any_all_over_a_row_subquery(tmp_path, sql, expected):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, sql)[0][0] is expected
    finally:
        db.close()


def test_any_all_row_subquery_checks_arity(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _error(engine, "SELECT (1, 2) = ANY (SELECT n FROM t)").code == "42601"
        assert (
            _error(engine, "SELECT 1 = ANY (SELECT n, t FROM t)").code == "42601"
        )
        assert (
            _error(engine, "SELECT (1, 2) = ANY (SELECT n, t, n FROM t)").code
            == "42601"
        )
    finally:
        db.close()


def test_any_all_over_a_row_subquery_is_correlated(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "SELECT id FROM t WHERE (n, t) = ANY ("
            "SELECT n, t FROM t WHERE n <= t.n)",
        ) == (("k1",), ("k2",))
    finally:
        db.close()


def test_a_row_value_cannot_be_stored(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(
            engine,
            "INSERT INTO t (id, n, t) VALUES ('k9', (SELECT 1, 2), 'z')",
        )
        assert error.code == "42804"
        assert _rows(engine, "SELECT count(*) FROM t") == ((2,),)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_other_dialects_keep_the_scalar_subquery(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect=dialect)
    try:
        assert _error(engine, "SELECT (SELECT 1, 2)").code == "42601"
        assert _error(engine, "SELECT (1, 2) = ANY (SELECT 1, 2)").code == "42601"
    finally:
        db.close()


def test_a_single_column_subquery_stays_scalar(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT (SELECT 1)") == ((1,),)
        assert _rows(engine, "SELECT 1 = ANY (SELECT n FROM t)") == ((True,),)
    finally:
        db.close()


def test_pg_typeof_reports_a_record(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT pg_typeof(ROW(1, 2))") == (("record",),)
        assert _rows(engine, "SELECT pg_typeof((SELECT 1, 2))") == (("record",),)
    finally:
        db.close()

