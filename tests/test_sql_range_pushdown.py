"""A SQL range reaches the payload index only when its field is one kind."""

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _build(tmp_path, rows):
    db = MyceliumDB.open(
        tmp_path / "range.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    for key, payload in rows.items():
        db.put(key, np.zeros(4), payload)
    db.flush()
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="items", key="id", vector="vector")
    return db, Engine(db, catalog, dialect="sqlite")


def _ids(result):
    return sorted(row[0] for row in result.rows)


def _spy(db):
    scans = []
    original = db._scan_ref_page

    def spy(*args, **kwargs):
        scans.append(kwargs.get("where"))
        return original(*args, **kwargs)

    db._scan_ref_page = spy
    return scans, original


def test_numeric_range_uses_the_payload_index(tmp_path):
    db, engine = _build(tmp_path, {"k%03d" % i: {"level": i} for i in range(60)})
    scans, _ = _spy(db)
    try:
        result = engine.execute("SELECT id FROM items WHERE level > ?", [50])
        assert _ids(result) == ["k%03d" % i for i in range(51, 60)]
        assert {"level": {"$gt": 50}} in scans
    finally:
        db.close()


def test_text_range_uses_the_payload_index(tmp_path):
    names = ["alpha", "beta", "gamma", "delta"]
    db, engine = _build(
        tmp_path, {"k%d" % i: {"name": name} for i, name in enumerate(names)}
    )
    scans, _ = _spy(db)
    try:
        result = engine.execute("SELECT id FROM items WHERE name > ?", ["beta"])
        assert _ids(result) == ["k2", "k3"]
        assert {"name": {"$gt": "beta"}} in scans
    finally:
        db.close()


def test_mixed_kind_range_is_not_pushed_down(tmp_path):
    rows = {"k%03d" % i: {"level": i} for i in range(60)}
    rows["kzzz"] = {"level": "text"}
    db, engine = _build(tmp_path, rows)
    scans, original = _spy(db)
    try:
        pushed = _ids(engine.execute("SELECT id FROM items WHERE level > ?", [50]))
        assert all(where is None for where in scans)
    finally:
        db._scan_ref_page = original
    try:
        baseline_engine = Engine(db, engine.catalog, dialect="sqlite")
        baseline_engine._homogeneous_range_filter = lambda *a, **k: None
        baseline = _ids(
            baseline_engine.execute("SELECT id FROM items WHERE level > ?", [50])
        )
        assert pushed == baseline
    finally:
        db.close()
