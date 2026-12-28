"""Audit round 2: SQL session isolation, plan invalidation, and grammar edges."""

from __future__ import annotations

import sqlite3

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="sqlite", *, rows=0, index=False):
    db = MyceliumDB.open(
        tmp_path / "audit-r2.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    if rows:
        db.put_many(
            [f"k{i:03d}" for i in range(rows)],
            [[1.0, 0.0]] * rows,
            [{"n": i % 7, "s": f"s{i % 5}"} for i in range(rows)],
        )
    if index:
        db.build_payload_index()
    return db, Engine(db, Catalog.from_store(db), dialect=dialect)


def test_missing_parameters_on_cached_and_uncached_insert_raise_sqlerror(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        sql = "INSERT INTO t (id, v) VALUES ($1, $2)"
        for params in ((), []):
            with pytest.raises(SQLError) as error:
                engine.execute(sql, params)
            assert error.value.code == "42P02"
        engine.execute(sql, (1, "a"))
        # The quick memo path used to index params[0] before its arity check.
        for params in ((), []):
            with pytest.raises(SQLError) as error:
                engine.execute(sql, params)
            assert error.value.code == "42P02"
        with pytest.raises(SQLError) as error:
            engine.execute("INSERT INTO t (id, v) VALUES ($2, $3)", ())
        assert error.value.code == "42P02"
        multi = "INSERT INTO t (id, v) VALUES ($1, $2), ($3, $4)"
        with pytest.raises(SQLError) as error:
            engine.execute(multi, ())
        assert error.value.code == "42P02"
    finally:
        db.close()


def test_temporary_tables_are_session_local_and_do_not_collide(tmp_path):
    db, base = _engine(tmp_path, rows=1)
    try:
        first = base.fork()
        second = base.fork()
        assert len(db) == 1
        for engine, name in ((first, "first"), (second, "second")):
            engine.execute(
                "CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2), who TEXT)"
            )
            engine.execute(
                f"INSERT INTO scratch (id, v, who) VALUES ('k', '[1,0]', '{name}')"
            )
        assert first.execute("SELECT id, who FROM scratch").rows == (("k", "first"),)
        assert second.execute("SELECT id, who FROM scratch").rows == (("k", "second"),)
        with pytest.raises(SQLError) as error:
            base.execute("SELECT id FROM scratch")
        assert error.value.code == "42P01"

        first.close()
        assert second.execute("SELECT id, who FROM scratch").rows == (("k", "second"),)
        assert len(db) == 2  # base row plus the second session's temporary row
        second.close()
        assert len(db) == 1
        with pytest.raises(SQLError) as error:
            base.execute("SELECT id FROM scratch")
        assert error.value.code == "42P01"
    finally:
        base.close()
        db.close()


def test_temporary_views_and_triggers_are_session_local_and_cleaned(tmp_path):
    db, base = _engine(tmp_path)
    try:
        first = base.fork()
        second = base.fork()
        first.execute("CREATE TABLE audit (id TEXT PRIMARY KEY, v VECTOR(2), note TEXT)")
        first.execute("CREATE TABLE log (id TEXT PRIMARY KEY, v VECTOR(2), msg TEXT)")
        first.execute("CREATE VIEW shared_view AS SELECT id FROM audit")
        first.execute("CREATE TEMP VIEW temp_view AS SELECT id FROM audit")
        first.execute(
            "CREATE TEMP TRIGGER temp_log AFTER INSERT ON audit BEGIN "
            "INSERT INTO log (id, v, msg) VALUES ('t', '[1,0]', 'fired'); END"
        )
        assert sorted(first.catalog.views) == ["shared_view", "temp_view"]
        assert sorted(second.catalog.views) == ["shared_view"]
        assert "temp_log" not in second.catalog.triggers

        first.execute("INSERT INTO audit (id, v, note) VALUES ('a', '[1,0]', 'x')")
        assert first.execute("SELECT id FROM log").rows == (("t",),)
        # The second session has no temporary trigger, so its insert adds no
        # log row; the shared table still shows the first session's row.
        second.execute("INSERT INTO audit (id, v, note) VALUES ('b', '[1,0]', 'y')")
        assert second.execute("SELECT id FROM log").rows == (("t",),)

        first.close()
        assert sorted(first.catalog.views) == ["shared_view"]
        assert "temp_log" not in first.catalog.triggers
        assert sorted(second.catalog.views) == ["shared_view"]
        second.close()
    finally:
        base.close()
        db.close()


def test_cross_session_ddl_invalidates_cached_point_and_insert_plans(tmp_path):
    db, base = _engine(tmp_path)
    try:
        base.execute("CREATE TABLE t (id TEXT PRIMARY KEY, v VECTOR(2), a INTEGER)")
        base.execute("INSERT INTO t (id, v, a) VALUES ('x', '[1,0]', 1)")
        reader = base.fork()
        writer = base.fork()
        sql = "SELECT * FROM t WHERE id = ?"
        assert [c.name for c in reader.execute(sql, ("x",)).columns] == ["id", "v", "a"]
        for _ in range(3):
            reader.execute(sql, ("x",))  # warm both point caches

        writer.execute("ALTER TABLE t ADD COLUMN extra TEXT")
        result = reader.execute(sql, ("x",))
        assert [c.name for c in result.columns] == ["id", "v", "a", "extra"]
        row = result.rows[0]
        assert (row[0], list(row[1]), row[2], row[3]) == ("x", [1.0, 0.0], 1, None)

        insert_sql = "INSERT INTO t (id, v, a) VALUES (?, ?, ?)"
        reader.execute(insert_sql, ("y", [0, 1], 2))  # warm the insert fast memo
        writer.execute("ALTER TABLE t ADD COLUMN extra2 TEXT")
        reader.execute(insert_sql, ("z", [0, 1], 3))
        assert [
            c.name for c in reader.execute("SELECT * FROM t WHERE id = ?", ("z",)).columns
        ] == ["id", "v", "a", "extra", "extra2"]
        reader.close()
        writer.close()
    finally:
        base.close()
        db.close()


def test_row_membership_keeps_unknown_for_members_with_null(tmp_path):
    db, engine = _engine(tmp_path, dialect="postgres")
    try:
        engine.execute(
            "CREATE TABLE g (id TEXT PRIMARY KEY, v VECTOR(2), a INTEGER, b INTEGER, c TEXT)"
        )
        engine.execute(
            "INSERT INTO g (id, v, a, b, c) VALUES "
            "('1','[1,0]',1,2,'x'),('2','[1,0]',1,3,'y'),('3','[1,0]',2,1,'x')"
        )
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE g (id TEXT PRIMARY KEY, a INTEGER, b INTEGER, c TEXT)")
        con.executemany(
            "INSERT INTO g VALUES (?,?,?,?)",
            [("1", 1, 2, "x"), ("2", 1, 3, "y"), ("3", 2, 1, "x")],
        )
        queries = [
            "SELECT id FROM g WHERE (a, b) NOT IN (VALUES (1, NULL)) ORDER BY id",
            "SELECT id FROM g WHERE (a, b) IN (VALUES (1, NULL)) ORDER BY id",
            "SELECT (a, b) IN (VALUES (1, NULL)) FROM g WHERE id = '1'",
            "SELECT (a, b) NOT IN (VALUES (1, NULL)) FROM g WHERE id = '1'",
            "SELECT (a, b) NOT IN (('3', 'z'), (1, NULL)) FROM g WHERE id = '1'",
        ]
        for sql in queries:
            mine = engine.execute(sql).rows
            expected = [tuple(row) for row in con.execute(sql).fetchall()]
            assert mine == tuple(expected), sql
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ("sqlite", "mysql"))
def test_unary_minus_coerces_text_instead_of_raising_type_error(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect=dialect)
    try:
        assert engine.execute("SELECT -'x', -'3'").rows == ((0, -3),)
        engine.execute("CREATE TABLE t (id TEXT PRIMARY KEY, v VECTOR(2), c TEXT)")
        engine.execute(
            "INSERT INTO t (id, v, c) VALUES ('1','[1,0]','x'), ('2','[1,0]','3')"
        )
        assert engine.execute("SELECT -c FROM t ORDER BY id").rows == ((0,), (-3,))
    finally:
        db.close()


def test_unary_minus_numeric_and_interval_and_temporal(tmp_path):
    db, engine = _engine(tmp_path, dialect="postgres")
    try:
        assert engine.execute("SELECT -'2', -NULL, -(-5)").rows == ((-2, None, 5),)
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT -'x'")
        assert error.value.code == "22P02"
        assert engine.execute("SELECT -INTERVAL '1 day'").rows == (("-1 day",),)
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT -DATE '2024-01-01'")
        assert error.value.code == "42883"
    finally:
        db.close()


def test_json_arrow_binds_tighter_than_is_null_and_indexes_arrays(tmp_path):
    db, engine = _engine(tmp_path, dialect="postgres")
    try:
        assert engine.execute(
            "SELECT '{\"k\": 1}'::json -> 'k' IS NOT NULL,"
            " '{\"k\": null}'::json -> 'k' IS NULL"
        ).rows == ((True, True),)
        assert engine.execute(
            "SELECT '{\"a\": [10, 20]}'::json -> 'a' -> 0,"
            " '{\"a\": [10, 20]}'::json -> 'a' ->> 1,"
            " '{\"a\": [10, 20]}'::json -> 'a' -> -1"
        ).rows == ((10, 20, 20),)
        assert engine.execute("SELECT '[10, 20]'::json -> 5, '{\"0\": 1}'::json -> 0").rows == (
            (None, None),
        )
    finally:
        db.close()


def test_values_and_set_operation_order_by_reads_result_columns(tmp_path):
    db, engine = _engine(tmp_path, dialect="postgres")
    try:
        assert engine.execute("VALUES (2), (1), (3) ORDER BY 1 DESC").rows == (
            (3,),
            (2,),
            (1,),
        )
        assert engine.execute("VALUES (1, 'b'), (2, 'a') ORDER BY 2").rows == (
            (2, "a"),
            (1, "b"),
        )
        assert engine.execute(
            "VALUES (2) UNION ALL VALUES (1) ORDER BY 1"
        ).rows == ((1,), (2,))
        assert engine.execute(
            "SELECT 4 UNION ALL SELECT 3 ORDER BY 1"
        ).rows == ((3,), (4,))
        assert engine.execute(
            "SELECT 'b' AS x UNION ALL SELECT 'a' ORDER BY x"
        ).rows == (("a",), ("b",))
        assert engine.execute(
            "SELECT 1 + 3 AS x UNION ALL SELECT 2 ORDER BY 1"
        ).rows == ((2,), (4,))
    finally:
        db.close()


def test_mysql_drop_temporary_table_never_drops_a_permanent_table(tmp_path):
    db, engine = _engine(tmp_path, dialect="mysql")
    try:
        engine.execute("CREATE TABLE perm (id TEXT PRIMARY KEY, v VECTOR(2))")
        engine.execute("INSERT INTO perm (id, v) VALUES ('a', '[1,0]')")
        with pytest.raises(SQLError) as error:
            engine.execute("DROP TEMPORARY TABLE perm")
        assert error.value.code == "42P01"
        assert engine.execute("SELECT id FROM perm").rows == (("a",),)
        engine.execute(
            "CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))"
        )
        engine.execute("INSERT INTO scratch (id, v) VALUES ('a', '[1,0]')")
        engine.execute("DROP TEMPORARY TABLE scratch")
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT id FROM scratch")
        assert error.value.code == "42P01"
        assert engine.execute("DROP TEMPORARY TABLE IF EXISTS scratch").tag == "DROP TABLE"
        assert engine.execute("DROP TEMPORARY TABLE IF EXISTS perm").tag == "DROP TABLE"
    finally:
        db.close()


def test_age_borrows_days_from_the_earlier_month(tmp_path):
    db, engine = _engine(tmp_path, dialect="postgres")
    try:
        assert engine.execute(
            "SELECT AGE('2024-01-31', '2024-03-01'),"
            " AGE('2023-01-31', '2024-02-29')"
        ).rows == (("1 mon 1 day", "1 year 29 days"),)
    finally:
        db.close()


def test_max_rows_caps_aggregate_and_distinct_fast_paths(tmp_path):
    db, engine = _engine(tmp_path, dialect="sqlite", rows=60, index=True)
    try:
        for sql in (
            "SELECT count(*) FROM documents",
            "SELECT max(n) FROM documents",
            "SELECT sum(n), avg(n), count(*) FROM documents",
        ):
            assert len(engine.execute(sql, max_rows=0).rows) == 0
        grouped = engine.execute(
            "SELECT n, count(*) FROM documents GROUP BY n", max_rows=2
        )
        assert len(grouped.rows) == 2
        assert grouped.tag == "SELECT 2"
        assert len(
            engine.execute("SELECT n, count(*) FROM documents GROUP BY n", max_rows=0).rows
        ) == 0
        distinct = engine.execute(
            "SELECT DISTINCT n FROM documents ORDER BY n DESC", max_rows=3
        )
        assert len(distinct.rows) == 3
        assert len(
            engine.execute(
                "SELECT DISTINCT n FROM documents ORDER BY n DESC", max_rows=0
            ).rows
        ) == 0
        assert len(
            engine.execute("SELECT n, sum(n) FROM documents GROUP BY n", max_rows=1).rows
        ) == 1
    finally:
        db.close()


def test_limit_and_offset_reject_fractional_floats(tmp_path):
    db, engine = _engine(tmp_path, dialect="postgres")
    try:
        for sql in ("SELECT 1 LIMIT 1.5", "SELECT 1 OFFSET 1.5"):
            with pytest.raises(SQLError) as error:
                engine.execute(sql)
            assert error.value.code == "42601"
        assert engine.execute("SELECT 1 LIMIT 1e1").rows == ((1,),)
    finally:
        db.close()


def test_group_by_bare_name_prefers_input_column_over_shadowing_alias(tmp_path):
    db, engine = _engine(tmp_path, dialect="sqlite")
    try:
        engine.execute(
            "CREATE TABLE t (id TEXT PRIMARY KEY, v VECTOR(2), a INTEGER, b INTEGER)"
        )
        engine.execute(
            "INSERT INTO t (id, v, a, b) VALUES "
            "('1','[1,0]',1,2),('2','[1,0]',1,3),('3','[1,0]',2,1),"
            "('4','[1,0]',NULL,2),('5','[1,0]',2,NULL)"
        )
        assert engine.execute(
            "SELECT a AS b, count(*) FROM t GROUP BY b ORDER BY 1 NULLS LAST"
        ).rows == ((1, 2), (1, 1), (2, 1), (2, 1))
        assert engine.execute(
            "SELECT a + 1 AS a, count(*) FROM t GROUP BY a ORDER BY 1 NULLS LAST"
        ).rows == ((2, 2), (3, 2), (None, 1))
        # An alias with no matching input column still resolves as an alias.
        assert engine.execute(
            "SELECT a + 1 AS x, count(*) FROM t GROUP BY x ORDER BY 1 NULLS LAST"
        ).rows == ((2, 2), (3, 2), (None, 1))
    finally:
        db.close()


def test_mysql_group_by_bare_name_prefers_input_column_over_alias(tmp_path):
    db, engine = _engine(tmp_path, dialect="mysql")
    try:
        engine.execute(
            "CREATE TABLE t (id TEXT PRIMARY KEY, v VECTOR(2), a INTEGER, b INTEGER)"
        )
        engine.execute(
            "INSERT INTO t (id, v, a, b) VALUES "
            "('1','[1,0]',1,2),('2','[1,0]',1,3),('3','[1,0]',2,1),"
            "('4','[1,0]',NULL,2),('5','[1,0]',2,NULL)"
        )
        # Grouping by the input column b leaves the aliased a ungrouped.
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT a AS b, count(*) FROM t GROUP BY b")
        assert error.value.code == "42803"
        assert engine.execute(
            "SELECT a + 1 AS a, count(*) FROM t GROUP BY a ORDER BY 1"
        ).rows == ((None, 1), (2, 2), (3, 2))
        assert engine.execute(
            "SELECT a + 1 AS x, count(*) FROM t GROUP BY x ORDER BY 1"
        ).rows == ((None, 1), (2, 2), (3, 2))
    finally:
        db.close()
