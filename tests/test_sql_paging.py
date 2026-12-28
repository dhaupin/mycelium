"""SQL-standard paging in the PostgreSQL dialect (T464-SQL-YEAPR).

`LIMIT ALL`, `OFFSET n [ROW|ROWS]`, and `FETCH FIRST|NEXT [n] ROW|ROWS ONLY`
are the PostgreSQL spellings that ORMs emit; the comma form `LIMIT 1, 2` stays
MySQL-only. `Dialect.limit_all` and `Dialect.fetch_clause` gate the two new
shapes, so MySQL and SQLite answer `42601`.

`FETCH ... WITH TIES` is a deliberate `0A000`: the tie extension needs the
ORDER BY key of the last returned row in every plan.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "paging.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k1", "k2", "k3", "k4"],
        [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0], [0.5, 0.5]],
        [{"n": 1}, {"n": 2}, {"n": 3}, {"n": 4}],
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
    "clause, expected",
    [
        ("LIMIT ALL", [1, 2, 3, 4]),
        ("LIMIT ALL OFFSET 1", [2, 3, 4]),
        ("OFFSET 1", [2, 3, 4]),
        ("OFFSET 1 ROW", [2, 3, 4]),
        ("OFFSET 1 ROWS", [2, 3, 4]),
        ("OFFSET 2 ROWS", [3, 4]),
        ("FETCH FIRST 2 ROWS ONLY", [1, 2]),
        ("FETCH NEXT 2 ROWS ONLY", [1, 2]),
        ("FETCH FIRST ROW ONLY", [1]),
        ("FETCH FIRST 1 ROWS ONLY", [1]),
        ("FETCH FIRST ALL ROWS ONLY", [1, 2, 3, 4]),
        ("OFFSET 1 ROWS FETCH NEXT 2 ROWS ONLY", [2, 3]),
        ("OFFSET 3 FETCH FIRST 2 ROWS ONLY", [4]),
        ("LIMIT 2 OFFSET 1", [2, 3]),
        ("LIMIT 2 OFFSET 1 ROWS", [2, 3]),
        ("OFFSET 1 LIMIT 2", [2, 3]),
        ("FETCH FIRST 10 ROWS ONLY", [1, 2, 3, 4]),
        ("FETCH FIRST 0 ROWS ONLY", []),
    ],
)
def test_paging_clauses(tmp_path, clause, expected):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, f"SELECT n FROM t ORDER BY n {clause}") == [
            (n,) for n in expected
        ]
    finally:
        db.close()


def test_limit_all_keeps_every_row_without_an_order(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT count(*) FROM (SELECT n FROM t LIMIT ALL) s") == [
            (4,)
        ]
    finally:
        db.close()


def test_paging_works_inside_a_subquery(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "SELECT n FROM (SELECT n FROM t ORDER BY n OFFSET 1 ROWS "
            "FETCH NEXT 2 ROWS ONLY) s ORDER BY n",
        ) == [(2,), (3,)]
    finally:
        db.close()


def test_paging_applies_after_a_set_operation(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "SELECT n FROM t WHERE n < 2 UNION ALL SELECT n FROM t WHERE n > 3 "
            "ORDER BY n FETCH FIRST 1 ROWS ONLY",
        ) == [(1,)]
    finally:
        db.close()


def test_paging_applies_after_group_by(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine,
            "SELECT count(*) AS c FROM t GROUP BY n > 2 ORDER BY c "
            "FETCH FIRST 1 ROWS ONLY",
        ) == [(2,)]
    finally:
        db.close()


def test_paging_applies_to_a_values_list(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(
            engine, "VALUES (1), (2), (3) ORDER BY 1 DESC FETCH FIRST 2 ROWS ONLY"
        ) == [(3,), (2,)]
    finally:
        db.close()


def test_a_paged_vector_search_keeps_its_order(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        rows = _rows(
            engine,
            "SELECT id FROM t ORDER BY v <-> ARRAY[1, 0] LIMIT 2",
        )
        assert [row[0] for row in rows] == ["k1", "k4"]
        rows = _rows(
            engine,
            "SELECT id FROM t ORDER BY v <-> ARRAY[1, 0] "
            "OFFSET 1 ROWS FETCH NEXT 1 ROWS ONLY",
        )
        assert [row[0] for row in rows] == ["k4"]
    finally:
        db.close()


def test_fetch_with_ties_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(
            engine, "SELECT n FROM t ORDER BY n FETCH FIRST 2 ROWS WITH TIES"
        )
        assert error.code == "0A000"
        assert "WITH TIES" in str(error)
    finally:
        db.close()


@pytest.mark.parametrize(
    "clause",
    [
        "FETCH FIRST",
        "FETCH SECOND 2 ROWS ONLY",
        "FETCH FIRST 2 ONLY",
        "FETCH FIRST 2 ROWS",
        "FETCH FIRST 2 ROWS ONLYS",
    ],
)
def test_malformed_fetch_is_a_syntax_error(tmp_path, clause):
    db, engine = _engine(tmp_path)
    try:
        assert _error(engine, f"SELECT n FROM t ORDER BY n {clause}").code == "42601"
    finally:
        db.close()


def test_a_bound_fetch_count_is_used(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError):
            engine.execute("SELECT n FROM t ORDER BY n FETCH FIRST $1 ROWS ONLY")
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_limit_all_is_refused_outside_postgres(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        error = _error(engine, "SELECT n FROM t ORDER BY n LIMIT ALL")
        assert error.code == "42601"
        assert "LIMIT ALL is not supported" in str(error)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_fetch_is_refused_outside_postgres(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        error = _error(engine, "SELECT n FROM t ORDER BY n FETCH FIRST 2 ROWS ONLY")
        assert error.code == "42601"
        assert "FETCH is not supported" in str(error)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_offset_rows_is_refused_outside_postgres(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        error = _error(engine, "SELECT n FROM t ORDER BY n OFFSET 1 ROWS")
        assert error.code == "42601"
        assert "trailing input" in str(error)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_the_plain_limit_and_offset_still_work(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        assert _rows(engine, "SELECT n FROM t ORDER BY n LIMIT 2 OFFSET 1") == [
            (2,),
            (3,),
        ]
    finally:
        db.close()


def test_the_mysql_comma_form_is_still_mysql_only(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        assert _rows(engine, "SELECT n FROM t ORDER BY n LIMIT 1, 2") == [(2,), (3,)]
    finally:
        db.close()
    db, engine = _engine(tmp_path / "pg")
    try:
        error = _error(engine, "SELECT n FROM t ORDER BY n LIMIT 1, 2")
        assert error.code == "42601"
    finally:
        db.close()


def test_a_non_integer_fetch_count_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "SELECT n FROM t ORDER BY n FETCH FIRST 'x' ROWS ONLY")
        assert error.code in {"42601", "22P02", "42804"}
    finally:
        db.close()


def test_paging_without_a_where_or_order_clause(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT n FROM t FETCH FIRST 1 ROWS ONLY") == [(1,)]
        assert _rows(engine, "SELECT n FROM t OFFSET 1 ROWS") == [(2,), (3,), (4,)]
        assert _rows(engine, "SELECT n FROM t LIMIT ALL") == [
            (1,),
            (2,),
            (3,),
            (4,),
        ]
    finally:
        db.close()


def test_a_table_alias_still_works_next_to_paging(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, "SELECT d.n FROM t AS d FETCH FIRST 1 ROWS ONLY") == [
            (1,)
        ]
        assert _rows(engine, "SELECT d.n FROM t d LIMIT 1") == [(1,)]
    finally:
        db.close()


def test_fetch_before_offset_follows_the_standard_order(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(
            engine, "SELECT n FROM t FETCH FIRST 1 ROWS ONLY OFFSET 1"
        )
        assert error.code == "42601"
    finally:
        db.close()


def test_a_negative_fetch_count_is_refused(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        error = _error(engine, "SELECT n FROM t FETCH FIRST -1 ROWS ONLY")
        assert error.code == "42601"
        assert "negative" in str(error)
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, expected",
    [
        ("SELECT 1 AS only", [(1,)]),
        ("SELECT 1 AS next", [(1,)]),
        ("SELECT 1 AS first", [(1,)]),
        ("SELECT count(*) AS ties FROM t", [(4,)]),
        ("SELECT count(*) AS fetch FROM t", [(4,)]),
        ("SELECT n AS only FROM t ORDER BY n LIMIT 1", [(1,)]),
    ],
)
def test_the_paging_words_are_not_reserved(tmp_path, sql, expected):
    db, engine = _engine(tmp_path)
    try:
        assert _rows(engine, sql) == expected
    finally:
        db.close()
