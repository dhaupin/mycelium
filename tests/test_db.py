"""Tests for the durable database facade."""

import numpy as np
import pytest

from mycelium.db import MyceliumDB
from mycelium.portable import read_manifest


def test_db_persists_and_replays_wal(tmp_path):
    path = tmp_path / "db.npz"
    db = MyceliumDB.open(path, dim=16, compact=True, auto_flush=False)
    vectors = np.arange(20 * 16, dtype=float).reshape(20, 16) / 100.0
    db.put_many([f"k{i}" for i in range(20)], vectors)
    db.flush()

    db.put("k20", vectors[0] + 0.01, {"i": 20})
    db.delete("k0")
    db.close()

    reopened = MyceliumDB.open(path)
    assert len(reopened) == 20
    assert "k20" in reopened
    assert "k0" not in reopened
    with pytest.raises(KeyError):
        reopened.get("k0")
    _, payload = reopened.get("k20")
    assert payload == {"i": 20}
    assert reopened.search(vectors[0] + 0.01, k=1)[0].key == "k20"
    reopened.close()


def test_db_exports_checksummed_portable_snapshot(tmp_path):
    path = tmp_path / "db.npz"
    output = tmp_path / "db.mycs"
    db = MyceliumDB.open(path, dim=16, compact=True, auto_flush=False)
    vectors = np.arange(8 * 16, dtype=float).reshape(8, 16) / 10.0
    db.put_many([f"k{i}" for i in range(8)], vectors)
    stats = db.export_portable(output)
    db.close()

    assert stats["format"] == "MYCS3"
    assert stats["checksum"] is True
    manifest = read_manifest(output)
    assert manifest["count"] == 8
    assert manifest["dim"] == 16
