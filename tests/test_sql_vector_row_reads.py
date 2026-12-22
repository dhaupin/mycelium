"""SQL vector-search rows use the match payload and read vectors only when needed."""

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql import executor as sql_executor
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, count=24):
    db = MyceliumDB.open(
        tmp_path / "vector-row-reads.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = [[float(index % 5), float((index // 5) % 3)] for index in range(count)]
    payloads = [
        {
            "bucket": f"b{index % 3}",
            "n": index,
            "s": f"s{index}",
            "meta": {"tags": [f"t{index}"]},
            "values": [index, index + 1],
        }
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    return db, Engine(db, catalog)


def _block_get_ref(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("vector-search row used a point read")

    monkeypatch.setattr(sql_executor, "_get_ref", refuse)


def _force_row_vector(monkeypatch):
    monkeypatch.setattr(
        Engine,
        "_vector_search_needs_vector",
        staticmethod(lambda statement, table: True),
    )
    monkeypatch.setattr(
        Engine,
        "_vector_join_needs_vector",
        lambda self, statement, plan: True,
    )


def test_vector_search_rows_skip_point_reads_when_vector_not_needed(
    tmp_path, monkeypatch
):
    db, engine = _engine(tmp_path)
    try:
        queries = [
            (
                "SELECT id, n, meta, values FROM t "
                "ORDER BY v <-> $1 LIMIT 4",
                [[1.0, 0.0]],
            ),
            (
                "SELECT id, n FROM t WHERE bucket = 'b1' "
                "ORDER BY v <-> $1 LIMIT 3",
                [[1.0, 0.0]],
            ),
            (
                "SELECT a.id, b.n FROM t a JOIN t b ON a.id = b.id "
                "ORDER BY a.v <-> $1 LIMIT 2",
                [[1.0, 0.0]],
            ),
        ]
        original_get_ref = sql_executor._get_ref
        _block_get_ref(monkeypatch)
        optimized = [
            engine.execute(sql, params).rows for sql, params in queries
        ]

        # Compare with the old always-read-vector row shape.
        monkeypatch.setattr(sql_executor, "_get_ref", original_get_ref)
        _force_row_vector(monkeypatch)
        expected = [
            engine.execute(sql, params).rows for sql, params in queries
        ]
        assert optimized == expected
        assert len(optimized[0]) == 4

        # Nested payloads are still owned at the projection edge.
        result = engine.execute(
            "SELECT id, meta, values FROM t "
            "ORDER BY v <-> $1 LIMIT 2",
            [[1.0, 0.0]],
        )
        key = result.rows[0][0]
        number = int(key[1:])
        result.rows[0][1]["tags"].append("changed")
        result.rows[0][2].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t WHERE id = $1", [key]
        ).rows == (({"tags": [f"t{number}"]}, [number, number + 1]),)
    finally:
        db.close()


def test_vector_search_reads_owned_vector_when_selected(tmp_path, monkeypatch):
    db, engine = _engine(tmp_path)
    try:
        _block_get_ref(monkeypatch)
        query = [[1.0, 0.0]]
        result = engine.execute(
            "SELECT id, v FROM t ORDER BY v <-> $1 LIMIT 2", query
        )
        key, vector = result.rows[0]
        stored = db.store._vector_ref(key)
        assert np.array_equal(vector, stored)
        vector[0] = 777.0
        assert not np.array_equal(stored, vector)

        starred = engine.execute(
            "SELECT * FROM t ORDER BY v <-> $1 LIMIT 1", query
        )
        names = [column.name for column in starred.columns]
        assert "v" in names
        row = starred.rows[0]
        assert np.array_equal(
            row[names.index("v")], db.store._vector_ref(row[names.index("id")])
        )
        qualified = engine.execute(
            "SELECT t.id, t.v FROM t ORDER BY t.v <-> $1 LIMIT 1", query
        )
        assert np.array_equal(
            qualified.rows[0][1],
            db.store._vector_ref(qualified.rows[0][0]),
        )
        filtered = engine.execute(
            "SELECT id FROM t WHERE v IS NOT NULL "
            "ORDER BY v <-> $1 LIMIT 2",
            query,
        )
        assert len(filtered.rows) == 2
    finally:
        db.close()


def test_match_row_keeps_vector_column_without_reading_it(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        table = engine.catalog.table("t")
        result = db._search_with_budget_refs([1.0, 0.0], k=1)
        row = engine._match_row(
            result.matches[0], table, "t", db, include_vector=False
        )
        assert row["id"] == result.matches[0].key
        assert row["v"] is None
        assert row["\x00q:t.v"] is None
        assert row["n"] == int(row["id"][1:])
        assert row["meta"]["tags"] == [f"t{row['n']}"]
        sqlite = Engine(db, engine.catalog, dialect="sqlite")
        sqlite_row = sqlite._match_row(
            result.matches[0], table, "t", db, include_vector=False
        )
        assert sqlite_row["rowid"] == result.matches[0].key
    finally:
        db.close()
