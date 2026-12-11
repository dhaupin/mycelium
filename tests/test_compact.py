"""Tests for code-only compact snapshots."""

import numpy as np
import pytest

from mycelium.store import MyceliumKV


def _clustered(rng, n, dim=64, clusters=20):
    centers = rng.normal(0, 4, size=(clusters, dim))
    labels = rng.integers(0, clusters, n)
    return centers[labels] + rng.normal(0, 1, (n, dim))


def test_compact_roundtrip(tmp_path):
    rng = np.random.default_rng(3)
    data = rng.normal(size=(200, 16))
    keys = [f"k{i}" for i in range(len(data))]
    store = MyceliumKV(
        16, index="flat", compact=True, auto_flush=False, fsync=False
    )
    store.put_many(keys, data, [{"i": i} for i in range(len(data))])
    store.save(tmp_path / "c.npz")

    loaded = MyceliumKV.load(tmp_path / "c.npz", fsync=False)
    assert len(loaded) == 200
    assert loaded.compact
    vector, payload = loaded.get("k5")
    assert payload == {"i": 5}
    assert np.mean((vector - data[5]) ** 2) < 0.01
    assert loaded.nearest(data[5], k=1)[0].key == "k5"


def test_compact_snapshot_is_smaller_and_recall_holds(tmp_path):
    rng = np.random.default_rng(11)
    data = _clustered(rng, 2000)
    queries = _clustered(rng, 50)
    keys = [f"k{i}" for i in range(len(data))]
    truth = [
        {keys[i] for i in np.argsort(np.sum((data - q) ** 2, axis=1))[:10]}
        for q in queries
    ]

    exact = MyceliumKV(64, index="flat", auto_flush=False, fsync=False)
    exact.put_many(keys, data)
    exact.save(tmp_path / "exact.npz")

    compact = MyceliumKV(
        64, index="flat", compact=True, auto_flush=False, fsync=False
    )
    compact.put_many(keys, data)
    compact.save(tmp_path / "compact.npz")

    exact_size = (tmp_path / "exact.npz").stat().st_size
    compact_size = (tmp_path / "compact.npz").stat().st_size
    assert compact_size < exact_size * 0.5
    assert compact_size < 1_000_000

    loaded = MyceliumKV.load(tmp_path / "compact.npz", fsync=False)
    hits = 0
    for query, expected in zip(queries, truth):
        hits += len({match.key for match in loaded.nearest(query, k=10)} & expected)
    assert hits / (len(queries) * 10) >= 0.98


def test_compact_defaults_by_lane_width():
    assert MyceliumKV(8, compact=True).compact_codec == "packed-residual-e8"
    assert MyceliumKV(12, compact=True).compact_codec == "packed-d4"
    with pytest.raises(ValueError, match="pass compact_codec='scalar-int8'"):
        MyceliumKV(6, compact=True)


def test_compact_disables_auto_flush_with_path(tmp_path):
    store = MyceliumKV(
        16, path=tmp_path / "c.npz", compact=True, fsync=False
    )
    assert store.auto_flush is False
    store.put("a", np.ones(16))
    assert not (tmp_path / "c.npz").exists()


def test_compact_empty_snapshot(tmp_path):
    store = MyceliumKV(16, compact=True, auto_flush=False, fsync=False)
    store.save(tmp_path / "empty.npz")
    loaded = MyceliumKV.load(tmp_path / "empty.npz", fsync=False)
    assert len(loaded) == 0
    assert loaded.compact


def test_compact_mutations_after_load(tmp_path):
    rng = np.random.default_rng(5)
    data = rng.normal(size=(100, 16))
    keys = [f"k{i}" for i in range(len(data))]
    store = MyceliumKV(
        16, index="flat", compact=True, auto_flush=False, fsync=False
    )
    store.put_many(keys, data)
    store.save(tmp_path / "c.npz")

    loaded = MyceliumKV.load(tmp_path / "c.npz", fsync=False)
    loaded.delete("k0")
    loaded.put("new", data[1])
    loaded.save(tmp_path / "c2.npz")

    again = MyceliumKV.load(tmp_path / "c2.npz", fsync=False)
    assert "k0" not in again
    assert "new" in again
    assert len(again) == len(data)
