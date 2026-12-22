"""The changed-fields hint keeps the payload index equal to a rebuild.

``put_many(..., changed=...)`` lets the index skip diffing untouched fields.
The hint is an optimization, so the oracle is always ``verify()``: it rebuilds
the index from the payloads and compares.
"""

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _db(tmp_path, name="delta.npz", dim=2):
    return MyceliumDB.open(
        tmp_path / name,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _seed(db, rows=50):
    keys = [f"k{index:03d}" for index in range(rows)]
    vectors = [np.array([float(index), 0.0]) for index in range(rows)]
    payloads = [{"n": index, "s": "s%d" % (index % 5)} for index in range(rows)]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    return keys, payloads


def test_put_many_with_changed_matches_a_rebuild(tmp_path):
    db = _db(tmp_path)
    try:
        keys, payloads = _seed(db)
        updated = [{"n": payload["n"] + 1, "s": payload["s"]} for payload in payloads]
        vectors = [np.array([float(index), 1.0]) for index in range(len(keys))]
        db.put_many(keys, vectors, updated, changed=("n",))
        assert db.verify()["payload_index_ok"] is True
        assert db.store._payload_index.lookup("n", 1) == {"k000"}
        assert db.store._payload_index.lookup("n", 0) == set()
    finally:
        db.close()


def test_a_hint_that_misses_a_field_is_caught_by_verify(tmp_path):
    db = _db(tmp_path, "lying.npz")
    try:
        keys, payloads = _seed(db, rows=10)
        updated = [{"n": payload["n"], "s": "changed"} for payload in payloads]
        vectors = [np.array([float(index), 1.0]) for index in range(len(keys))]
        db.put_many(keys, vectors, updated, changed=("n",))
        assert db.verify()["payload_index_ok"] is False
    finally:
        db.close()


def test_sql_update_keeps_the_index_equal_to_a_rebuild(tmp_path):
    db = _db(tmp_path, "notes.npz", dim=4)
    try:
        catalog = Catalog.from_store(
            db,
            table="notes",
            key="id",
            vector=None,
            schema_path=tmp_path / "schema.json",
        )
        engine = Engine(db, catalog, dialect="sqlite")
        engine.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, n INTEGER, s TEXT)")
        for number in range(20):
            engine.execute(
                "INSERT INTO notes (id, n, s) VALUES (?, ?, ?)",
                [f"k{number:02d}", number, "s%d" % (number % 3)],
            )
        db.build_payload_index()
        engine.execute("UPDATE notes SET n = n + 10 WHERE n < 10")
        assert db.verify()["payload_index_ok"] is True
        rows = engine.execute("SELECT id FROM notes WHERE n = 19").rows
        assert sorted(row[0] for row in rows) == ["k09", "k19"]
        assert not engine.execute("SELECT id FROM notes WHERE n = 9").rows
    finally:
        db.close()
