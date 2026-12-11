"""Tests for codec lanes."""

import numpy as np
import pytest

from mycelium.db import MyceliumDB
from mycelium.portable import read_manifest


@pytest.mark.parametrize(
    "codec",
    ["packed-residual-e8", "packed-d4"],
)
def test_lane_roundtrip(tmp_path, codec):
    path = tmp_path / f"{codec}.npz"
    output = tmp_path / f"{codec}.mycs"
    rng = np.random.default_rng(26)
    vectors = rng.normal(size=(32, 64))
    db = MyceliumDB.open(
        path,
        dim=64,
        compact=True,
        compact_codec=codec,
        auto_flush=False,
    )
    db.put_many([f"k{i}" for i in range(32)], vectors)
    stats = db.export_portable(output)
    manifest = read_manifest(output)

    assert stats["format"] == "MYCS3"
    assert manifest["codec"] == codec
    assert manifest["count"] == 32
    db.close()
    reopened = MyceliumDB.open(path)
    assert reopened.search(vectors[0], k=1)[0].key == "k0"


def test_unknown_codec_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="unknown mycelium codec"):
        MyceliumDB.open(
            tmp_path / "unknown.npz",
            dim=64,
            compact=True,
            compact_codec="packed-unknown",
        )


def test_compact_4d_defaults_to_packed_d4(tmp_path):
    db = MyceliumDB.open(tmp_path / "four.npz", dim=4, compact=True, auto_flush=False)
    db.put_many(["a", "b"], [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])
    db.flush()

    assert db.store.compact_codec == "packed-d4"
    assert db.stats()["codec"] == "packed-d4"
    db.close()


def test_4d_with_the_e8_default_names_the_d4_lane(tmp_path):
    with pytest.raises(ValueError, match="pass compact_codec='packed-d4'"):
        MyceliumDB.open(
            tmp_path / "four-e8.npz",
            dim=4,
            compact=True,
            compact_codec="packed-residual-e8",
        )


def test_e8_keeps_unrelated_codec_errors(tmp_path):
    with pytest.raises(ValueError, match="base_bits must be between 2 and 8"):
        MyceliumDB.open(
            tmp_path / "bad-bits.npz",
            dim=8,
            compact=True,
            compact_codec="packed-residual-e8",
            compact_bits=1,
        )
