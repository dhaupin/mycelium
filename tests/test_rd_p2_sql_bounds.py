"""Break-hunt regressions for SQL bounds, parser robustness, and output caps.

These tests describe the expected SQL-error behavior on the T237 R10 / T238 /
T239 / T241 surfaces. Run from the staging-rnd worktree:

    python3 -m pytest -q tests/test_rd_p2_sql_bounds.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tracemalloc
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError, parse
from mycelium_ext.connectors.http_api_server import HttpApiServer


@pytest.fixture
def engines(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "rd-sql-bounds.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        catalog = Catalog.from_store(db)
        yield {
            dialect: Engine(db, catalog, dialect=dialect)
            for dialect in ("postgres", "mysql", "sqlite")
        }
    finally:
        db.close()


@pytest.mark.parametrize(
    ("dialect", "sql"),
    [
        ("postgres", "SELECT repeat('x', 1e309)"),
        ("postgres", "SELECT lpad('a', 1e309, 'b')"),
        ("postgres", "SELECT rpad('a', 1e309, 'b')"),
        ("postgres", "SELECT left('abc', 1e309)"),
        ("postgres", "SELECT right('abc', 1e309)"),
        ("postgres", "SELECT substr('abc', 1, 1e309)"),
        ("postgres", "SELECT round(1.5, 1e309)"),
        ("postgres", "SELECT split_part('a,b', ',', 1e309)"),
        ("postgres", "SELECT to_hex(1e309)"),
        ("postgres", "SELECT format_type(1e309, 'int')"),
        ("postgres", "SELECT * FROM generate_series(1, 1e309, 1)"),
        ("postgres", "SELECT * FROM generate_series(1e309, 1e309, 1)"),
        ("mysql", "SELECT space(1e309)"),
        ("mysql", "SELECT sha2('x', 1e309)"),
        ("mysql", "SELECT locate('a', 'abc', 1e309)"),
        ("mysql", "SELECT elt(1e309, 'a', 'b')"),
        ("mysql", "SELECT format(1.23, 1e309)"),
        ("sqlite", "SELECT zeroblob(1e309)"),
    ],
)
def test_nonfinite_numeric_arguments_raise_sql_error(engines, dialect, sql):
    with pytest.raises((SQLError, SQLSyntaxError)):
        engines[dialect].execute(sql)


def test_generate_series_nonfinite_step_never_returns_nan(engines):
    with pytest.raises((SQLError, SQLSyntaxError)):
        engines["postgres"].execute(
            "SELECT * FROM generate_series(1, 10, 1e309)"
        )


def test_huge_integer_literal_raises_sql_error(engines):
    with pytest.raises((SQLError, SQLSyntaxError)):
        parse("SELECT " + "9" * 5000, "postgres")


def test_huge_format_width_raises_sql_error(engines):
    sql = "SELECT format('%" + "9" * 5000 + "s', 'a')"
    with pytest.raises((SQLError, SQLSyntaxError)):
        engines["postgres"].execute(sql)


def _accept_sql_error_or_result(engine, sql):
    try:
        return engine.execute(sql)
    except (SQLError, SQLSyntaxError):
        return None
    except RecursionError as error:
        pytest.fail(f"raw RecursionError escaped SQL execution: {error}")


def test_deep_binary_chain_does_not_leak_recursion_error(engines):
    result = _accept_sql_error_or_result(
        engines["postgres"], "SELECT " + "+".join(["1"] * 1000)
    )
    if result is not None:
        assert result.rows == ((1000,),)


def test_deep_boolean_and_concat_chains_do_not_leak_recursion_error(engines):
    for expression in (
        " AND ".join(["1"] * 1000),
        " OR ".join(["1"] * 1000),
        " || ".join(["'x'"] * 1000),
    ):
        _accept_sql_error_or_result(
            engines["postgres"], "SELECT " + expression
        )


def test_deep_subquery_and_derived_table_nesting_do_not_leak_recursion_error(
    engines,
):
    _accept_sql_error_or_result(
        engines["postgres"],
        "SELECT " + "(SELECT " * 160 + "1" + ")" * 160,
    )
    _accept_sql_error_or_result(
        engines["postgres"],
        "SELECT * FROM (" * 210 + "SELECT 1" + ") AS t" * 210,
    )


def test_deep_json_table_nested_columns_do_not_leak_recursion_error(engines):
    column = "n INT PATH '$'"
    for _ in range(1000):
        column = "NESTED PATH '$' COLUMNS (" + column + ")"
    sql = "SELECT * FROM JSON_TABLE('{}', '$' COLUMNS (" + column + ")) jt"
    try:
        parse(sql, "mysql")
    except (SQLError, SQLSyntaxError):
        pass
    except RecursionError as error:
        pytest.fail(f"raw RecursionError escaped JSON_TABLE parse: {error}")


def test_join_row_cap_is_not_bypassed_by_limit(engines, monkeypatch):
    from mycelium_ext.adapters.sql import executor

    monkeypatch.setattr(executor, "MAX_JOIN_ROWS", 100)
    with pytest.raises(SQLError, match="exceed"):
        engines["postgres"].execute(
            "SELECT * FROM generate_series(1, 20) a "
            "CROSS JOIN generate_series(1, 20) b LIMIT 1000"
        )


@pytest.mark.parametrize(
    ("dialect", "sql"),
    [
        (
            "postgres",
            "SELECT concat(repeat('x', 1000000), repeat('x', 1000000))",
        ),
        (
            "postgres",
            "SELECT repeat('x', 1000000) || repeat('x', 1000000)",
        ),
        (
            "postgres",
            "SELECT replace(repeat('x', 1000), 'x', repeat('y', 1001))",
        ),
        (
            "postgres",
            "SELECT regexp_replace(repeat('x', 1001), 'x', repeat('y', 1001), 'g')",
        ),
        ("mysql", "SELECT format(1.23, 2000000)"),
    ],
)
def test_string_output_cap_not_bypassed_by_composition(
    engines, dialect, sql
):
    with pytest.raises(SQLError, match="too large"):
        engines[dialect].execute(sql)


def test_output_cap_is_checked_before_format_allocation(engines):
    tracemalloc.start()
    try:
        with pytest.raises(SQLError, match="too large"):
            engines["postgres"].execute("SELECT format('%.2000000f', 1.0)")
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 1_500_000, f"format allocated {peak} bytes before cap check"


def test_output_cap_is_checked_before_string_agg_allocation(engines):
    tracemalloc.start()
    try:
        with pytest.raises(SQLError, match="too large"):
            engines["postgres"].execute(
                "SELECT string_agg(repeat('x', 1000000), '') "
                "FROM generate_series(1, 5)"
            )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 3_000_000, (
        f"string_agg allocated {peak} bytes before cap check"
    )


def test_regexp_replace_backtracking_is_bounded():
    root = Path(__file__).resolve().parents[1]
    code = (
        "from mycelium_ext.adapters.sql.executor import _regexp_replace\n"
        "try:\n"
        "    _regexp_replace('a' * 28 + '!', '(a+)+$', 'x')\n"
        "except Exception:\n"
        "    pass\n"
    )
    try:
        subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            check=True,
            timeout=3,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(
            "regexp_replace backtracking exceeded 3 s on a 29-char input"
        )


def test_unpushable_where_with_limit_scans_past_nonmatching_rows(engines):
    engine = engines["postgres"]
    engine.execute("CREATE TABLE t (id TEXT PRIMARY KEY, a TEXT)")
    for index in range(10):
        value = f"x{index}" if index < 5 else f"A{index}"
        engine.execute(f"INSERT INTO t (id, a) VALUES ('k{index}', '{value}')")
    assert engine.execute(
        "SELECT id FROM t WHERE LOWER(a) LIKE 'a%' ORDER BY id LIMIT 2"
    ).rows == (("k5",), ("k6",))
    assert engine.execute(
        "SELECT id FROM t WHERE LOWER(a) LIKE 'a%' LIMIT 2"
    ).rows == (("k5",), ("k6",))
    assert engine.execute(
        "SELECT id FROM t WHERE a LIKE 'A%' LIMIT 2"
    ).rows == (("k5",), ("k6",))


def test_parse_cache_only_stores_immutable_ast(engines, monkeypatch):
    from mycelium_ext.adapters.sql import executor

    engine = engines["postgres"]
    statement = engine._parse_cached("SELECT 1")
    assert executor._ast_is_immutable(statement)
    assert engine._parse_cached("SELECT 1") is statement

    mutable = {"select": 1}
    calls = []

    def fake_parse(sql, adapter):
        calls.append(sql)
        return mutable

    engine._parse_cache.clear()
    engine._shape_cache.clear()
    engine._parse_cache_bytes = 0
    monkeypatch.setattr(executor, "parse", fake_parse)
    assert engine._parse_cached("SELECT 1") is mutable
    assert engine._parse_cached("SELECT 1") is mutable
    assert len(calls) == 2
    assert engine._parse_cache == {}
    assert engine._shape_cache == {}


def test_http_overflow_returns_sql_error_not_500(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "rd-http-bounds.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    server = HttpApiServer(db, host="127.0.0.1", port=0)
    server.start()
    try:
        payload = json.dumps({"sql": "SELECT repeat('x', 1e309)"}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/v1/query",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as info:
            urllib.request.urlopen(request, timeout=5)
        body = json.loads(info.value.read())
        assert info.value.code == 400
        assert body["error"]["code"] != "XX000"
    finally:
        server.stop()
        db.close()
