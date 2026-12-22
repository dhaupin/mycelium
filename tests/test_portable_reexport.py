"""A portable handle can repackage its artifact without a writable copy."""

import hashlib

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable import export_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store.kv import MyceliumKV
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

CREATED = "2026-12-21T00:00:00+00:00"


def _write_store(path, keys=("k1", "k2", "k3")):
    db = MyceliumDB.open(path, dim=8)
    try:
        for number, key in enumerate(keys):
            db.put(
                key,
                [float(number), 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                {"n": number, "tag": key},
            )
    finally:
        db.close()


@pytest.fixture()
def artifacts(tmp_path):
    source = tmp_path / "source.npz"
    _write_store(source)
    mycs3 = tmp_path / "source.mycs"
    db = MyceliumDB.open(source)
    try:
        db.export_portable(mycs3, created=CREATED)
    finally:
        db.close()
    return tmp_path, mycs3


def test_a_mycs3_artifact_repackages_as_mycs4(artifacts):
    tmp_path, mycs3 = artifacts
    mycs4 = tmp_path / "again.mycs4"
    handle = MyceliumDB.open_portable(mycs3)
    try:
        info = handle.export_portable(mycs4, format="mycs4", created=CREATED)
    finally:
        handle.close()
    assert info["count"] == 3
    original = load_portable(mycs3)
    repackaged = load_portable(mycs4)
    assert list(repackaged.keys()) == list(original.keys())
    assert repackaged.payloads == original.payloads
    assert repackaged.codes == original.codes
    assert repackaged.dim == original.dim
    assert repackaged.codec.codec_id == original.codec.codec_id
    reopened = MyceliumDB.open_portable(mycs4)
    try:
        assert reopened.keys() == ["k1", "k2", "k3"]
        assert reopened.get("k2")[1] == {"n": 1, "tag": "k2"}
    finally:
        reopened.close()


def test_repackaging_back_to_mycs3_is_byte_identical(artifacts):
    tmp_path, mycs3 = artifacts
    again = tmp_path / "again.mycs"
    handle = MyceliumDB.open_portable(mycs3)
    try:
        handle.export_portable(again, created=CREATED)
    finally:
        handle.close()
    assert hashlib.sha256(again.read_bytes()).hexdigest() == hashlib.sha256(
        mycs3.read_bytes()
    ).hexdigest()


def test_a_mycs4_artifact_repackages_as_mycs3(artifacts):
    tmp_path, mycs3 = artifacts
    mycs4 = tmp_path / "source.mycs4"
    handle = MyceliumDB.open_portable(mycs3)
    try:
        handle.export_portable(mycs4, format="mycs4", created=CREATED)
    finally:
        handle.close()
    back = tmp_path / "back.mycs"
    handle = MyceliumDB.open_portable(mycs4)
    try:
        handle.export_portable(back, created=CREATED)
    finally:
        handle.close()
    assert load_portable(back).codes == load_portable(mycs3).codes
    assert list(load_portable(back).keys()) == list(load_portable(mycs3).keys())


def test_sort_keys_reorders_a_repackaged_artifact(artifacts):
    tmp_path, mycs3 = artifacts
    sorted_path = tmp_path / "sorted.mycs"
    handle = MyceliumDB.open_portable(mycs3)
    try:
        handle.export_portable(sorted_path, sort_keys=True, created=CREATED)
    finally:
        handle.close()
    assert list(load_portable(sorted_path).keys()) == ["k1", "k2", "k3"]


def test_a_repackaged_artifact_still_serves_sql(artifacts):
    tmp_path, mycs3 = artifacts
    mycs4 = tmp_path / "served.mycs4"
    handle = MyceliumDB.open_portable(mycs3)
    try:
        handle.export_portable(mycs4, format="mycs4", created=CREATED)
    finally:
        handle.close()
    served = MyceliumDB.open_portable(mycs4)
    try:
        engine = Engine(served, Catalog.from_store(served), dialect="sqlite")
        assert engine.execute(
            "SELECT id, n FROM documents WHERE n >= 1 ORDER BY n"
        ).rows == (("k2", 1), ("k3", 2))
    finally:
        served.close()


def test_a_local_handle_reports_itself_as_not_portable(artifacts):
    tmp_path, _ = artifacts
    db = MyceliumDB.open(tmp_path / "source.npz")
    try:
        assert db.portable is False
    finally:
        db.close()
    handle = MyceliumDB.open_portable(tmp_path / "source.mycs")
    try:
        assert handle.portable is True
    finally:
        handle.close()


def test_a_local_export_never_reloads_the_snapshot(tmp_path, monkeypatch):
    source = tmp_path / "source.npz"
    _write_store(source)
    direct = tmp_path / "direct.mycs4"
    db = MyceliumDB.open(source)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(
                "mycelium.portable.MyceliumKV.load",
                lambda *args, **kwargs: pytest.fail("export reloaded the snapshot"),
            )
            db.export_portable(direct, format="mycs4", created=CREATED)
    finally:
        db.close()
    reloaded = tmp_path / "reloaded.mycs4"
    export_snapshot(source, reloaded, created=CREATED, format="mycs4")
    assert hashlib.sha256(direct.read_bytes()).hexdigest() == hashlib.sha256(
        reloaded.read_bytes()
    ).hexdigest()


def test_a_snapshot_round_trip_keeps_the_exact_fit(tmp_path):
    source = tmp_path / "source.npz"
    _write_store(source)
    db = MyceliumDB.open(source)
    try:
        live = db.store._codec.fit_arrays()
    finally:
        db.close()
    restored = MyceliumKV.load(source, fsync=False)
    for before, after in zip(live, restored._codec.fit_arrays()):
        assert np.array_equal(before, after)
