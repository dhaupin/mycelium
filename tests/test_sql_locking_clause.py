"""Row-locking clauses (T443-SQL-A6AXP).

Mycelium allows one writer per path and takes no row locks, so `FOR UPDATE`,
`FOR SHARE`, `FOR NO KEY UPDATE`, and `FOR KEY SHARE` parse, are validated the
way PostgreSQL validates them, and then act as no-ops. MySQL keeps only the two
strengths its grammar has, `FOR UPDATE` and `FOR SHARE`.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "locking.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(["a", "b"], [[1.0, 0.0], [0.0, 1.0]], [{"n": 1}, {"n": 2}])
    engine = Engine(
        db,
        Catalog.from_store(db, table="documents", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


@pytest.mark.parametrize(
    "dialect, clause",
    (
        ("postgres", "FOR UPDATE"),
        ("postgres", "FOR SHARE"),
        ("postgres", "FOR NO KEY UPDATE"),
        ("postgres", "FOR KEY SHARE"),
        ("postgres", "FOR UPDATE NOWAIT"),
        ("postgres", "FOR UPDATE SKIP LOCKED"),
        ("mysql", "FOR UPDATE"),
        ("mysql", "FOR SHARE"),
        ("mysql", "FOR UPDATE NOWAIT"),
        ("mysql", "FOR UPDATE SKIP LOCKED"),
    ),
)
def test_every_locking_clause_runs_as_a_no_op(tmp_path, dialect, clause):
    db, engine = _engine(tmp_path, dialect)
    try:
        result = engine.execute(f"SELECT id FROM documents ORDER BY id {clause}")
        assert result.rows == (("a",), ("b",))
    finally:
        db.close()


def test_a_locking_clause_is_recorded_on_the_statement(tmp_path):
    from mycelium_ext.adapters.sql.parser import parse

    statement = parse("SELECT id FROM documents FOR NO KEY UPDATE SKIP LOCKED", "postgres")
    assert statement.locking == "no key update skip locked"


def test_of_names_a_relation(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT d.id FROM documents AS d ORDER BY d.id FOR UPDATE OF d"
        )
        assert result.rows == (("a",), ("b",))
    finally:
        db.close()


def test_an_unknown_of_relation_fails_closed(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT id FROM documents FOR UPDATE OF missing")
        assert excinfo.value.code == "42P01"
    finally:
        db.close()


@pytest.mark.parametrize(
    "statement",
    (
        "SELECT count(*) FROM documents FOR UPDATE",
        "SELECT DISTINCT id FROM documents FOR UPDATE",
        "SELECT id FROM documents UNION (SELECT id FROM documents FOR UPDATE)",
        "SELECT row_number() OVER () FROM documents FOR UPDATE",
    ),
)
def test_the_rejected_combinations_match_postgres(tmp_path, statement):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(statement)
        assert excinfo.value.code == "0A000"
    finally:
        db.close()


def test_mysql_rejects_of(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT id FROM documents FOR UPDATE OF documents")
        assert "not supported by the mysql dialect" in str(excinfo.value)
    finally:
        db.close()


@pytest.mark.parametrize("clause", ("FOR NO KEY UPDATE", "FOR KEY SHARE"))
def test_mysql_rejects_the_postgres_only_strengths(tmp_path, clause):
    db, engine = _engine(tmp_path, "mysql")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(f"SELECT id FROM documents {clause}")
        assert "not supported by the mysql dialect" in str(excinfo.value)
    finally:
        db.close()


def test_sqlite_rejects_the_clause(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT id FROM documents FOR UPDATE")
        assert "not supported by the sqlite dialect" in str(excinfo.value)
    finally:
        db.close()


def test_a_second_statement_does_not_inherit_of_names(tmp_path):
    from mycelium_ext.adapters.sql.parser import parse

    first = parse("SELECT id FROM documents FOR UPDATE OF documents", "postgres")
    second = parse("SELECT id FROM documents FOR UPDATE", "postgres")
    assert first.locking_of == ("documents",)
    assert second.locking_of == ()
