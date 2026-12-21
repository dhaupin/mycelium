"""KV rows and SQL tables that carry no vector use a zero slot."""

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(tmp_path, dim=4):
    return MyceliumDB.open(
        tmp_path / "kv.npz",
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def test_put_without_a_vector_stores_zeros(tmp_path):
    db = _open(tmp_path)
    try:
        db.put("k1", None, {"n": 1})
        db.put_many(["k2", "k3"], None, [{"n": 2}, {"n": 3}])
        vector, payload = db.get("k1")
        assert payload == {"n": 1}
        assert list(vector) == [0.0, 0.0, 0.0, 0.0]
        assert db.count() == 3
    finally:
        db.close()


def test_sql_table_without_a_vector_column(tmp_path):
    db = _open(tmp_path)
    try:
        db.put("k1", None, {"n": 1})
        db.flush()
        catalog = Catalog.from_store(db, table="kv", key="id", vector=None)
        engine = Engine(db, catalog, dialect="sqlite")
        engine.execute("INSERT INTO kv (id, n) VALUES (?, ?)", ["k2", 2])
        rows = engine.execute("SELECT id, n FROM kv ORDER BY id").rows
        assert rows == (("k1", 1), ("k2", 2))
    finally:
        db.close()
