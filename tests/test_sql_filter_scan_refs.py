"""SQL pushed-filter scans read internal payload refs and own their results."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, _scan_ref_page


def _open(tmp_path, rows=40):
    db = MyceliumDB.open(
        tmp_path / "filter-refs.npz",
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


def test_internal_scan_page_shares_refs_and_public_scan_copies(tmp_path):
    db, _ = _open(tmp_path)
    try:
        store = db.store
        kwargs = {"where": {"n": {"$lt": 2}}, "limit": 10}
        public = db.scan(**kwargs)
        internal = db._scan_ref_page(**kwargs)
        assert [item.key for item in public.items] == [
            "k000",
            "k001",
        ]
        assert [item.key for item in internal.items] == [
            item.key for item in public.items
        ]
        assert [item.payload for item in public.items] == [
            item.payload for item in internal.items
        ]
        first = internal.items[0]
        assert first.payload is store._payload_ref(first.key)
        assert public.items[0].payload is not store._payload_ref(first.key)
        assert public.items[0].payload["meta"] is not (
            store._payload_ref(first.key)["meta"]
        )
        public.items[0].payload["meta"]["tags"].append("changed")
        assert store._payload_ref(first.key)["meta"] == {"tags": ["t0"]}
    finally:
        db.close()


def test_filtered_sql_scans_skip_public_scan_and_payload_copies(tmp_path):
    db, engine = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("filtered SQL scan used a public boundary")

        db.scan = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert engine.execute(
            "SELECT id, n FROM t WHERE n < 10"
        ).rows == tuple((f"k{index:03d}", index) for index in range(10))
        assert engine.execute(
            "SELECT id, n FROM t WHERE id >= 'k010' AND id < 'k030' "
            "AND n < 15"
        ).rows == tuple((f"k{index:03d}", index) for index in range(10, 15))
        assert engine.execute(
            "SELECT id, n FROM t WHERE id >= 'k010' AND id < 'k030' "
            "AND n < 20 ORDER BY id LIMIT 5"
        ).rows == tuple((f"k{index:03d}", index) for index in range(10, 15))
        assert engine.execute(
            "SELECT a.id, b.n FROM t a JOIN t b ON a.id = b.id "
            "WHERE a.n < 10"
        ).rows == tuple((f"k{index:03d}", index) for index in range(10))
        assert engine.execute(
            "SELECT a.id, b.n FROM t a JOIN t b ON a.bucket = b.bucket "
            "WHERE a.id = 'k000'"
        ).rows == tuple(("k000", index) for index in range(0, 40, 4))
        assert engine.execute(
            "SELECT a.id, b.n FROM t a JOIN t b ON a.bucket = b.bucket "
            "WHERE a.bucket = 'b0' AND a.n < 10 AND b.n < 10"
        ).rows == tuple(
            (f"k{left:03d}", right)
            for left in (0, 4, 8)
            for right in (0, 4, 8)
        )
        assert engine.execute(
            "SELECT count(*) FROM t a JOIN t b ON a.bucket = b.bucket "
            "WHERE a.n < 10 AND b.n < 10"
        ).rows == ((26,),)
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql, key",
    [
        (
            "SELECT id, meta, values FROM t WHERE n < 10 LIMIT 1",
            "k000",
        ),
        (
            "SELECT id, meta, values FROM t WHERE id >= 'k010' "
            "AND id < 'k030' AND n < 15 LIMIT 1",
            "k010",
        ),
        (
            "SELECT a.id, a.meta, b.values FROM t a JOIN t b "
            "ON a.id = b.id WHERE a.n < 10 LIMIT 1",
            "k000",
        ),
    ],
)
def test_filtered_sql_rows_own_nested_payloads(tmp_path, sql, key):
    db, engine = _open(tmp_path)
    try:
        result = engine.execute(sql)
        cells = {
            column.name: value
            for column, value in zip(result.columns, result.rows[0])
        }
        cells["meta"]["tags"].append("changed")
        cells["values"].append(999)
        _vector, payload = db.get(key)
        assert payload["meta"] == {"tags": [f"t{int(key[1:])}"]}
        assert payload["values"] == [int(key[1:]), int(key[1:]) + 1]
    finally:
        db.close()


def test_filtered_update_returning_owns_nested_payloads(tmp_path):
    db, engine = _open(tmp_path)
    try:
        result = engine.execute(
            "UPDATE t SET n = n WHERE id >= 'k010' AND id < 'k030' "
            "AND n < 15 RETURNING id, meta, values"
        )
        assert [row[0] for row in result.rows] == [
            f"k{index:03d}" for index in range(10, 15)
        ]
        cells = {
            column.name: value
            for column, value in zip(result.columns, result.rows[0])
        }
        cells["meta"]["tags"].append("changed")
        cells["values"].append(999)
        _vector, payload = db.get("k010")
        assert payload["meta"] == {"tags": ["t10"]}
        assert payload["values"] == [10, 11]
    finally:
        db.close()


def test_scan_ref_helper_falls_back_to_public_scan():
    class Db:
        def scan(self, **kwargs):
            return {"where": kwargs.get("where")}

    assert _scan_ref_page(Db(), where={"n": 1}) == {"where": {"n": 1}}
