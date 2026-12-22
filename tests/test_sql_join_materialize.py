"""Join materialization, limited-join streaming, and outer-WHERE reuse."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(path, dim):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


@pytest.fixture()
def engine(tmp_path):
    docs = _open(tmp_path / "docs.npz", 2)
    docs.put_many(
        [f"d{index:02d}" for index in range(42)],
        np.zeros((42, 2), dtype=np.float32),
        [
            {
                "n": index % 8,
                "grp": "missing" if index >= 40 else f"k{index % 4}",
                "tag": f"tag{index % 3}",
            }
            for index in range(42)
        ],
    )
    dims = _open(tmp_path / "dims.npz", 2)
    dims.put_many(
        [f"k{index}" for index in range(8)],
        np.zeros((8, 2), dtype=np.float32),
        [
            {
                "label": f"L{index}",
                "grp": f"k{index % 4}",
                "n": index,
                "weight": (index + 1) * 0.5,
            }
            for index in range(8)
        ],
    )
    catalog = Catalog.from_store(
        docs, table="documents", key="id", vector="embedding"
    )
    extra = Catalog.from_store(dims, table="dims", key="id", vector="embedding")
    catalog.add(replace(extra.table("dims"), db=dims))
    try:
        yield Engine(docs, catalog, dialect="sqlite")
    finally:
        dims.close()
        docs.close()


def _force_scan(sql, left="documents d", right="dims m"):
    left_name, left_alias = left.split()
    right_name, right_alias = right.split()
    return sql.replace(
        f"FROM {left_name} {left_alias}",
        f"FROM (SELECT * FROM {left_name}) {left_alias}",
    ).replace(
        f"JOIN {right_name} {right_alias}",
        f"JOIN (SELECT * FROM {right_name}) {right_alias}",
    )


def _force_rows(engine, sql, left="documents d", right="dims m"):
    return engine.execute(_force_scan(sql, left, right)).rows


def test_limited_inner_join_streams_and_matches_forced(engine, monkeypatch):
    sql = (
        "SELECT d.id, m.label FROM documents d JOIN dims m "
        "ON d.grp = m.id LIMIT 5"
    )
    statement = engine._parse_cached(sql)
    streamed = engine._limited_join_rows(
        statement, statement.from_item, {}, [], 5, 0, None
    )
    assert streamed is not None
    assert len(streamed[0]) == 5

    expected = _force_rows(engine, sql)
    monkeypatch.setattr(
        engine,
        "_hash_join",
        lambda *args, **kwargs: pytest.fail("streaming join called _hash_join"),
    )
    result = engine.execute(sql)
    assert result.rows == expected
    assert len(result.rows) == 5


def test_limited_join_offset_and_left_unmatched_match_forced(engine):
    sql = (
        "SELECT d.id, m.label FROM documents d LEFT JOIN dims m "
        "ON d.grp = m.id LIMIT 10 OFFSET 35"
    )
    statement = engine._parse_cached(sql)
    assert engine._limited_join_rows(
        statement, statement.from_item, {}, [], 10, 35, None
    ) is not None
    rows = engine.execute(sql).rows
    assert rows == _force_rows(engine, sql)
    assert ("d40", None) in rows
    assert ("d41", None) in rows
    assert len(rows) == 7


def _plain(rows):
    return [
        tuple(
            tuple(value.tolist()) if isinstance(value, np.ndarray) else value
            for value in row
        )
        for row in rows
    ]


def test_limited_join_star_and_using_match_forced(engine):
    star = "SELECT * FROM documents d JOIN dims m ON d.grp = m.id LIMIT 3"
    streamed = engine.execute(star)
    full = engine.execute(
        "SELECT * FROM documents d JOIN dims m ON d.grp = m.id"
    )
    assert [column.name for column in streamed.columns] == [
        column.name for column in full.columns
    ]
    assert _plain(streamed.rows) == _plain(full.rows[:3])

    using = (
        "SELECT * FROM dims a JOIN dims b USING (grp) LIMIT 100"
    )
    streamed = engine.execute(using)
    full = engine.execute(
        "SELECT * FROM dims a JOIN dims b USING (grp)"
    )
    names = [column.name for column in streamed.columns]
    assert names.count("grp") == 1
    assert names == [column.name for column in full.columns]
    assert sorted(_plain(streamed.rows)) == sorted(_plain(full.rows))
    assert len(streamed.rows) == 16


def test_limited_composite_join_matches_forced_all_rows(engine):
    sql = (
        "SELECT d.id, m.id FROM documents d JOIN dims m "
        "ON d.grp = m.grp AND d.n = m.n LIMIT 500"
    )
    statement = engine._parse_cached(sql)
    assert engine._limited_join_rows(
        statement, statement.from_item, {}, [], 500, 0, None
    ) is not None
    rows = sorted(engine.execute(sql).rows)
    assert rows == sorted(_force_rows(engine, sql))
    assert len(rows) > 0


def test_limited_join_falls_back_for_where_order_and_aggregate(engine):
    statement = engine._parse_cached(
        "SELECT d.id FROM documents d JOIN dims m ON d.grp = m.id "
        "WHERE d.n >= 0 LIMIT 5"
    )
    assert engine._limited_join_rows(
        statement, statement.from_item, {}, [], 5, 0, None
    ) is None
    filtered = (
        "SELECT d.id, m.label FROM documents d JOIN dims m "
        "ON d.grp = m.id WHERE d.n >= 0 LIMIT 5"
    )
    assert len(engine.execute(filtered).rows) == 5

    ordered = (
        "SELECT d.id, m.label FROM documents d JOIN dims m "
        "ON d.grp = m.id ORDER BY d.id, m.id LIMIT 5"
    )
    statement = engine._parse_cached(ordered)
    assert engine._limited_join_rows(
        statement, statement.from_item, {}, [], 5, 0, None
    ) is None
    assert engine.execute(ordered).rows == (
        ("d00", "L0"),
        ("d01", "L1"),
        ("d02", "L2"),
        ("d03", "L3"),
        ("d04", "L0"),
    )

    aggregate = (
        "SELECT count(*) FROM documents d JOIN dims m ON d.grp = m.id LIMIT 5"
    )
    statement = engine._parse_cached(aggregate)
    assert engine._limited_join_rows(
        statement, statement.from_item, {}, [], 5, 0, None
    ) is None
    assert engine.execute(aggregate).rows == _force_rows(engine, aggregate)


def test_where_skip_matches_full_outer_evaluation(engine, monkeypatch):
    inner = (
        "SELECT d.id, m.label FROM documents d JOIN dims m "
        "ON d.grp = m.id WHERE d.tag = 'tag1' AND m.n >= 2 "
        "ORDER BY d.id, m.id"
    )
    expected = engine.execute(inner).rows
    assert expected
    monkeypatch.setattr(engine, "_where_handled_by_join", lambda *a, **k: False)
    assert engine.execute(inner).rows == expected

    left = (
        "SELECT d.id, m.label FROM documents d LEFT JOIN dims m "
        "ON d.grp = m.id WHERE m.n >= 2 ORDER BY d.id, m.id"
    )
    left_expected = engine.execute(left).rows
    assert left_expected
    monkeypatch.setattr(engine, "_where_handled_by_join", lambda *a, **k: False)
    assert engine.execute(left).rows == left_expected


def test_unsafe_side_predicate_is_not_dropped(engine, monkeypatch):
    sql = (
        "SELECT d.id, m.label FROM documents d JOIN dims m "
        "ON d.grp = m.id WHERE d.tag LIKE 'tag1' AND d.id LIKE 'd1%' "
        "ORDER BY d.id, m.id"
    )
    rows = engine.execute(sql).rows
    assert rows == _force_rows(engine, sql)
    assert all(row[0].startswith("d1") for row in rows)
    assert rows
    monkeypatch.setattr(engine, "_where_handled_by_join", lambda *a, **k: False)
    assert engine.execute(sql).rows == rows


def test_pure_equi_hash_join_matches_full_condition_check(engine, monkeypatch):
    queries = [
        (
            "SELECT d.id, m.label FROM documents d JOIN dims m "
            "ON m.id = d.grp AND d.grp = m.id ORDER BY d.id, m.id"
        ),
        (
            "SELECT d.id, m.label FROM documents d JOIN dims m "
            "ON d.grp = m.id AND d.n > m.n ORDER BY d.id, m.id"
        ),
        (
            "SELECT a.id, b.id FROM dims a JOIN dims b USING (grp) "
            "ORDER BY a.id, b.id"
        ),
    ]
    for sql in queries:
        expected = engine.execute(sql).rows
        monkeypatch.setattr(
            engine, "_join_is_pure_equi", lambda *args, **kwargs: False
        )
        assert engine.execute(sql).rows == expected
        monkeypatch.undo()


def test_right_and_full_join_unmatched_rows(engine):
    right = (
        "SELECT d.id, m.id FROM documents d RIGHT JOIN dims m "
        "ON d.grp = m.id ORDER BY d.id, m.id"
    )
    right_rows = engine.execute(right).rows
    assert ("d40", None) not in right_rows
    assert (None, "k4") in right_rows
    assert (None, "k7") in right_rows

    full = (
        "SELECT d.id, m.id FROM documents d FULL JOIN dims m "
        "ON d.grp = m.id ORDER BY d.id, m.id"
    )
    full_rows = engine.execute(full).rows
    assert ("d40", None) in full_rows
    assert (None, "k7") in full_rows


def test_filtered_grouped_join_matches_forced(engine):
    sql = (
        "SELECT d.grp, m.label, count(*), sum(d.n), sum(d.n * m.weight) "
        "FROM documents d JOIN dims m ON d.grp = m.id "
        "WHERE d.n < 5 AND m.n < 5 GROUP BY d.grp, m.label "
        "ORDER BY d.grp, m.label"
    )
    rows = engine.execute(sql).rows
    assert rows == _force_rows(engine, sql)
    assert rows


def test_unfiltered_collection_fast_path_matches_filtered(engine):
    engine.execute(
        "CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT, n INTEGER)"
    )
    engine.execute(
        "INSERT INTO items (id, name, n) VALUES "
        "('i0','a',0),('i1','b',1),('i2','c',2)"
    )
    assert engine.execute(
        "SELECT id, name, n FROM items ORDER BY id"
    ).rows == (("i0", "a", 0), ("i1", "b", 1), ("i2", "c", 2))
    assert engine.execute(
        "SELECT id, name, n FROM items WHERE n >= 0 ORDER BY id"
    ).rows == (("i0", "a", 0), ("i1", "b", 1), ("i2", "c", 2))
    assert engine.execute("SELECT count(*) FROM items").rows == ((3,),)
