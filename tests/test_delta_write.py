"""Tests for Python writing MYCD3 journals."""

from pathlib import Path

import numpy as np
import pytest

from mycelium.portable import export_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store import MyceliumKV
from mycelium.store.delta import MAGIC_V2, read_delta


def _base(tmp_path):
    rng = np.random.default_rng(41)
    store = MyceliumKV(
        16,
        compact=True,
        path=tmp_path / "base.npz",
        auto_flush=False,
        fsync=False,
    )
    store.put_many([f"k{index}" for index in range(3)], rng.normal(size=(3, 16)))
    store.save()
    output = tmp_path / "base.mycs"
    export_snapshot(store.path, output, fsync=False)
    return output, rng


def test_python_appends_and_tombstones(tmp_path):
    output, rng = _base(tmp_path)
    snapshot = load_portable(output)
    added = snapshot.append(
        [
            {"key": "n0", "vector": rng.normal(size=16), "payload": {"text": "n0"}},
            {"key": "n1", "vector": rng.normal(size=16)},
        ],
        fsync=False,
    )
    removed = snapshot.delete_bulk(["k0"], fsync=False)

    journal = read_delta(f"{output}.delta")
    assert added["appended"] == 2
    assert removed["deleted"] == 1
    assert journal.version == 3
    assert [record.op for record in journal.records] == [1, 1, 2]
    assert journal.deletes == 1
    assert snapshot.keys() == ["k1", "k2", "n0", "n1"]
    assert "k0" not in snapshot

    reloaded = load_portable(output)
    assert reloaded.keys() == snapshot.keys()
    assert reloaded.delta_records == 3
    assert reloaded.delta_deletes == 1
    assert reloaded.nearest(reloaded.get("n0")[0], 1)[0].key == "n0"


def test_legacy_delta_is_not_appended(tmp_path):
    output, rng = _base(tmp_path)
    legacy = output.parent / f"{output.name}.delta"
    legacy.write_bytes(MAGIC_V2)
    snapshot = load_portable(output)
    with pytest.raises(ValueError, match="legacy"):
        snapshot.append([{"key": "n0", "vector": rng.normal(size=16)}], fsync=False)
