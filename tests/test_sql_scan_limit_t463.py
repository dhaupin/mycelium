"""T463-PERF-Y5D3C: filtered single-table SELECT LIMIT early-stop correctness."""

from __future__ import annotations

import pytest

from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors import get_connector


def _build_docs(tmp_path, dialect="sqlite", rows=60):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    db = MyceliumDB.open(
        tmp_path / f"docs-{dialect}.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog(), dialect=dialect)
    key_ddl = (
        "id SERIAL PRIMARY KEY"
        if dialect == "postgres"
        else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    )
    engine.execute(
        "CREATE TABLE docs ("
        f"{key_ddl}, tenant TEXT, n INTEGER, price REAL, s TEXT)"
    )
    values = []
    for index in range(rows):
        n = "NULL" if index % 11 == 0 else str((index * 7) % 23)
        price = "NULL" if index % 13 == 0 else str(index * 0.5)
        s = "NULL" if index % 17 == 0 else f"'name{index % 17:02d}'"
        values.append(f"({index}, 't{index % 5}', {n}, {price}, {s})")
    for start in range(0, len(values), 20):
        engine.execute(
            "INSERT INTO docs (id, tenant, n, price, s) VALUES "
            + ", ".join(values[start : start + 20])
        )
    return db, engine


def _full_rows(engine, sql):
    result = engine.execute(sql)
    return result.columns, result.rows


def _compare_limited(engine, where, limit, offset=0, *, order=""):
    base = f"SELECT id, tenant, n, price, s FROM docs WHERE {where}"
    if order:
        base += f" ORDER BY {order}"
    columns, full = _full_rows(engine, base)
    limit_sql = f"{base} LIMIT {limit}" + (f" OFFSET {offset}" if offset else "")
    result = engine.execute(limit_sql)
    assert result.columns == columns
    assert result.rows == full[offset : offset + limit]


@pytest.mark.parametrize("dialect", ["sqlite", "postgres", "mysql"])
def test_limited_residual_filters_match_full_scan(tmp_path, dialect):
    db, engine = _build_docs(tmp_path, dialect)
    try:
        cases = [
            ("n + 0 = 5", 5, 0),
            ("n + 0 >= 3 AND n + 0 < 18", 7, 3),
            ("n + 0 >= 3 AND n + 0 < 18", 10, 1000),
            ("s LIKE 'name0%'", 5, 0),
            ("price IS NULL", 4, 0),
            ("n + 0 >= 2 AND tenant <> 't3'", 6, 2),
            ("n + 0 = 1 OR s LIKE 'name0%'", 4, 0),
            ("n + 0 >= 3 AND n + 0 < 18", 1, 0),
            ("n + 0 >= 3 AND n + 0 < 18", 0, 0),
            ("n + 0 >= 3 AND n + 0 < 18", 1000, 0),
            ("n = 5", 4, 1),
            ("n >= 5 AND n < 12", 4, 0),
        ]
        for where, limit, offset in cases:
            _compare_limited(engine, where, limit, offset)
        _compare_limited(engine, "n + 0 >= 3", 1000, 0, order="id DESC")
        _compare_limited(engine, "n + 0 >= 3", 5, 2, order="s ASC, id ASC")
    finally:
        db.close()


def test_limit_zero_and_missing_matches(tmp_path):
    db, engine = _build_docs(tmp_path)
    try:
        result = engine.execute(
            "SELECT id, n FROM docs WHERE n + 0 >= 3 LIMIT 0"
        )
        assert result.rows == ()
        result = engine.execute(
            "SELECT id, n FROM docs WHERE n + 0 = -999 LIMIT 10 OFFSET 5"
        )
        assert result.rows == ()
    finally:
        db.close()


def test_fast_path_is_used_only_for_unpushed_simple_limited_scans(
    tmp_path, monkeypatch
):
    db, engine = _build_docs(tmp_path)
    calls = []
    original = Engine._scan_filtered_rows_limited

    def spy(self, *args, **kwargs):
        calls.append(kwargs.get("wanted"))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Engine, "_scan_filtered_rows_limited", spy)
    try:
        residual = engine.execute(
            "SELECT id, n FROM docs WHERE n + 0 >= 3 LIMIT 4 OFFSET 2"
        )
        assert len(residual.rows) == 4
        assert calls == [6]
        # A fully pushed-down filter uses the existing scan path.
        pushed = engine.execute("SELECT id, n FROM docs WHERE n = 5 LIMIT 2")
        assert len(pushed.rows) == 2
        assert calls == [6]
        # ORDER BY, DISTINCT, and aggregates keep their existing paths.
        engine.execute("SELECT id, n FROM docs WHERE n + 0 >= 3 ORDER BY id LIMIT 2")
        engine.execute("SELECT DISTINCT n FROM docs WHERE n + 0 >= 3 LIMIT 2")
        engine.execute("SELECT count(*) FROM docs WHERE n + 0 >= 3")
        assert calls == [6]
    finally:
        db.close()


def test_limited_filtered_scan_matches_full_scan_inside_transaction(tmp_path):
    session = get_connector("embedded").connect(tmp_path / "tx.npz", dim=2)
    try:
        session.execute(
            "CREATE TABLE docs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, tenant TEXT, n INTEGER, "
            "price REAL, s TEXT)"
        )
        for start in range(0, 40, 10):
            values = ", ".join(
                f"({i}, 't{i % 5}', {(i * 7) % 23}, {i * 0.5}, 'name{i:02d}')"
                for i in range(start, start + 10)
            )
            session.execute(
                "INSERT INTO docs (id, tenant, n, price, s) VALUES " + values
            )
        session.execute("BEGIN")
        session.execute(
            "INSERT INTO docs (id, tenant, n, price, s) "
            "VALUES (999, 't9', 3, 1.0, 'staged')"
        )
        session.execute("UPDATE docs SET n = 3 WHERE id = 1")
        session.execute("DELETE FROM docs WHERE id = 2")
        base = "SELECT id, n FROM docs WHERE n + 0 >= 3 AND n + 0 < 18"
        full = session.query(base).rows
        for limit, offset in ((3, 0), (5, 2), (50, 0), (1, 20)):
            sql = f"{base} LIMIT {limit} OFFSET {offset}"
            assert session.query(sql).rows == full[offset : offset + limit]
        session.execute("COMMIT")
        full = session.query(base).rows
        assert session.query(f"{base} LIMIT 4 OFFSET 1").rows == full[1:5]
    finally:
        session.close()


def test_multi_table_prefix_and_composite_like_tables(tmp_path):
    db, engine = _build_docs(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE other ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, tenant TEXT, n INTEGER, "
            "price REAL, s TEXT)"
        )
        engine.execute(
            "INSERT INTO other (id, tenant, n, price, s) "
            "VALUES (1, 'other', 3, 1.0, 'name03')"
        )
        _compare_limited(engine, "n + 0 >= 3 AND n + 0 < 18", 4, 2)
        result = engine.execute(
            "SELECT id, n FROM other WHERE n + 0 >= 3 LIMIT 5"
        )
        assert result.rows == ((1, 3),)
        # A table with a composite primary key also keeps exact limit order.
        engine.execute(
            "CREATE TABLE pair (a INTEGER, b INTEGER, v INTEGER, PRIMARY KEY (a, b))"
        )
        engine.execute(
            "INSERT INTO pair (a, b, v) VALUES "
            "(1, 1, 3), (1, 2, 4), (2, 1, 5), (2, 2, 6), (2, 3, 7)"
        )
        full = engine.execute("SELECT a, b, v FROM pair WHERE v + 0 >= 4").rows
        limited = engine.execute(
            "SELECT a, b, v FROM pair WHERE v + 0 >= 4 LIMIT 2 OFFSET 1"
        ).rows
        assert limited == full[1:3]
    finally:
        db.close()
