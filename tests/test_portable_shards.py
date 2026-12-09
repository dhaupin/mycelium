"""T54: the Python reader must verify a portable shard manifest, not trust it."""

import json
import shutil
from pathlib import Path

import pytest

from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "labs/data/succession_node/shards"


@pytest.fixture()
def portable(tmp_path):
    target = tmp_path / "portable"
    shutil.copytree(SOURCE, target)
    return target


def _manifest(path: Path) -> dict:
    return json.loads((path / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(path: Path, manifest: dict) -> None:
    (path / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def test_python_reader_accepts_the_committed_export(portable):
    db = ShardedDB.load_portable(portable)
    assert db.readonly
    assert len(db) == 128
    assert db.dim == 64
    assert db.spec.shards == 4
    assert db.shards[0].compact_codec == "packed-residual-e8"


def test_export_roundtrip_is_readable(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "output"
    db = ShardedDB(
        source,
        dim=8,
        shards=4,
        compact=True,
        compact_codec="packed-residual-e8",
        compact_bits=6,
        residual_bits=5,
    )
    for index in range(10):
        db.put(f"k{index}", [float(index)] * 8, {"index": index})
    db.flush()
    db.export_portable(output)

    reopened = ShardedDB.load_portable(output)
    assert reopened.keys() == [f"k{index}" for index in range(10)]
    assert [len(shard) for shard in reopened.shards] == [2, 1, 3, 4]
    assert all(shard.compact_codec == "packed-residual-e8" for shard in reopened.shards)


def test_python_reader_rejects_a_tampered_shard(portable):
    target = portable / _manifest(portable)["shards"][2]["file"]
    raw = bytearray(target.read_bytes())
    raw[-1] ^= 0xFF
    target.write_bytes(bytes(raw))
    with pytest.raises(ValueError, match="checksum mismatch"):
        ShardedDB.load_portable(portable)


def test_python_reader_rejects_a_missing_shard(portable):
    target = portable / _manifest(portable)["shards"][1]["file"]
    target.unlink()
    with pytest.raises(ValueError, match="missing portable shard"):
        ShardedDB.load_portable(portable)


def test_python_reader_rejects_a_manifest_count_mismatch(portable):
    manifest = _manifest(portable)
    manifest["shards"][1]["count"] += 1
    _write_manifest(portable, manifest)
    with pytest.raises(ValueError, match="count mismatch"):
        ShardedDB.load_portable(portable)


def test_python_reader_rejects_a_manifest_codec_mismatch(portable):
    manifest = _manifest(portable)
    manifest["shards"][0]["codec"] = "packed-d4"
    _write_manifest(portable, manifest)
    with pytest.raises(ValueError, match="codec mismatch"):
        ShardedDB.load_portable(portable)


def test_python_reader_rejects_an_unsafe_shard_path(portable):
    manifest = _manifest(portable)
    manifest["shards"][0]["file"] = "../outside.mycs"
    _write_manifest(portable, manifest)
    with pytest.raises(ValueError, match="unsafe portable shard file"):
        ShardedDB.load_portable(portable)


def test_python_reader_rejects_a_duplicate_shard_path(portable):
    manifest = _manifest(portable)
    manifest["shards"][1]["file"] = manifest["shards"][0]["file"]
    _write_manifest(portable, manifest)
    with pytest.raises(ValueError, match="duplicate portable shard file"):
        ShardedDB.load_portable(portable)


def test_python_reader_rejects_a_spec_hash_mismatch(portable):
    manifest = _manifest(portable)
    manifest["spec_hash"] = "0" * 64
    _write_manifest(portable, manifest)
    with pytest.raises(ValueError, match="spec hash mismatch"):
        ShardedDB.load_portable(portable)
