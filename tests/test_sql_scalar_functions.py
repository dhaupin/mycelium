"""Cross-dialect scalar function and operator semantics."""

from __future__ import annotations

import re

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import (
    Engine,
    SQLError,
    _json_load,
    _json_text,
    _value_key,
)
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture()
def engines(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "scalar.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        yield {
            name: Engine(db, Catalog.from_store(db), dialect=name)
            for name in ("postgres", "mysql", "sqlite")
        }
    finally:
        db.close()


def _value(engine, sql):
    return engine.execute("SELECT " + sql).rows[0][0]


def test_math_functions_across_dialects(engines):
    for engine in engines.values():
        assert _value(engine, "abs(-5)") == 5
        assert _value(engine, "abs(-5.5)") == 5.5
        assert _value(engine, "ceil(1.2)") == 2
        assert _value(engine, "ceiling(1.2)") == 2
        assert _value(engine, "floor(1.8)") == 1
        assert _value(engine, "round(1.2345, 2)") == 1.23
        assert _value(engine, "round(2.5)") == 3
        assert _value(engine, "round(-2.5)") == -3
        assert _value(engine, "sqrt(9)") == 3
        assert _value(engine, "power(2, 3)") == 8
        assert _value(engine, "pow(2, 3)") == 8
        assert _value(engine, "mod(7, 2)") == 1
        assert _value(engine, "mod(-7, 2)") == -1
        assert _value(engine, "sign(-3)") == -1
        assert _value(engine, "sign(0)") == 0


def test_math_function_null_and_error_paths(engines):
    for engine in engines.values():
        assert _value(engine, "abs(NULL)") is None
        assert _value(engine, "round(NULL, 2)") is None
        assert _value(engine, "mod(NULL, 2)") is None
    assert _value(engines["mysql"], "sqrt(-1)") is None
    assert _value(engines["sqlite"], "sqrt(-1)") is None
    with pytest.raises(SQLError, match="square root"):
        _value(engines["postgres"], "sqrt(-1)")


def test_substring_negative_offsets_follow_the_dialect(engines):
    assert _value(engines["postgres"], "substr('abcdef', -2)") == "abcdef"
    assert _value(engines["mysql"], "substr('abcdef', -2)") == "ef"
    assert _value(engines["sqlite"], "substr('abcdef', -2)") == "ef"
    assert _value(engines["postgres"], "substr('abcdef', -2, 3)") == ""
    assert _value(engines["mysql"], "substr('abcdef', -2, 3)") == "ef"
    assert _value(engines["sqlite"], "substr('abcdef', -2, 3)") == "ef"
    assert _value(engines["postgres"], "substr('abcdef', 0)") == "abcdef"
    assert _value(engines["mysql"], "substr('abcdef', 0)") == ""
    assert _value(engines["sqlite"], "substr('abcdef', 0)") == "abcdef"


def test_substring_negative_length_follows_the_dialect(engines):
    with pytest.raises(SQLError, match="negative substring length"):
        _value(engines["postgres"], "substr('abcdef', 1, -1)")
    assert _value(engines["mysql"], "substr('abcdef', 1, -1)") == ""
    assert _value(engines["sqlite"], "substr('abcdef', 1, -1)") == ""


def test_integer_casts_follow_the_dialect(engines):
    assert _value(engines["postgres"], "CAST(1.5 AS INTEGER)") == 2
    assert _value(engines["postgres"], "CAST(-1.5 AS INTEGER)") == -2
    with pytest.raises(SQLError, match="invalid input syntax"):
        _value(engines["postgres"], "CAST('1.5' AS INTEGER)")
    assert _value(engines["mysql"], "CAST(1.5 AS SIGNED)") == 2
    assert _value(engines["mysql"], "CAST(-1.5 AS SIGNED)") == -2
    assert _value(engines["mysql"], "CAST('1.5' AS SIGNED)") == 1
    assert _value(engines["mysql"], "CAST('-1.9' AS SIGNED)") == -1
    assert _value(engines["mysql"], "CAST('1e2' AS SIGNED)") == 1
    assert _value(engines["sqlite"], "CAST('1.5' AS INTEGER)") == 1


def test_postgres_rejects_numeric_truth_and_boolean_number_comparison(engines):
    with pytest.raises(SQLError, match="boolean"):
        _value(engines["postgres"], "TRUE = 1")
    with pytest.raises(SQLError, match="boolean"):
        engines["postgres"].execute("SELECT 1 WHERE 1")
    assert _value(engines["mysql"], "TRUE = 1") is True
    assert _value(engines["sqlite"], "TRUE = 1") is True


def test_deep_json_values_fail_closed():
    deep = []
    for _ in range(20_000):
        deep = [deep]
    assert _json_load("not-json") is None
    with pytest.raises(SQLError, match="too deeply nested"):
        _json_text(deep)
    assert _value_key(deep) is not None


def test_round_and_power_extremes_do_not_leak_python_errors(engines):
    assert _value(engines["postgres"], "round(1e308, 2)") == 1e308
    assert _value(engines["mysql"], "round(1e308, 2)") == 1e308
    assert _value(engines["sqlite"], "round(1e308, 2)") == 1e308
    assert _value(engines["sqlite"], "round(125, -1)") == 125.0
    assert _value(engines["postgres"], "round(125, -1)") == 130.0
    assert _value(engines["mysql"], "round(125, -1)") == 130.0
    assert _value(engines["postgres"], "power(1e308, 2)") == float("inf")
    assert _value(engines["sqlite"], "power(1e308, 2)") == float("inf")
    with pytest.raises(SQLError, match="out of range"):
        _value(engines["mysql"], "power(1e308, 2)")


def test_string_functions_across_dialects(engines):
    for engine in engines.values():
        assert _value(engine, "substr('abcdef', 2, 3)") == "bcd"
        assert _value(engine, "substring('abcdef', 2, 3)") == "bcd"
        assert _value(engine, "trim('  x  ')") == "x"
        assert _value(engine, "ltrim('  x  ')") == "x  "
        assert _value(engine, "rtrim('  x  ')") == "  x"
        assert _value(engine, "replace('abcabc', 'b', 'X')") == "aXcaXc"
        assert _value(engine, "replace('abc', '', 'X')") == "abc"
        assert _value(engine, "octet_length('é')") == 2
    assert _value(engines["postgres"], "substring('abcdef', 0, 3)") == "ab"
    assert _value(engines["sqlite"], "substring('abcdef', 0, 3)") == "ab"
    assert _value(engines["mysql"], "substring('abcdef', 0, 3)") == ""
    assert _value(engines["postgres"], "trim('xxaxx', 'x')") == "a"
    assert _value(engines["sqlite"], "trim('xxaxx', 'x')") == "a"
    with pytest.raises(SQLError):
        _value(engines["mysql"], "trim('xxaxx', 'x')")


def test_length_semantics_follow_the_dialect(engines):
    assert _value(engines["postgres"], "length('é')") == 1
    assert _value(engines["sqlite"], "length('é')") == 1
    assert _value(engines["mysql"], "length('é')") == 2
    assert _value(engines["mysql"], "char_length('é')") == 1
    assert _value(engines["postgres"], "char_length('é')") == 1


def test_like_wildcard_paths_match_the_general_matcher(engines):
    for engine in engines.values():
        assert _value(engine, "'abc' LIKE 'abc'") is True
        assert _value(engine, "'abc' LIKE 'a%'") is True
        assert _value(engine, "'abc' LIKE '%c'") is True
        assert _value(engine, "'abc' LIKE '%b%'") is True
        assert _value(engine, "'abc' LIKE 'a%c'") is True
        assert _value(engine, "'abc' LIKE 'a%c%'") is True
        assert _value(engine, "'abc' LIKE 'a%b%c'") is True
        assert _value(engine, "'abc' LIKE 'a%c%b'") is False
        assert _value(engine, "'abab' LIKE 'ab%ab'") is True
        assert _value(engine, "'a' LIKE 'a%a'") is False
        assert _value(engine, "'abc' LIKE 'a_c'") is True
        assert _value(engine, "'a%c' LIKE 'a!%c' ESCAPE '!'") is True
        assert _value(engine, "'abc' LIKE 'a!%c' ESCAPE '!'") is False


def test_current_temporal_functions(engines):
    for engine in engines.values():
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", _value(engine, "CURRENT_DATE"))
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2}", _value(engine, "CURRENT_TIME"))
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}",
            _value(engine, "CURRENT_TIMESTAMP"),
        )
    for name in ("postgres", "mysql"):
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}",
            _value(engines[name], "now()"),
        )
    assert _value(engines["postgres"], "date_trunc('day', '2026-01-02 03:04:05')") == (
        "2026-01-02 00:00:00"
    )
    assert _value(engines["postgres"], "date_trunc('month', '2026-01-02 03:04:05')") == (
        "2026-01-01 00:00:00"
    )


def test_sqlite_temporal_functions(engines):
    sqlite = engines["sqlite"]
    assert _value(sqlite, "date('2026-01-02')") == "2026-01-02"
    assert _value(sqlite, "date('2026-01-31', '+1 month')") == "2026-02-28"
    assert _value(sqlite, "datetime('2026-01-02 03:04:05', '+1 hour')") == (
        "2026-01-02 04:04:05"
    )
    assert _value(sqlite, "time('2026-01-02 03:04:05')") == "03:04:05"
    assert _value(sqlite, "julianday('2026-01-02')") == 2461042.5
    assert _value(sqlite, "unixepoch('2026-01-02')") == 1767312000
    assert _value(sqlite, "strftime('%Y-%m-%d', '2026-01-02 03:04:05')") == "2026-01-02"
    assert _value(sqlite, "strftime('%w %j', '2026-01-02')") == "5 002"
    assert _value(sqlite, "date('not-a-date')") is None


def test_left_right_padding_and_repeat(engines):
    assert _value(engines["postgres"], "left('abcdef', 3)") == "abc"
    assert _value(engines["postgres"], "right('abcdef', 3)") == "def"
    assert _value(engines["postgres"], "left('abcdef', -2)") == "abcd"
    assert _value(engines["postgres"], "right('abcdef', -2)") == "cdef"
    assert _value(engines["mysql"], "left('abcdef', -2)") == ""
    assert _value(engines["mysql"], "right('abcdef', -2)") == ""
    assert _value(engines["postgres"], "lpad('7', 3, '0')") == "007"
    assert _value(engines["postgres"], "rpad('7', 3, '0')") == "700"
    assert _value(engines["mysql"], "lpad('abcdef', 3, '0')") == "abc"
    assert _value(engines["mysql"], "rpad('7', 3, '0')") == "700"
    assert _value(engines["postgres"], "repeat('ab', 3)") == "ababab"
    assert _value(engines["mysql"], "repeat('ab', 0)") == ""
    assert _value(engines["postgres"], "reverse('abc')") == "cba"
    assert _value(engines["mysql"], "space(3)") == "   "
    assert _value(engines["mysql"], "ascii('A')") == 65
    assert _value(engines["mysql"], "char(65, 66)") == "AB"
    with pytest.raises(SQLError, match="does not exist"):
        _value(engines["sqlite"], "left('abcdef', 3)")
    with pytest.raises(SQLError, match="too large"):
        _value(engines["postgres"], "repeat('x', 1000001)")


def test_position_functions_follow_the_dialect(engines):
    assert _value(engines["postgres"], "strpos('abc', 'b')") == 2
    assert _value(engines["mysql"], "instr('abc', 'b')") == 2
    assert _value(engines["sqlite"], "instr('abc', 'b')") == 2
    assert _value(engines["mysql"], "instr('abc', '')") == 1
    assert _value(engines["postgres"], "strpos('abc', '')") == 1
    assert _value(engines["mysql"], "instr('abc', 'z')") == 0
    with pytest.raises(SQLError):
        _value(engines["postgres"], "instr('abc', 'b')")


def test_concat_keeps_dialect_null_semantics(engines):
    assert _value(engines["postgres"], "concat('a', NULL, 'b')") == "ab"
    assert _value(engines["sqlite"], "concat('a', NULL, 'b')") == "ab"
    assert _value(engines["mysql"], "concat('a', NULL, 'b')") is None
    for engine in engines.values():
        assert _value(engine, "concat_ws('-', 'a', NULL, 'b')") == "a-b"
        assert _value(engine, "concat_ws(NULL, 'a', 'b')") is None


def test_greatest_and_least_keep_dialect_null_semantics(engines):
    assert _value(engines["postgres"], "greatest(1, NULL, 3)") == 3
    assert _value(engines["postgres"], "least(1, NULL, 3)") == 1
    assert _value(engines["mysql"], "greatest(1, NULL, 3)") is None
    assert _value(engines["mysql"], "least(1, NULL, 3)") is None
    with pytest.raises(SQLError):
        _value(engines["sqlite"], "greatest(1, 3)")


def test_mysql_if_and_case_insensitive_like(engines):
    assert _value(engines["mysql"], "if(1 = 1, 'y', 'n')") == "y"
    assert _value(engines["mysql"], "if(0, 'y', 'n')") == "n"
    assert _value(engines["mysql"], "'abc' LIKE 'A%'") is True
    assert _value(engines["postgres"], "'abc' LIKE 'A%'") is False
    assert _value(engines["sqlite"], "'abc' LIKE 'A%'") is True


def test_null_safe_comparisons_are_dialect_specific(engines):
    assert _value(engines["postgres"], "1 IS DISTINCT FROM NULL") is True
    assert _value(engines["postgres"], "NULL IS DISTINCT FROM NULL") is False
    assert _value(engines["postgres"], "1 IS NOT DISTINCT FROM 1") is True
    assert _value(engines["sqlite"], "1 IS DISTINCT FROM NULL") is True
    assert _value(engines["mysql"], "1 <=> 1") is True
    assert _value(engines["mysql"], "NULL <=> NULL") is True
    assert _value(engines["mysql"], "NULL <=> 1") is False
    with pytest.raises(SQLSyntaxError):
        engines["postgres"].execute("SELECT 1 <=> 1")
    with pytest.raises(SQLSyntaxError):
        engines["mysql"].execute("SELECT 1 IS DISTINCT FROM 1")


def test_concat_operator_follows_dialect_precedence(engines):
    assert _value(engines["postgres"], "'a' || 'b'") == "ab"
    assert _value(engines["sqlite"], "'a' || 'b'") == "ab"
    assert _value(engines["mysql"], "'a' || 'b'") is False
    assert _value(engines["mysql"], "1 || 2") is True
    with pytest.raises(SQLError):
        _value(engines["postgres"], "1 || 2")
    assert _value(engines["postgres"], "'a' || 'b' = 'ab'") is True


def test_modulo_truncates_toward_zero(engines):
    for engine in engines.values():
        assert _value(engine, "-7 % 2") == -1
        assert _value(engine, "7 % -2") == 1
        assert _value(engine, "-7.0 % 2") == -1.0
