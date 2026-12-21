"""The SQL engine honours the caller's durability choice on open."""

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(tmp_path, fsync):
    db = MyceliumDB.open(
        tmp_path / "fsync.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=fsync,
    )
    db.put("k1", np.zeros(4), {"n": 1})
    db.flush()
    return db


def test_engine_honours_fsync_false_on_open(tmp_path):
    db = _open(tmp_path, False)
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="vector")
        Engine(db, catalog, dialect="sqlite")
        assert db.store.fsync is False
    finally:
        db.close()


def test_engine_keeps_fsync_when_the_caller_asks(tmp_path):
    db = _open(tmp_path, True)
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="vector")
        Engine(db, catalog, dialect="sqlite")
        assert db.store.fsync is True
    finally:
        db.close()


def test_pragma_synchronous_still_controls_durability(tmp_path):
    db = _open(tmp_path, False)
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="vector")
        engine = Engine(db, catalog, dialect="sqlite", allow_unsafe_fsync=True)
        engine.execute("PRAGMA synchronous = 2")
        assert db.store.fsync is True
        engine.execute("PRAGMA synchronous = 0")
        assert db.store.fsync is False
    finally:
        db.close()
