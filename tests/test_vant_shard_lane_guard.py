"""T51: portable shard lane consistency guard.

Builds a tiny 7+5 E8 shard set and a 6+5 set, then has Node load each manifest
through ``ShardedSnapshot``. A shard from another lane must be rejected even
when its manifest ``sha256``, ``codec``, and ``code_nbytes`` are updated to
match the swapped file. Missing-shard and checksum failures stay intact.
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "integrations/vant/demo/sharded-portable.js"
DIM = 16
COUNT = 10
SHARDS = 2
SEED = 50
LANE_BITS = 7
DEFAULT_BITS = 6


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(root: Path, name: str, base_bits: int, vectors) -> dict:
    db = ShardedDB(
        root / name,
        dim=DIM,
        shards=SHARDS,
        compact=True,
        compact_codec="packed-residual-e8",
        compact_bits=base_bits,
        residual_bits=5,
    )
    db.put_many([f"doc-{number:02d}" for number in range(COUNT)], vectors)
    return db.export_portable(root / f"{name}-portable")


def _run(manifest: Path, queries: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "node",
            str(DEMO),
            "--manifest",
            str(manifest),
            "--queries",
            str(queries),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _error(result: subprocess.CompletedProcess) -> str:
    return result.stderr.strip().splitlines()[0] if result.stderr else ""


@pytest.fixture(scope="module")
def shard_sets(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    root = tmp_path_factory.mktemp("lane-guard")
    vectors = np.random.default_rng(SEED).normal(size=(COUNT, DIM))
    queries = root / "queries.json"
    queries.write_text(json.dumps(vectors[:2].tolist()), encoding="utf-8")
    return (
        root,
        queries,
        _build(root, "db75", LANE_BITS, vectors),
        _build(root, "db65", DEFAULT_BITS, vectors),
    )


def _copy_set(root: Path, name: str) -> Path:
    target = root / name
    shutil.copytree(root / "db75-portable", target)
    return target


def _read_manifest(directory: Path) -> dict:
    return json.loads((directory / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(directory: Path, manifest: dict) -> None:
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def _swap_shard(directory: Path, swapped: dict, index: int) -> None:
    shutil.copyfile(
        directory.parent / "db65-portable" / swapped["file"],
        directory / swapped["file"],
    )
    manifest = _read_manifest(directory)
    manifest["shards"][index].update(
        {
            "sha256": _sha256(directory / swapped["file"]),
            "codec": swapped["codec"],
            "code_nbytes": swapped["code_nbytes"],
        }
    )
    _write_manifest(directory, manifest)


def test_baseline_7_plus_5_set_loads(shard_sets):
    root, queries, manifest, _ = shard_sets
    result = _run(root / "db75-portable" / "manifest.json", queries)
    assert result.returncode == 0, _error(result)
    payload = json.loads(result.stdout)
    assert payload["count"] == COUNT
    assert payload["shard_count"] == SHARDS


def test_mixed_lane_shard_is_rejected(shard_sets):
    root, queries, manifest, wrong = shard_sets
    mixed = _copy_set(root, "mixed")
    _swap_shard(mixed, wrong["shards"][1], 1)
    result = _run(mixed / "manifest.json", queries)
    assert result.returncode != 0
    message = _error(result)
    assert "shard lane mismatch" in message
    assert "base_bits=6" in message
    assert "storage.compact_bits=7" in message


def test_cross_shard_lane_disagreement_is_rejected(shard_sets):
    root, queries, manifest, wrong = shard_sets
    mixed = _copy_set(root, "cross-shard")
    _swap_shard(mixed, wrong["shards"][1], 1)
    tampered = _read_manifest(mixed)
    for field in ("compact_codec", "compact_bits", "residual_bits"):
        tampered["storage"].pop(field, None)
    _write_manifest(mixed, tampered)
    result = _run(mixed / "manifest.json", queries)
    assert result.returncode != 0
    message = _error(result)
    assert "shard lane mismatch" in message
    assert "code_nbytes=" in message
    assert "shard-000.mycs" in message


def test_manifest_code_nbytes_disagreement_is_rejected(shard_sets):
    root, queries, manifest, _ = shard_sets
    tampered_dir = _copy_set(root, "code-nbytes")
    tampered = _read_manifest(tampered_dir)
    tampered["shards"][1]["code_nbytes"] += 1
    _write_manifest(tampered_dir, tampered)
    result = _run(tampered_dir / "manifest.json", queries)
    assert result.returncode != 0
    message = _error(result)
    assert "shard lane mismatch" in message
    assert "code_nbytes=" in message
    assert "manifest shards[].code_nbytes" in message


def test_manifest_codec_disagreement_is_rejected(shard_sets):
    root, queries, manifest, _ = shard_sets
    tampered_dir = _copy_set(root, "codec")
    tampered = _read_manifest(tampered_dir)
    tampered["storage"]["compact_codec"] = "packed-d4"
    _write_manifest(tampered_dir, tampered)
    result = _run(tampered_dir / "manifest.json", queries)
    assert result.returncode != 0
    assert "codec=packed-residual-e8" in _error(result)


def test_missing_shard_is_still_rejected(shard_sets):
    root, queries, manifest, _ = shard_sets
    missing = _copy_set(root, "missing")
    (missing / manifest["shards"][1]["file"]).unlink()
    result = _run(missing / "manifest.json", queries)
    assert result.returncode != 0
    assert "missing shard" in _error(result)


def test_checksum_flip_is_still_rejected(shard_sets):
    root, queries, manifest, _ = shard_sets
    flipped = _copy_set(root, "checksum")
    target = flipped / manifest["shards"][1]["file"]
    payload = bytearray(target.read_bytes())
    payload[-1] ^= 0xFF
    target.write_bytes(payload)
    result = _run(flipped / "manifest.json", queries)
    assert result.returncode != 0
    assert "checksum mismatch" in _error(result)


def test_manifest_space_disagreement_is_rejected(shard_sets):
    root, queries, manifest, _ = shard_sets
    tampered_dir = _copy_set(root, "space")
    tampered = _read_manifest(tampered_dir)
    tampered["space"] = "model-b"
    _write_manifest(tampered_dir, tampered)
    result = _run(tampered_dir / "manifest.json", queries)
    assert result.returncode != 0
    message = _error(result)
    assert "shard lane mismatch" in message
    assert "manifest.space=model-b" in message


def test_manifest_lane_hash_disagreement_is_rejected(shard_sets):
    root, queries, manifest, _ = shard_sets
    tampered_dir = _copy_set(root, "lane-hash")
    tampered = _read_manifest(tampered_dir)
    tampered["lane"]["spec_hash"] = "0" * 64
    _write_manifest(tampered_dir, tampered)
    result = _run(tampered_dir / "manifest.json", queries)
    assert result.returncode != 0
    message = _error(result)
    assert "shard lane mismatch" in message
    assert "manifest lane.spec_hash=" in message
