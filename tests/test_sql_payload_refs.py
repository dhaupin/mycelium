"""Internal payload reads in the SQL executor keep results owned."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import (
    Engine,
    _payload_reader,
    _payload_rows,
)


def _open(tmp_path, rows=40):
    db = MyceliumDB.open(
        tmp_path / "refs.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:03d}" for index in range(rows)]
    db.put_many(
        keys,
        [[float(index % 5), 0.0] for index in range(rows)],
        [
            {
                "bucket": f"b{index % 4}",
                "n": index,
                "s": f"s{index}",
                "meta": {"tags": [f"t{index}"]},
                "values": [index, index + 1],
            }
            for index in range(rows)
        ],
    )
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    return db, Engine(db, catalog)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT meta, values FROM t LIMIT 1",
        "SELECT * FROM t LIMIT 1",
        "SELECT t.meta, t.values FROM t LIMIT 1",
        "SELECT a.meta, b.values FROM t a JOIN t b ON a.id = b.id LIMIT 1",
    ],
)
def test_sql_rows_own_nested_payload_values(tmp_path, sql):
    db, engine = _open(tmp_path)
    try:
        result = engine.execute(sql)
        cells = {
            column.name: value
            for column, value in zip(result.columns, result.rows[0])
        }
        cells["meta"]["tags"].append("changed")
        cells["values"].append(999)
        _vector, payload = db.get("k000")
        assert payload["meta"] == {"tags": ["t0"]}
        assert payload["values"] == [0, 1]
    finally:
        db.close()


def test_sql_internal_reads_skip_public_payload_copies(tmp_path):
    db, engine = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("SQL internal read used a boundary copy")

        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert [
            row[0]
            for row in engine.execute("SELECT id, n FROM t").rows
        ] == [f"k{index:03d}" for index in range(40)]
        assert engine.execute(
            "SELECT count(*) FROM t WHERE n * 2 + 1 > 10"
        ).rows == ((35,),)
        assert engine.execute(
            "SELECT count(*) FROM t WHERE n > 10 OR s = 's3'"
        ).rows == ((30,),)
        assert engine.execute(
            "SELECT bucket, count(*), sum(n) FROM t GROUP BY bucket"
        ).rows == (
            ("b0", 10, 180),
            ("b1", 10, 190),
            ("b2", 10, 200),
            ("b3", 10, 210),
        )
        assert engine.execute(
            "SELECT count(*) FROM t a JOIN t b ON a.bucket = b.bucket"
        ).rows == ((400,),)
        assert engine.execute(
            "SELECT string_agg(s, ',' ORDER BY n DESC) FROM t"
        ).rows == ((",".join(f"s{index}" for index in reversed(range(40))),),)
    finally:
        db.close()


def test_payload_helpers_fall_back_to_public_reads():
    class Store:
        def payload_for_key(self, key):
            return {"key": key}

        def iter_payloads(self):
            yield "a", {"key": "a"}

    store = Store()
    assert _payload_reader(store)("x") == {"key": "x"}
    assert list(_payload_rows(store)) == [("a", {"key": "a"})]
