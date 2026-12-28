"""GROUP BY GROUPING SETS / ROLLUP / CUBE and GROUPING() (T442-SQL-T0HGS)."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

ROWS = (
    ["a", "b", "c", "d"],
    [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0], [0.5, 0.5]],
    [
        {"n": 1, "tenant": "x", "region": "east"},
        {"n": 2, "tenant": "x", "region": "west"},
        {"n": 3, "tenant": "y", "region": "east"},
        {"n": 4, "tenant": "y", "region": "east"},
    ],
)


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "grouping.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(*ROWS)
    engine = Engine(
        db,
        Catalog.from_store(db, table="documents", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


def _rows(engine, sql):
    result = engine.execute(sql)
    return [column.name for column in result.columns], result.rows


def test_rollup_adds_subtotals_and_a_grand_total(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        names, rows = _rows(
            engine,
            "SELECT tenant, region, sum(n) AS s FROM documents"
            " GROUP BY ROLLUP (tenant, region) ORDER BY tenant, region",
        )
        assert names == ["tenant", "region", "s"]
        assert rows == (
            ("x", "east", 1),
            ("x", "west", 2),
            ("x", None, 3),
            ("y", "east", 7),
            ("y", None, 7),
            (None, None, 10),
        )
    finally:
        db.close()


def test_cube_reports_every_subset(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, region, sum(n) AS s FROM documents"
            " GROUP BY CUBE (tenant, region) ORDER BY tenant, region",
        )
        assert rows == (
            ("x", "east", 1),
            ("x", "west", 2),
            ("x", None, 3),
            ("y", "east", 7),
            ("y", None, 7),
            (None, "east", 8),
            (None, "west", 2),
            (None, None, 10),
        )
    finally:
        db.close()


def test_grouping_sets_name_each_set(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, region, sum(n) AS s FROM documents"
            " GROUP BY GROUPING SETS ((tenant, region), (tenant), ())"
            " ORDER BY tenant, region",
        )
        assert rows == (
            ("x", "east", 1),
            ("x", "west", 2),
            ("x", None, 3),
            ("y", "east", 7),
            ("y", None, 7),
            (None, None, 10),
        )
    finally:
        db.close()


def test_grouping_reports_the_missing_columns(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, region, GROUPING(tenant, region) AS g, sum(n) AS s"
            " FROM documents GROUP BY CUBE (tenant, region)"
            " ORDER BY g, tenant, region",
        )
        assert rows == (
            ("x", "east", 0, 1),
            ("x", "west", 0, 2),
            ("y", "east", 0, 7),
            ("x", None, 1, 3),
            ("y", None, 1, 7),
            (None, "east", 2, 8),
            (None, "west", 2, 2),
            (None, None, 3, 10),
        )
    finally:
        db.close()


def test_grouping_is_zero_for_a_plain_group_by(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, GROUPING(tenant) AS g FROM documents"
            " GROUP BY tenant ORDER BY tenant",
        )
        assert rows == (("x", 0), ("y", 0))
    finally:
        db.close()


def test_a_plain_column_and_a_rollup_combine(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, region, sum(n) AS s FROM documents"
            " GROUP BY region, ROLLUP (tenant) ORDER BY region, tenant",
        )
        assert rows == (
            ("x", "east", 1),
            ("y", "east", 7),
            (None, "east", 8),
            ("x", "west", 2),
            (None, "west", 2),
        )
    finally:
        db.close()


def test_having_filters_grouping_set_rows(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, sum(n) AS s FROM documents"
            " GROUP BY ROLLUP (tenant) HAVING sum(n) > 2 ORDER BY tenant",
        )
        assert rows == (("x", 3), ("y", 7), (None, 10))
    finally:
        db.close()


def test_order_by_sorts_grouping_set_rows(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, sum(n) AS s FROM documents"
            " GROUP BY ROLLUP (tenant) ORDER BY s DESC, tenant",
        )
        assert rows == ((None, 10), ("y", 7), ("x", 3))
    finally:
        db.close()


def test_an_aggregate_only_grouping_set_returns_one_row(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine, "SELECT sum(n) AS s FROM documents GROUP BY GROUPING SETS (())"
        )
        assert rows == ((10,),)
    finally:
        db.close()


def test_duplicate_grouping_sets_are_collapsed(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, sum(n) AS s FROM documents"
            " GROUP BY GROUPING SETS ((tenant), (tenant)) ORDER BY tenant",
        )
        assert rows == (("x", 3), ("y", 7))
    finally:
        db.close()


def test_mysql_with_rollup_matches_the_rollup_construct(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        _, rows = _rows(
            engine,
            "SELECT tenant, sum(n) AS s FROM documents"
            " GROUP BY tenant WITH ROLLUP ORDER BY s",
        )
        assert rows == (("x", 3), ("y", 7), (None, 10))
    finally:
        db.close()


def test_sqlite_rejects_grouping_sets(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT tenant, sum(n) FROM documents GROUP BY ROLLUP (tenant)"
            )
        assert "not supported by the sqlite dialect" in str(excinfo.value)
    finally:
        db.close()


def test_sqlite_rejects_with_rollup(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT tenant, sum(n) FROM documents GROUP BY tenant WITH ROLLUP"
            )
        assert "not supported by the sqlite dialect" in str(excinfo.value)
    finally:
        db.close()


def test_grouping_needs_a_grouped_column(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT GROUPING(region) FROM documents GROUP BY ROLLUP (tenant)"
            )
        assert excinfo.value.code == "42803"
    finally:
        db.close()


def test_grouping_needs_grouping_sets(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT GROUPING(tenant) FROM documents")
        assert excinfo.value.code == "42803"
    finally:
        db.close()


def test_a_omitted_column_is_not_selectable_outside_a_grouping_set(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute(
                "SELECT id, sum(n) FROM documents GROUP BY ROLLUP (tenant)"
            )
        assert excinfo.value.code == "42803"
    finally:
        db.close()


def test_grouping_sets_work_inside_a_cte(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        _, rows = _rows(
            engine,
            "WITH totals AS (SELECT tenant, sum(n) AS s FROM documents"
            " GROUP BY ROLLUP (tenant))"
            " SELECT count(*) AS c, sum(s) AS total FROM totals",
        )
        assert rows == ((3, 20),)
    finally:
        db.close()
