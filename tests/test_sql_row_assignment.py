"""`UPDATE t SET (a, b) = <row>` matches PostgreSQL (T462-SQL-KGDAX).

One row-valued source fills several columns: a multi-column subquery, a
`ROW(...)` constructor, or a bare `(1, 2)` list. `Dialect.row_assignment` gates
the shape, so MySQL and SQLite answer `42601` for it.

The parser rewrites the source into one `RowField` per column, so the existing
assignment path keeps its key handling, vector coercion, NOT NULL checks, and
`RETURNING`; a value that is not a row and a column-count mismatch are both
`42601`.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "assign.npz",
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
    return [tuple(row) for row in engine.execute(sql).rows]


def _error(engine, sql):
    with pytest.raises(SQLError) as caught:
        engine.execute(sql)
    return caught.value


@pytest.mark.parametrize(
    "source",
    ["(SELECT 9, 'z')", "ROW(9, 'z')", "(9, 'z')"],
)
def test_a_row_source_fills_several_columns(tmp_path, source):
    db, engine = _engine(tmp_path)
    try:
        result = engine.execute(
            f"UPDATE t SET (n, t) = {source} WHERE id = 'k1'"
        )
        assert result.tag == "UPDATE 1"
        assert _rows(engine, "SELECT n, t FROM t WHERE id = 'k1'") == [(9, "z")]
    finally:
        db.close()


def test_the_untouched_row_and_the_row_count_are_unchanged(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute("UPDATE t SET (n, t) = (SELECT 9, 'z') WHERE id = 'k1'")
        assert _rows(engine, "SELECT count(*) FROM t") == [(2,)]
        assert _rows(engine, "SELECT t FROM t WHERE id = 'k2'") == [("b",)]
    finally:
        db.close()


def test_returning_sees_the_assigned_values(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "UPDATE t SET (n, t) = ROW(7, 'q') WHERE id = 'k2' "
            "RETURNING id, n, t",
        ) == [("k2", 7, "q")]
    finally:
        db.close()


def test_a_subquery_source_may_read_the_same_table(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "UPDATE t SET (n, t) = "
            "(SELECT n + 10, t || '!' FROM t WHERE id = 'k2') "
            "WHERE id = 'k1'"
        )
        assert _rows(engine, "SELECT n, t FROM t WHERE id = 'k1'") == [(12, "b!")]
    finally:
        db.close()


def test_a_row_assignment_can_follow_a_plain_one(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "UPDATE t SET n = n + 1, (t) = ROW('z') WHERE id = 'k1'"
        )
        assert _rows(engine, "SELECT n, t FROM t WHERE id = 'k1'") == [(2, "z")]
    finally:
        db.close()


def test_a_primary_key_column_can_be_assigned_from_a_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute("UPDATE t SET (id, n) = ('k3', 4) WHERE id = 'k2'")
        assert _rows(engine, "SELECT id, n FROM t ORDER BY id") == [
            ("k1", 1),
            ("k3", 4),
        ]
    finally:
        db.close()


def test_a_duplicate_key_assignment_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "UPDATE t SET (id, n) = ('k1', 4) WHERE id = 'k2'")
        assert error.code == "23505"
        assert _rows(engine, "SELECT id FROM t ORDER BY id") == [("k1",), ("k2",)]
    finally:
        db.close()


def test_the_vector_column_can_be_assigned_from_a_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "UPDATE t SET (v, n) = (ARRAY[0.5, 0.5], 3) WHERE id = 'k2' "
            "RETURNING n",
        ) == [(3,)]
        assert _rows(engine, "SELECT v FROM t WHERE id = 'k2'")[0][0].tolist() == [
            0.5,
            0.5,
        ]
    finally:
        db.close()


def test_a_null_field_is_stored(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute("UPDATE t SET (n, t) = (NULL, NULL) WHERE id = 'k1'")
        assert _rows(engine, "SELECT n, t FROM t WHERE id = 'k1'") == [(None, None)]
    finally:
        db.close()


def test_a_not_null_violation_names_the_column(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE s (id TEXT PRIMARY KEY, v vector(2), n INT NOT NULL)"
        )
        engine.execute("INSERT INTO s (id, v, n) VALUES ('a', ARRAY[1,0], 1)")
        error = _error(
            engine, "UPDATE s SET (n, id) = (SELECT NULL, 'a') WHERE id = 'a'"
        )
        assert error.code == "23502"
        assert "s.n" in str(error)
    finally:
        db.close()


def test_a_scalar_source_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "UPDATE t SET (n, t) = 5")
        assert error.code == "42601"
        assert "must be a sub-SELECT or ROW() expression" in str(error)
        assert _rows(engine, "SELECT n FROM t ORDER BY id") == [(1,), (2,)]
    finally:
        db.close()


def test_a_single_column_subquery_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "UPDATE t SET (n, t) = (SELECT 1)")
        assert error.code == "42601"
    finally:
        db.close()


@pytest.mark.parametrize("source", ["(SELECT 1)", "ROW(1)", "(1, 2, 3)"])
def test_a_width_mismatch_is_refused(tmp_path, source):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, f"UPDATE t SET (n, t) = {source}")
        assert error.code == "42601"
        assert _rows(engine, "SELECT n, t FROM t ORDER BY id") == [
            (1, "a"),
            (2, "b"),
        ]
    finally:
        db.close()


def test_a_duplicate_target_column_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "UPDATE t SET (n, n) = (1, 2)")
        assert error.code == "42701"
    finally:
        db.close()


def test_an_unknown_target_column_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "UPDATE t SET (n, missing) = (1, 2)")
        assert error.code in {"42703", "42601"}
    finally:
        db.close()


def test_row_assignment_matches_a_pair_of_plain_assignments(tmp_path):
    plain_db, plain_engine = _engine(tmp_path / "plain")
    row_db, row_engine = _engine(tmp_path / "row")
    try:
        plain_engine.execute("UPDATE t SET n = 9, t = 'z'")
        row_engine.execute("UPDATE t SET (n, t) = (SELECT 9, 'z')")
        for engine in (plain_engine, row_engine):
            assert _rows(engine, "SELECT id, n, t FROM t ORDER BY id") == [
                ("k1", 9, "z"),
                ("k2", 9, "z"),
            ]
    finally:
        plain_db.close()
        row_db.close()


def test_row_assignment_in_an_on_conflict_update(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "INSERT INTO t (id, v, n, t) VALUES ('k1', ARRAY[1,0], 0, 'x') "
            "ON CONFLICT (id) DO UPDATE SET (n, t) = (SELECT 5, 'y')"
        )
        assert _rows(engine, "SELECT n, t FROM t WHERE id = 'k1'") == [(5, "y")]
        assert _rows(engine, "SELECT count(*) FROM t") == [(2,)]
    finally:
        db.close()


def test_a_row_assignment_keeps_the_snapshot_round_trip(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute("UPDATE t SET (n, t) = (SELECT 9, 'z') WHERE id = 'k1'")
    engine.execute("UPDATE t SET (id, n) = ('k3', 4) WHERE id = 'k2'")
    db.flush()
    db.close()
    reopened = MyceliumDB.open(
        tmp_path / "assign.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        assert reopened.stats()["count"] == 2
        vector, payload = reopened.get("k3")
        assert payload["n"] == 4
        assert reopened.get("k1")[1]["t"] == "z"
    finally:
        reopened.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_other_dialects_refuse_the_shape(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        error = _error(engine, "UPDATE t SET (n, t) = (SELECT 9, 'z')")
        assert error.code == "42601"
        assert f"not supported by the {dialect} dialect" in str(error)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_other_dialects_keep_the_plain_assignment(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        engine.execute("UPDATE t SET n = 5, t = 'q' WHERE id = 'k1'")
        assert _rows(engine, "SELECT n, t FROM t WHERE id = 'k1'") == [(5, "q")]
    finally:
        db.close()


def test_default_in_a_row_source_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "UPDATE t SET (n, t) = ROW(1, DEFAULT)")
        assert error.code == "42601"
        assert _rows(engine, "SELECT n FROM t ORDER BY id") == [(1,), (2,)]
    finally:
        db.close()
