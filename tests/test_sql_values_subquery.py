"""`VALUES` as an expression subquery (T446-SQL-VM51H).

The two gaps left by T440: a scalar subquery `SELECT (VALUES (1))` and row
membership `(a, b) IN (VALUES (1, 2))`. Both reuse the query pipeline: a
`VALUES` list parses into a `SelectStatement`, so `SubqueryExpr` already knows
how to run it.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "values.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["a", "b", "c"],
        [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]],
        [{"n": 1}, {"n": 5}, {"n": 9}],
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    return db, engine


def test_a_scalar_values_subquery_answers_one_value(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute("SELECT (VALUES (1)) AS x")
        assert result.rows == ((1,),)
        assert [column.name for column in result.columns] == ["x"]
    finally:
        db.close()


def test_a_scalar_values_subquery_runs_per_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT id, (VALUES (10)) AS k FROM documents ORDER BY id"
        )
        assert result.rows == (("a", 10), ("b", 10), ("c", 10))
    finally:
        db.close()


def test_a_values_subquery_can_read_the_outer_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT id, (SELECT column1 + n FROM (VALUES (100)) AS v(column1)) AS k"
            " FROM documents ORDER BY id"
        )
        assert result.rows == (("a", 101), ("b", 105), ("c", 109))
    finally:
        db.close()


def test_more_than_one_row_is_rejected(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT (VALUES (1), (2)) AS x")
        assert excinfo.value.code == "21000"
    finally:
        db.close()


def test_row_in_values_matches_a_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT id FROM documents WHERE (id, n) IN (VALUES ('a', 1))"
        )
        assert result.rows == (("a",),)
        result = engine.execute(
            "SELECT id FROM documents WHERE (id, n) IN (VALUES ('a', 9))"
        )
        assert result.rows == ()
    finally:
        db.close()


def test_row_not_in_values(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT id FROM documents WHERE (id, n) NOT IN (VALUES ('b', 5))"
            " ORDER BY id"
        )
        assert result.rows == (("a",), ("c",))
    finally:
        db.close()


def test_a_null_member_leaves_the_answer_unknown(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT count(*) FROM documents WHERE (id, n) IN (VALUES ('a', NULL))"
        )
        assert result.rows == ((0,),)
        result = engine.execute(
            "SELECT count(*) FROM documents WHERE (id, n) IN (VALUES (NULL, 1))"
        )
        assert result.rows == ((0,),)
    finally:
        db.close()


def test_a_single_column_in_values_keeps_scalar_membership(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT id FROM documents WHERE id IN (VALUES ('a'), ('c')) ORDER BY id"
        )
        assert result.rows == (("a",), ("c",))
        result = engine.execute(
            "SELECT id FROM documents WHERE n IN (VALUES (5))"
        )
        assert result.rows == (("b",),)
    finally:
        db.close()


def test_an_empty_values_list_answers_false(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT count(*) FROM documents WHERE id IN (SELECT column1 FROM"
            " (VALUES ('a')) AS v(column1) WHERE 1 = 0)"
        )
        assert result.rows == ((0,),)
    finally:
        db.close()


def test_a_row_arity_mismatch_matches_postgres(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT count(*) FROM documents WHERE (id, n) IN (VALUES ('a'))"
            )
        assert excinfo.value.code == "42601"
        assert "unequal number of entries" in str(excinfo.value)
    finally:
        db.close()


def test_mysql_spells_values_rows_with_row(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        assert engine.execute("SELECT (VALUES ROW(1)) AS x").rows == ((1,),)
        assert engine.execute(
            "SELECT id FROM documents WHERE n IN (VALUES ROW(5))"
        ).rows == (("b",),)
        with pytest.raises(SQLError):
            engine.execute("SELECT (VALUES (1)) AS x")
    finally:
        db.close()


def test_sqlite_accepts_the_scalar_form_and_rejects_row_membership(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        assert engine.execute("SELECT (VALUES (1)) AS x").rows == ((1,),)
        assert engine.execute(
            "SELECT id FROM documents WHERE id IN (VALUES ('a'), ('b'))"
            " ORDER BY id"
        ).rows == (("a",), ("b",))
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT id FROM documents WHERE (id, n) IN (VALUES ('a', 1))"
            )
        assert "row values are not supported" in str(excinfo.value)
    finally:
        db.close()


def test_values_inside_a_cte_scalar_subquery(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "WITH v AS (VALUES (4)) SELECT (SELECT * FROM v) AS x"
        )
        assert result.rows == ((4,),)
    finally:
        db.close()


def test_a_values_subquery_carries_order_and_limit(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT (SELECT column1 FROM (VALUES (3), (1), (2)) AS v(column1)"
            " ORDER BY column1 LIMIT 1) AS first"
        )
        assert result.rows == ((1,),)
    finally:
        db.close()
