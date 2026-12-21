"""``SELECT DISTINCT col ... ORDER BY col`` answered from the payload index.

The index keeps one posting list per distinct value, so the answer is the list
of values, sorted, with the ``NULL`` group placed by the dialect. Every case
here is compared with the row path, which scans and deduplicates.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

ROWS = 60

STATEMENTS = (
    "SELECT DISTINCT n FROM t ORDER BY n",
    "SELECT DISTINCT n FROM t ORDER BY n DESC",
    "SELECT DISTINCT n FROM t ORDER BY n LIMIT 2",
    "SELECT DISTINCT n FROM t ORDER BY n LIMIT 2 OFFSET 1",
    "SELECT DISTINCT n FROM t ORDER BY n LIMIT 0",
    "SELECT DISTINCT s FROM t ORDER BY s",
    "SELECT DISTINCT s FROM t ORDER BY s DESC",
    "SELECT DISTINCT s FROM t ORDER BY s LIMIT 2 OFFSET 1",
    "SELECT DISTINCT n AS x FROM t ORDER BY n LIMIT 3",
    "SELECT DISTINCT n FROM t WHERE s = 's1' ORDER BY n",
    "SELECT DISTINCT n FROM t WHERE n > 3 ORDER BY n DESC LIMIT 2",
    "SELECT DISTINCT n FROM t",
    "SELECT DISTINCT n FROM t LIMIT 3",
    "SELECT DISTINCT n, s FROM t ORDER BY n",
    "SELECT DISTINCT n FROM t ORDER BY s",
    "SELECT DISTINCT n FROM t ORDER BY n + 0",
    "SELECT DISTINCT id FROM t ORDER BY id LIMIT 3",
)


def build(path, rows=ROWS, index=True):
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{number:03d}" for number in range(rows)]
    vectors = [[1, 0, 0, 0]] * rows
    payloads = []
    for number in range(rows):
        if number % 7 == 0:
            payloads.append({"s": None})
            continue
        payloads.append({"n": number % 5, "s": f"s{number % 3}"})
    db.put_many(keys, vectors, payloads)
    if index:
        db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    return db, catalog


def answer(db, catalog, dialect, sql):
    engine = Engine(db, catalog, dialect=dialect)
    return [tuple(row) for row in engine.execute(sql).rows]


def scan_answer(db, catalog, dialect, sql):
    engine = Engine(db, catalog, dialect=dialect)
    engine._fast_distinct_values = lambda *args, **kwargs: None
    return [tuple(row) for row in engine.execute(sql).rows]


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
@pytest.mark.parametrize("sql", STATEMENTS)
def test_the_values_match_the_row_path(tmp_path, dialect, sql):
    db, catalog = build(tmp_path / f"{dialect}.npz")
    try:
        assert answer(db, catalog, dialect, sql) == scan_answer(
            db, catalog, dialect, sql
        )
    finally:
        db.close()


def test_the_values_are_sorted_and_distinct(tmp_path):
    db, catalog = build(tmp_path / "sorted.npz")
    try:
        rows = answer(db, catalog, "postgres", "SELECT DISTINCT n FROM t ORDER BY n")
    finally:
        db.close()
    values = [row[0] for row in rows]
    assert values == [0, 1, 2, 3, 4, None]
    assert len(values) == len(set(values))


def test_nulls_follow_the_dialect(tmp_path):
    db, catalog = build(tmp_path / "nulls.npz")
    try:
        postgres = answer(db, catalog, "postgres", "SELECT DISTINCT n FROM t ORDER BY n")
        mysql = answer(db, catalog, "mysql", "SELECT DISTINCT n FROM t ORDER BY n")
    finally:
        db.close()
    assert postgres[-1] == (None,)
    assert mysql[0] == (None,)


def test_an_unindexed_store_keeps_the_scan(tmp_path):
    db, catalog = build(tmp_path / "noindex.npz", index=False)
    try:
        engine = Engine(db, catalog, dialect="postgres")
        calls = []
        original = engine._fast_distinct_values

        def traced(*args, **kwargs):
            calls.append(original(*args, **kwargs))
            return calls[-1]

        engine._fast_distinct_values = traced
        rows = engine.execute("SELECT DISTINCT n FROM t ORDER BY n").rows
    finally:
        db.close()
    assert len(rows) == 6
    assert calls and calls[0] is None


def test_a_key_or_vector_column_keeps_the_scan(tmp_path):
    db, catalog = build(tmp_path / "keycol.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        for sql in (
            "SELECT DISTINCT id FROM t ORDER BY id LIMIT 3",
            "SELECT DISTINCT v FROM t ORDER BY v LIMIT 3",
        ):
            statement = engine._parse_cached(sql)
            table = engine._table("t")
            plan = engine._plan_for(statement, table, {}) if hasattr(
                engine, "_plan_for"
            ) else None
            if plan is None:
                continue
            assert (
                engine._fast_distinct_values(statement, table, db, plan, {}, None)
                is None
            )
    finally:
        db.close()


def test_two_canonical_values_that_compare_equal_keep_the_scan(tmp_path):
    """``1`` and ``1.0`` are distinct values that sort as equal."""
    db = MyceliumDB.open(
        tmp_path / "equal.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:03d}" for number in range(6)]
    db.put_many(
        keys,
        [[1, 0, 0, 0]] * 6,
        [{"n": 1}, {"n": 1.0}, {"n": 2}, {"n": 2.0}, {"n": 3}, {"n": 3.0}],
    )
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    try:
        sql = "SELECT DISTINCT n FROM t ORDER BY n"
        assert answer(db, catalog, "postgres", sql) == scan_answer(
            db, catalog, "postgres", sql
        )
    finally:
        db.close()


def test_the_command_tag_counts_the_rows(tmp_path):
    """The row path reports ``SELECT n``, so the index answer must too."""
    db, catalog = build(tmp_path / "tag.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        result = engine.execute("SELECT DISTINCT n FROM t ORDER BY n")
        page = engine.execute("SELECT DISTINCT n FROM t ORDER BY n LIMIT 2")
    finally:
        db.close()
    assert result.tag == f"SELECT {len(result.rows)}"
    assert page.tag == "SELECT 2"
