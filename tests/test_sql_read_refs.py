"""SQL scans and point reads use internal payload refs and own their results."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine, _get_ref


def _open(tmp_path, rows=40):
    db = MyceliumDB.open(
        tmp_path / "read-refs.npz",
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


def _open_parts(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "read-parts.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="postgres")
    engine.execute(
        "CREATE TABLE parts ("
        "sku TEXT, region TEXT, name TEXT, qty INTEGER, "
        "meta TEXT, vals TEXT, PRIMARY KEY (sku, region))"
    )
    table = engine.catalog.table("parts")
    rows = [
        ("a", "eu", "A-EU", 1),
        ("a", "us", "A-US", 2),
        ("b", "eu", "B-EU", 3),
        ("b", "us", "B-US", 4),
        ("c", "ap", "C-AP", 5),
    ]
    for sku, region, name, qty in rows:
        key = engine._storage_key(
            table, engine._key_from_values(table, (sku, region))
        )
        db.put(
            key,
            [1.0, 0.0],
            {
                "sku": sku,
                "region": region,
                "name": name,
                "qty": qty,
                "meta": {"tags": [name]},
                "vals": [qty, qty + 1],
            },
        )
    return db, engine


def test_internal_get_ref_shares_refs_and_public_get_copies(tmp_path):
    db, _ = _open(tmp_path)
    try:
        store = db.store
        public_vector, public_payload = db.get("k002")
        internal_vector, internal_payload = db._get_ref("k002")
        assert internal_payload is store._payload_ref("k002")
        assert public_payload is not store._payload_ref("k002")
        assert public_payload["meta"] is not store._payload_ref("k002")["meta"]
        assert internal_vector is not store._vector_ref("k002")
        assert np.array_equal(internal_vector, public_vector)
        public_payload["meta"]["tags"].append("changed")
        assert store._payload_ref("k002")["meta"] == {"tags": ["t2"]}
        with pytest.raises(KeyError):
            db.get("missing")
        with pytest.raises(KeyError):
            db._get_ref("missing")
        with pytest.raises(KeyError):
            store._get_ref("missing")
    finally:
        db.close()


def test_internal_get_ref_requires_loaded_vectors(tmp_path):
    db, _ = _open(tmp_path)
    try:
        store = db.store
        store.vectors_loaded = False
        try:
            for reader in (db.get, db._get_ref):
                with pytest.raises(ValueError, match="vectors are not loaded"):
                    reader("k000")
        finally:
            store.vectors_loaded = True
    finally:
        db.close()


def test_get_ref_helpers_fall_back_to_public_get():
    class Db:
        def get(self, key):
            return {"key": key}

    class Store:
        def get(self, key):
            return ("vector", {"key": key})

    assert _get_ref(Db(), "a") == {"key": "a"}
    fake = SimpleNamespace(_check_open=lambda: None, store=Store())
    assert MyceliumDB._get_ref(fake, "a") == ("vector", {"key": "a"})


def test_catalog_sample_scan_skips_public_scan(tmp_path):
    db, _ = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("catalog sample used a public copy boundary")

        db.scan = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        catalog = Catalog.from_store(
            db, table="docs", key="id", vector="emb", sample=10
        )
        table = catalog.table("docs")
        assert table.dim == 2
        assert table.has_column("meta")
        assert table.has_column("values")
    finally:
        db.close()


def test_key_like_and_prefix_sql_paths_skip_public_copy_boundaries(tmp_path):
    db, engine = _open_parts(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("key scan used a public copy boundary")

        db.scan = refuse
        db.get = refuse
        store.get = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = 'a' ORDER BY region"
        ).rows == (("A-EU",), ("A-US",))
        assert engine.execute(
            "SELECT name FROM parts WHERE sku LIKE 'a%' ORDER BY region"
        ).rows == (("A-EU",), ("A-US",))
        assert engine.execute(
            "SELECT count(*) FROM parts WHERE sku = 'a'"
        ).rows == ((2,),)
        result = engine.execute(
            "SELECT sku, region, meta, vals FROM parts "
            "WHERE sku LIKE 'a%' ORDER BY region"
        )
        assert result.rows[0][0:2] == ("a", "eu")
        result.rows[0][2]["tags"].append("changed")
        result.rows[0][3].append(999)
        again = engine.execute(
            "SELECT meta, vals FROM parts WHERE sku = 'a' "
            "AND region = 'eu'"
        ).rows
        assert again == (({"tags": ["A-EU"]}, [1, 2]),)
        updated = engine.execute(
            "UPDATE parts SET qty = qty + 1 WHERE sku LIKE 'a%' "
            "RETURNING sku, region, meta, vals"
        )
        assert [row[0:2] for row in updated.rows] == [
            ("a", "eu"),
            ("a", "us"),
        ]
        updated.rows[0][2]["tags"].append("changed")
        updated.rows[0][3].append(999)
        after_update = engine.execute(
            "SELECT meta, vals, qty FROM parts WHERE sku = 'a' "
            "ORDER BY region"
        ).rows
        assert after_update == (
            ({"tags": ["A-EU"]}, [1, 2], 2),
            ({"tags": ["A-US"]}, [2, 3], 3),
        )
        engine.execute("DELETE FROM parts WHERE sku = 'b'")
        assert engine.execute("SELECT count(*) FROM parts").rows == ((3,),)
    finally:
        db.close()


def test_single_key_reads_skip_public_get_and_copy_boundaries(tmp_path):
    db, engine = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("single-key read used a public copy boundary")

        db.get = refuse
        db.scan = refuse
        store.get = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert engine.execute(
            "SELECT id, n, s FROM t WHERE id = 'k002'"
        ).rows == (("k002", 2, "s2"),)
        result = engine.execute(
            "SELECT id, meta, values FROM t WHERE id = 'k002'"
        )
        result.rows[0][1]["tags"].append("changed")
        result.rows[0][2].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t WHERE id = 'k002'"
        ).rows == (({"tags": ["t2"]}, [2, 3]),)
        result = engine.execute(
            "INSERT INTO t (id, bucket, n, s, v) "
            "VALUES ('k002', 'b2', 99, 'z', '[1,0]') "
            "ON CONFLICT(id) DO UPDATE SET n = 99 "
            "RETURNING id, n, meta, values"
        )
        assert result.rows[0][0:2] == ("k002", 99)
        result.rows[0][2]["tags"].append("changed")
        result.rows[0][3].append(999)
        _vector, payload = db._get_ref("k002")
        assert payload["n"] == 99
        assert payload["meta"] == {"tags": ["t2"]}
        assert payload["values"] == [2, 3]
        with pytest.raises(SQLError, match="duplicate key"):
            engine.execute("UPDATE t SET id = 'k003' WHERE id = 'k002'")
        result = engine.execute(
            "SELECT id, meta, values FROM t ORDER BY v <-> $1 LIMIT 2",
            [[1.0, 0.0]],
        )
        assert len(result.rows) == 2
        key = result.rows[0][0]
        number = int(key[1:])
        result.rows[0][1]["tags"].append("changed")
        result.rows[0][2].append(999)
        _vector, payload = db._get_ref(key)
        assert payload["meta"] == {"tags": [f"t{number}"]}
        assert payload["values"] == [number, number + 1]
        joined = engine.execute(
            "SELECT a.id, b.meta, b.values FROM t a JOIN t b "
            "ON a.id = b.id ORDER BY a.v <-> $1 LIMIT 2",
            [[1.0, 0.0]],
        )
        assert len(joined.rows) == 2
        key = joined.rows[0][0]
        number = int(key[1:])
        joined.rows[0][1]["tags"].append("changed")
        joined.rows[0][2].append(999)
        _vector, payload = db._get_ref(key)
        assert payload["meta"] == {"tags": [f"t{number}"]}
        assert payload["values"] == [number, number + 1]
    finally:
        db.close()


def test_foreign_key_parent_check_skips_public_get(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "read-fk.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        engine.execute(
            "CREATE TABLE parent (id TEXT PRIMARY KEY, name TEXT)"
        )
        engine.execute(
            "INSERT INTO parent (id, name) VALUES ('p1', 'one')"
        )
        engine.execute(
            "CREATE TABLE child ("
            "id TEXT PRIMARY KEY, "
            "parent_id TEXT REFERENCES parent(id), "
            "name TEXT)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("foreign-key check used a public copy boundary")

        db.get = refuse
        store.get = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        engine.execute(
            "INSERT INTO child (id, parent_id, name) "
            "VALUES ('c1', 'p1', 'kid')"
        )
        assert engine.execute("SELECT id FROM child").rows == (("c1",),)
        with pytest.raises(SQLError, match="FOREIGN KEY"):
            engine.execute(
                "INSERT INTO child (id, parent_id, name) "
                "VALUES ('c2', 'missing', 'bad')"
            )
    finally:
        db.close()


def test_ddl_rename_and_drop_column_skip_public_scan_and_own_results(tmp_path):
    db, engine = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("DDL scan used a public copy boundary")

        db.scan = refuse
        db.get = refuse
        store.get = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        engine.execute("ALTER TABLE t RENAME COLUMN n TO n2")
        engine.execute("ALTER TABLE t RENAME TO t2")
        rows = engine.execute(
            "SELECT id, n2, meta, values FROM t2 WHERE id = 'k002'"
        ).rows
        assert rows[0][0:2] == ("k002", 2)
        rows[0][2]["tags"].append("changed")
        rows[0][3].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t2 WHERE id = 'k002'"
        ).rows == (({"tags": ["t2"]}, [2, 3]),)
        engine.execute("ALTER TABLE t2 DROP COLUMN s")
        rows = engine.execute(
            "SELECT id, meta, values FROM t2 WHERE n2 < 4 ORDER BY id"
        ).rows
        assert len(rows) == 4
        rows[0][1]["tags"].append("changed")
        rows[0][2].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t2 WHERE id = 'k000'"
        ).rows == (({"tags": ["t0"]}, [0, 1]),)
    finally:
        db.close()


def test_truncate_table_scan_skips_public_scan(tmp_path):
    db, engine = _open(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("DDL scan used a public copy boundary")

        db.scan = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert engine.execute("TRUNCATE TABLE t").tag == "TRUNCATE TABLE"
        assert engine.execute("SELECT count(*) FROM t").rows == ((0,),)
    finally:
        db.close()


def test_drop_table_scan_skips_public_scan(tmp_path):
    directory = tmp_path / "drop"
    directory.mkdir()
    db, engine = _open(directory)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("DDL scan used a public copy boundary")

        db.scan = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse
        assert engine.execute("DROP TABLE t").tag == "DROP TABLE"
        assert "t" not in engine.catalog.tables
    finally:
        db.close()
