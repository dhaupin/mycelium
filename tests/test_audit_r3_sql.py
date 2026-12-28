"""Audit round 3: SQL parser, set-operation, parameter, temp trigger, and affinity edges."""

from __future__ import annotations

from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError, parse

DIALECTS = ("postgres", "mysql", "sqlite")


def _engine(tmp_path, dialect="postgres"):
    path = tmp_path / "audit-r3.npz"
    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="v")
    return path, db, catalog, Engine(db, catalog, dialect=dialect)


@pytest.mark.parametrize(
    "sql, expected",
    (
        ("SELECT 1 IS DISTINCT 1", "expected FROM"),
        ("SELECT TRUE IS TRUE", "expected NULL"),
        ("SELECT NULL IS UNKNOWN", "expected NULL"),
    ),
)
def test_expect_keyword_rejects_a_missing_keyword(sql, expected):
    with pytest.raises(SQLSyntaxError) as excinfo:
        parse(sql, "postgres")
    assert excinfo.value.code == "42601"
    assert expected in str(excinfo.value)


@pytest.mark.parametrize("dialect", DIALECTS)
def test_set_operation_duplicate_columns_do_not_collide_with_internal_keys(
    tmp_path, dialect
):
    _, db, _, engine = _engine(tmp_path, dialect=dialect)
    try:
        assert engine.execute(
            "SELECT 1 AS __set_column_1, 2 AS __set_column_1"
            " UNION ALL SELECT 3, 4"
        ).rows == ((1, 2), (3, 4))
        assert engine.execute(
            "SELECT 1 AS a, 2 AS a, 3 AS __set_column_1"
            " UNION ALL SELECT 4, 5, 6"
        ).rows == ((1, 2, 3), (4, 5, 6))
        assert engine.execute(
            "SELECT 1 AS a, 2 AS a, 3 AS a UNION ALL SELECT 4, 5, 6"
        ).rows == ((1, 2, 3), (4, 5, 6))
        assert engine.execute(
            "SELECT 1 AS __set_column_1, 2 AS __set_column_1"
            " UNION ALL SELECT 3, 4 ORDER BY 2 DESC"
        ).rows == ((3, 4), (1, 2))
    finally:
        db.close()


def test_missing_parameters_fail_before_row_evaluation(tmp_path):
    _, db, _, engine = _engine(tmp_path, dialect="postgres")
    try:
        engine.execute(
            "CREATE TABLE docs (id TEXT PRIMARY KEY, v VECTOR(2), n INTEGER)"
        )
        for sql, params in (
            ("SELECT id FROM docs WHERE n = $1", []),
            ("SELECT CASE WHEN FALSE THEN $1 ELSE 2 END", []),
            ("UPDATE docs SET n = $1 WHERE id = 'missing'", []),
            ("DELETE FROM docs WHERE id = 'missing' AND n = $1", []),
            ("SELECT 1 WHERE FALSE AND $1 = 1", []),
        ):
            with pytest.raises(SQLError) as excinfo:
                engine.execute(sql, params)
            assert excinfo.value.code == "42P02", sql
            assert "missing parameter $1" in str(excinfo.value)
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT $2", [1])
        assert excinfo.value.code == "42P02"
        assert engine.execute("SELECT $1 + $2", [1, 2]).rows == ((3,),)
        assert engine.execute(
            "UPDATE docs SET n = $1 WHERE id = 'missing'", [5]
        ).tag == "UPDATE 0"
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ("mysql", "sqlite"))
def test_missing_positional_parameters_fail_on_an_empty_table(tmp_path, dialect):
    _, db, _, engine = _engine(tmp_path, dialect=dialect)
    try:
        engine.execute(
            "CREATE TABLE docs (id TEXT PRIMARY KEY, v VECTOR(2), n INTEGER)"
        )
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT id FROM docs WHERE n = ?", [])
        assert excinfo.value.code == "42P02"
        assert "missing parameter $1" in str(excinfo.value)
        with pytest.raises(SQLError) as excinfo:
            engine.execute("DELETE FROM docs WHERE id = 'missing' AND n = ?", [])
        assert excinfo.value.code == "42P02"
        engine.execute(
            "INSERT INTO docs (id, v, n) VALUES ('a', '[1,0]', 1)"
        )
        assert engine.execute(
            "SELECT id FROM docs WHERE n = ?", [1]
        ).rows == (("a",),)
    finally:
        db.close()


def test_trigger_on_a_temporary_table_stays_session_local(tmp_path):
    _, db, base_catalog, base = _engine(tmp_path, dialect="sqlite")
    other = None
    try:
        base.execute(
            "CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, n INTEGER)"
        )
        base.execute("CREATE TEMP TABLE log (id TEXT PRIMARY KEY, msg TEXT)")
        base.execute(
            "CREATE TRIGGER trg_tmp AFTER INSERT ON scratch "
            "BEGIN INSERT INTO log (id, msg) VALUES (NEW.id, 'fired'); END"
        )
        assert "trg_tmp" in base.catalog.triggers
        assert "trg_tmp" not in base_catalog.triggers
        schema_file = Path(f"{db.path}.schema.json")
        if schema_file.exists():
            assert "trg_tmp" not in schema_file.read_text(encoding="utf-8")

        other = base.fork()
        assert "trg_tmp" not in other.catalog.triggers
        base.execute("INSERT INTO scratch (id, n) VALUES ('x', 1)")
        assert base.execute("SELECT id, msg FROM log").rows == (("x", "fired"),)

        base.close()
        assert "trg_tmp" not in base_catalog.triggers
        assert "trg_tmp" not in other.catalog.triggers
    finally:
        base.close()
        if other is not None:
            other.close()
        db.close()


def test_drop_table_clears_cached_sqlite_affinity(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "affinity.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put("a", [1.0, 0.0], {"n": "2", "m": 2})
        catalog = Catalog.from_store(db, table="documents", key="id", vector="v")
        engine = Engine(db, catalog, dialect="sqlite")
        assert engine.execute("SELECT n = m FROM documents").rows == ((True,),)

        engine.execute("CREATE TABLE nums (id TEXT PRIMARY KEY, n INTEGER)")
        assert engine.execute("SELECT n = m FROM documents").rows == ((False,),)
        engine.execute("DROP TABLE nums")
        # Before the fix the destroyed table's INTEGER affinity stayed in the
        # cache, so comparing the text column n with integer m stayed false.
        assert engine.execute("SELECT n = m FROM documents").rows == ((True,),)
    finally:
        db.close()
