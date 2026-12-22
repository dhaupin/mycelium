"""SQL key-probe batches read internal payload refs and own their results."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, _get_many_refs


def _open(tmp_path, rows=40):
    db = MyceliumDB.open(
        tmp_path / "key-probe-refs.npz",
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
                "tenant": f"t{index % 4}",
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


def test_internal_batch_shares_refs_and_public_get_many_copies(tmp_path):
    db, _ = _open(tmp_path)
    try:
        store = db.store
        keys = ["k002", "missing", "k000", "k002"]
        public = db.get_many(keys)
        internal = db._get_many_refs(keys)
        assert [item.key for item in internal] == keys
        assert [item.found for item in internal] == [True, False, True, True]
        assert [item.payload for item in public] == [
            item.payload for item in internal
        ]
        assert internal[0].payload is store._payload_ref("k002")
        assert public[0].payload is not store._payload_ref("k002")
        assert public[0].payload["meta"] is not (
            store._payload_ref("k002")["meta"]
        )
        assert internal[0].vector is not store._vector_ref("k002")
        assert np.array_equal(internal[0].vector, public[0].vector)
        public[0].payload["meta"]["tags"].append("changed")
        assert store._payload_ref("k002")["meta"] == {"tags": ["t2"]}
        assert db._get_many_refs([]) == []
        for bad in ("ab", b"ab", ["a", 1], [None]):
            with pytest.raises(TypeError):
                db._get_many_refs(bad)
    finally:
        db.close()


def test_key_probe_sql_paths_skip_public_copy_boundaries(tmp_path):
    db, engine = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("key-probe SQL path used a public copy boundary")

        db.get_many = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert engine.execute(
            "SELECT id, n FROM t WHERE id IN ('k001','k003','k005')"
        ).rows == (("k001", 1), ("k003", 3), ("k005", 5))
        assert engine.execute(
            "SELECT id, n FROM t WHERE id IN ('k001','k003','k005') "
            "AND n >= 3"
        ).rows == (("k003", 3), ("k005", 5))
        assert engine.execute(
            "SELECT count(*) FROM t WHERE id NOT IN ('k001','k003') "
            "AND n < 30"
        ).rows == ((28,),)
        assert engine.execute(
            "SELECT id, n FROM t WHERE n >= 10 ORDER BY n LIMIT 5"
        ).rows == tuple((f"k{index:03d}", index) for index in range(10, 15))
        assert engine.execute(
            "SELECT id, n FROM t WHERE tenant = 't1' AND n >= 10 "
            "ORDER BY n LIMIT 3"
        ).rows == (("k013", 13), ("k017", 17), ("k021", 21))
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, key",
    [
        (
            "SELECT id, meta, values FROM t WHERE id IN ('k001','k002')",
            "k001",
        ),
        (
            "SELECT id, meta, values FROM t WHERE id IN "
            "('k001','k002','k003') AND n >= 2",
            "k002",
        ),
        (
            "SELECT id, meta, values FROM t WHERE n >= 10 ORDER BY n LIMIT 2",
            "k010",
        ),
        (
            "SELECT id, meta, values FROM t WHERE tenant = 't1' "
            "AND n >= 10 ORDER BY n LIMIT 2",
            "k013",
        ),
        (
            "SELECT a.id, b.meta, b.values FROM t a JOIN "
            "(SELECT id, n, meta, values FROM t WHERE id IN "
            "('k001','k002','k003') AND n >= 2) b ON a.id = b.id",
            "k002",
        ),
    ],
)
def test_key_probe_sql_rows_own_nested_payloads(tmp_path, sql, key):
    db, engine = _open(tmp_path)
    try:
        result = engine.execute(sql)
        row = result.rows[0]
        assert row[0] == key
        row[1]["tags"].append("changed")
        row[2].append(999)
        _vector, payload = db.get(key)
        number = int(key[1:])
        assert payload["meta"] == {"tags": [f"t{number}"]}
        assert payload["values"] == [number, number + 1]
    finally:
        db.close()


def test_key_probe_update_returning_owns_nested_payloads(tmp_path):
    db, engine = _open(tmp_path)
    try:
        result = engine.execute(
            "UPDATE t SET n = n WHERE id IN ('k001','k002') "
            "RETURNING id, meta, values"
        )
        assert [row[0] for row in result.rows] == ["k001", "k002"]
        row = result.rows[0]
        row[1]["tags"].append("changed")
        row[2].append(999)
        _vector, payload = db.get("k001")
        assert payload["meta"] == {"tags": ["t1"]}
        assert payload["values"] == [1, 2]
    finally:
        db.close()


def test_get_many_ref_helper_falls_back_to_public_batch():
    class Db:
        def get_many(self, keys):
            return {"keys": list(keys)}

    assert _get_many_refs(Db(), ["a", "b"]) == {"keys": ["a", "b"]}
