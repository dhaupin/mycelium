"""Cross-dialect scalar function and operator semantics."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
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
