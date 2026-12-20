"""SQLite GLOB: the matcher, the dialect gate, and the key range it names."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import (
    Engine,
    _glob,
    _glob_prefix_literal,
)


@pytest.mark.parametrize(
    ("value", "pattern", "expected"),
    [
        ("s001", "s*", True),
        ("s001", "*", True),
        ("s001", "*1", True),
        ("s001", "s00?", True),
        ("s001", "s0?", False),
        ("s001", "s[0-9]01", True),
        ("s001", "s[^0-9]01", False),
        ("s001", "s[0-2]01", True),
        ("s001", "S*", False),
        ("S001", "s*", False),
        ("abc", "a*c", True),
        ("ac", "a*c", True),
        ("abc", "a*d", False),
        ("a]b", "a[]]b", True),
        ("a-b", "a[b-]b", True),
        ("abc", "ab", False),
        ("", "*", True),
        ("", "?", False),
        ("abc", "a[b", False),
        ("a[b", "a[b", False),
    ],
)
def test_glob_matcher(value, pattern, expected):
    assert _glob(value, pattern) is expected


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("abc*", ("abc", "prefix")),
        ("abc", ("abc", "exact")),
        ("a*c", None),
        ("a?c", None),
        ("a[c*", None),
        ("*", None),
        ("abc*def", None),
    ],
)
def test_glob_prefix_literal(pattern, expected):
    assert _glob_prefix_literal(pattern) == expected


def open_parts(path, dialect="sqlite"):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    vector = ", embedding BLOB" if dialect == "sqlite" else ""
    engine.execute(
        "CREATE TABLE parts ("
        f"sku TEXT, region TEXT, name TEXT, qty INTEGER{vector}, "
        "PRIMARY KEY (sku, region))"
    )
    return db, engine


def fill_parts(engine):
    for sku, region, name in (
        ("s001", "r0", "a"),
        ("s001", "r1", "b"),
        ("s002", "r0", "c"),
        ("S003", "r0", "upper"),
        ("t001", "r0", "d"),
    ):
        engine.execute(
            "INSERT INTO parts (sku, region, name, qty, embedding) VALUES "
            "(?, ?, ?, 1, '[1,0]')",
            [sku, region, name],
        )


@pytest.fixture()
def parts(tmp_path):
    db, engine = open_parts(tmp_path / "glob.npz")
    fill_parts(engine)
    try:
        yield db, engine
    finally:
        db.close()


def test_glob_is_case_sensitive_while_like_folds(parts):
    _db, engine = parts
    assert engine.execute(
        "SELECT name FROM parts WHERE sku GLOB 'S*'"
    ).rows == (("upper",),)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku LIKE 'S%' ORDER BY name"
    ).rows == (("a",), ("b",), ("c",), ("upper",))


def test_glob_operators_match_sqlite(parts):
    _db, engine = parts
    assert engine.execute(
        "SELECT name FROM parts WHERE sku GLOB 's00[12]' ORDER BY name"
    ).rows == (("a",), ("b",), ("c",))
    assert engine.execute(
        "SELECT name FROM parts WHERE sku GLOB 's00?' ORDER BY name"
    ).rows == (("a",), ("b",), ("c",))
    assert engine.execute(
        "SELECT count(*) FROM parts WHERE sku GLOB 's00[^1]'"
    ).rows == ((1,),)


def test_not_glob_and_a_parameterized_pattern(parts):
    _db, engine = parts
    assert engine.execute(
        "SELECT name FROM parts WHERE sku NOT GLOB 's*' ORDER BY name"
    ).rows == (("d",), ("upper",))
    assert engine.execute(
        "SELECT name FROM parts WHERE sku GLOB ?", ["s002*"]
    ).rows == (("c",),)


def test_glob_prefix_reads_a_key_range(parts):
    _db, engine = parts
    calls = []
    original = Engine._key_like_rows

    def spy(self, table, names, literal, *args, **kwargs):
        calls.append((tuple(names), literal))
        return original(self, table, names, literal, *args, **kwargs)

    engine._key_like_rows = spy.__get__(engine)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku GLOB 's001*' ORDER BY region"
    ).rows == (("a",), ("b",))
    assert calls == [((), "s001")]


def test_glob_without_a_wildcard_reads_the_exact_key(parts):
    _db, engine = parts
    calls = []
    original = Engine._key_like_rows

    def spy(self, *args, **kwargs):
        calls.append(True)
        return original(self, *args, **kwargs)

    engine._key_like_rows = spy.__get__(engine)
    assert engine.execute(
        "SELECT name FROM parts WHERE sku GLOB 's001' ORDER BY region"
    ).rows == (("a",), ("b",))
    assert calls == []


@pytest.mark.parametrize(
    ("pattern", "count"),
    [("*001", 3), ("s0?1*", 2), ("s00[12]*", 3), ("s*1", 2)],
)
def test_glob_with_a_wildcard_inside_scans(parts, pattern, count):
    _db, engine = parts
    calls = []
    original = Engine._key_like_rows

    def spy(self, *args, **kwargs):
        calls.append(True)
        return original(self, *args, **kwargs)

    engine._key_like_rows = spy.__get__(engine)
    assert engine.execute(
        f"SELECT count(*) FROM parts WHERE sku GLOB '{pattern}'"
    ).rows == ((count,),)
    assert calls == []


def test_glob_prefix_declines_when_it_covers_the_table(tmp_path):
    db, engine = open_parts(tmp_path / "glob_dense.npz")
    try:
        for index in range(200):
            engine.execute(
                "INSERT INTO parts (sku, region, name, qty, embedding) VALUES "
                "(?, 'r0', ?, ?, '[1,0]')",
                [f"s{index:04d}", f"n{index}", index],
            )
        results = []
        original = Engine._key_like_rows

        def spy(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            results.append(result)
            return result

        engine._key_like_rows = spy.__get__(engine)
        assert engine.execute(
            "SELECT count(*) FROM parts WHERE sku GLOB 's*'"
        ).rows == ((200,),)
        assert results == [None]
    finally:
        db.close()


def test_glob_on_a_trailing_key_column_scans(parts):
    _db, engine = parts
    calls = []
    original = Engine._key_like_rows

    def spy(self, *args, **kwargs):
        calls.append(True)
        return original(self, *args, **kwargs)

    engine._key_like_rows = spy.__get__(engine)
    assert engine.execute(
        "SELECT count(*) FROM parts WHERE region GLOB 'r*'"
    ).rows == ((5,),)
    assert calls == []


def test_glob_leading_equality_composes(parts):
    _db, engine = parts
    assert engine.execute(
        "SELECT name FROM parts WHERE sku = 's001' AND region GLOB 'r*' "
        "ORDER BY region"
    ).rows == (("a",), ("b",))


@pytest.mark.parametrize("dialect", ["postgres", "mysql"])
def test_other_dialects_reject_glob(tmp_path, dialect):
    db, engine = open_parts(tmp_path / f"glob_{dialect}.npz", dialect=dialect)
    try:
        with pytest.raises(Exception) as excinfo:
            engine.execute("SELECT count(*) FROM parts WHERE sku GLOB 's*'")
        assert "GLOB is not supported" in str(excinfo.value)
    finally:
        db.close()
