"""Named `WINDOW` clauses (T441-SQL-HB1TX).

`SELECT ... WINDOW w AS (PARTITION BY ...)` declares a window once and `OVER w`
reuses it. A reference may add a frame clause but not a second `PARTITION BY`
or `ORDER BY`, matching PostgreSQL.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

DIALECTS = ("postgres", "mysql", "sqlite")


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "windows.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["a", "b", "c"],
        [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]],
        [{"n": 1, "tenant": "x"}, {"n": 2, "tenant": "x"}, {"n": 3, "tenant": "y"}],
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="documents", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


def _rows(engine, sql):
    result = engine.execute(sql)
    return [column.name for column in result.columns], result.rows


@pytest.mark.parametrize("dialect", DIALECTS)
def test_over_name_uses_the_declared_partition(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        names, rows = _rows(
            engine,
            "SELECT id, sum(n) OVER w AS total FROM documents"
            " WINDOW w AS (PARTITION BY tenant) ORDER BY id",
        )
        assert names == ["id", "total"]
        assert rows == (("a", 3), ("b", 3), ("c", 3))
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_over_name_uses_the_declared_order(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        _, rows = _rows(
            engine,
            "SELECT id, row_number() OVER w AS rn FROM documents"
            " WINDOW w AS (ORDER BY n DESC) ORDER BY id",
        )
        assert rows == (("a", 3), ("b", 2), ("c", 1))
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_reference_may_add_a_frame(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        _, rows = _rows(
            engine,
            "SELECT id, sum(n) OVER (w ROWS BETWEEN UNBOUNDED PRECEDING"
            " AND CURRENT ROW) AS run FROM documents"
            " WINDOW w AS (ORDER BY id) ORDER BY id",
        )
        assert rows == (("a", 1), ("b", 3), ("c", 6))
    finally:
        db.close()


def test_two_references_share_one_declaration(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _rows(
            engine,
            "SELECT id, sum(n) OVER w AS total, count(*) OVER w AS seen"
            " FROM documents WINDOW w AS (PARTITION BY tenant) ORDER BY id",
        )
        assert names == ["id", "total", "seen"]
        assert rows == (("a", 3, 2), ("b", 3, 2), ("c", 3, 1))
    finally:
        db.close()


def test_a_window_works_in_order_by(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT id FROM documents WINDOW w AS (ORDER BY n DESC)"
            " ORDER BY row_number() OVER w",
        )
        assert rows == (("c",), ("b",), ("a",))
    finally:
        db.close()


def test_several_windows_may_be_declared(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT id, rank() OVER by_n AS r, count(*) OVER all_rows AS c"
            " FROM documents WINDOW by_n AS (ORDER BY n DESC), all_rows AS ()"
            " ORDER BY id",
        )
        assert rows == (("a", 3, 3), ("b", 2, 3), ("c", 1, 3))
    finally:
        db.close()


def test_an_unknown_window_fails_closed(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT count(*) OVER missing FROM documents")
        assert excinfo.value.code == "42P20"
    finally:
        db.close()


def test_a_duplicate_window_name_is_rejected(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT count(*) OVER w FROM documents"
                " WINDOW w AS (ORDER BY id), w AS (ORDER BY n)"
            )
        assert excinfo.value.code == "42710"
    finally:
        db.close()


@pytest.mark.parametrize("clause", ["PARTITION BY tenant", "ORDER BY id"])
def test_a_reference_cannot_override_partition_or_order(tmp_path, clause):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                f"SELECT count(*) OVER (w {clause}) FROM documents"
                f" WINDOW w AS ({clause})"
            )
        assert excinfo.value.code == "42P20"
        assert "cannot override" in str(excinfo.value)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_window_definition_can_copy_an_earlier_window(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        _, rows = _rows(
            engine,
            "SELECT id, sum(n) OVER b AS total FROM documents"
            " WINDOW a AS (PARTITION BY tenant), b AS (a) ORDER BY id",
        )
        assert rows == (("a", 3), ("b", 3), ("c", 3))
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_derived_window_can_add_an_order_the_base_lacks(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        _, rows = _rows(
            engine,
            "SELECT id, row_number() OVER b AS rn FROM documents"
            " WINDOW a AS (PARTITION BY tenant), b AS (a ORDER BY n DESC)"
            " ORDER BY id",
        )
        assert rows == (("a", 2), ("b", 1), ("c", 1))
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_window_definition_cannot_override_partition_or_order(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        for clause in ("PARTITION BY tenant", "ORDER BY id"):
            with pytest.raises(SQLError) as excinfo:
                engine.execute(
                    "SELECT count(*) OVER b FROM documents"
                    f" WINDOW a AS ({clause}), b AS (a {clause})"
                )
            assert excinfo.value.code == "42P20"
            assert "cannot override" in str(excinfo.value)
    finally:
        db.close()


@pytest.mark.parametrize(
    "clause",
    (
        "WINDOW b AS (missing)",
        "WINDOW b AS (c), c AS (ORDER BY id)",
        "WINDOW b AS (b)",
    ),
)
def test_an_unknown_forward_or_self_window_is_42P20(tmp_path, clause):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(f"SELECT count(*) OVER b FROM documents {clause}")
        assert excinfo.value.code == "42P20"
    finally:
        db.close()


def test_a_derived_window_can_add_a_frame(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT id, sum(n) OVER b AS run FROM documents"
            " WINDOW a AS (PARTITION BY tenant),"
            " b AS (a ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)"
            " ORDER BY id",
        )
        assert rows == (("a", 1), ("b", 3), ("c", 3))
    finally:
        db.close()


def test_window_is_still_a_usable_identifier(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _rows(engine, "SELECT n AS window FROM documents ORDER BY id")
        assert names == ["window"]
        assert rows == ((1,), (2,), (3,))
    finally:
        db.close()
