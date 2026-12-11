"""T80: write lane-visibility snapshots for the independent Node reader.

Run from the repository root:

    python -m experiments.lane_visibility_node_fixture

The output directory (``labs/data/lane_visibility_node`` by default) holds:

* ``public.mycs`` - one public ``MYCS3`` snapshot;
* ``private.mycs`` - the same lane marked private;
* ``shards/`` - a portable shard set as Python exports it (top-level public,
  storage private, every shard ``MYCS3`` public);
* ``shards-private/`` - the same shard set with a consistent private scope;
* ``fixture.json`` - the Python reference values the Node tests compare.

Python's portable export gate refuses to write a private ``MYCS3``: a private
lane only leaves the machine through ``release_lane=True``, which rewrites the
manifest to public. The private fixtures here are therefore produced by
re-tagging a Python export and recomputing its SHA-256 checksum. They model a
local private lane that a future writer may emit; they are not a bypass of the
release gate.

Do not hand-edit the output. Regenerate and commit the directory together.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import tempfile
import zlib
from pathlib import Path

import numpy as np

from mycelium.portable import export_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store import MyceliumKV
from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-lane-visibility-node-fixture@1"
DEFAULT_OUTPUT = ROOT / "labs/data/lane_visibility_node"

DIM = 16
COUNT = 4
SHARDS = 2
MAGIC = b"MYCS3\n"


def make_corpus(count: int = COUNT, dim: int = DIM):
    vectors = (np.arange(count * dim, dtype=np.float32).reshape(count, dim) + 1.0) / 10.0
    keys = [f"doc-{index:02d}" for index in range(count)]
    payloads = [
        {"id": key, "bucket": index % 2, "text": f"visibility record {index}"}
        for index, key in enumerate(keys)
    ]
    return keys, vectors, payloads


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def retag_visibility(path: Path, visibility: str) -> None:
    """Rewrite a ``MYCS3`` manifest field and its SHA-256 checksum."""
    raw = path.read_bytes()
    if raw[: len(MAGIC)] != MAGIC:
        raise ValueError(f"not a MYCS3 snapshot: {path}")
    manifest_length = struct.unpack("<I", raw[len(MAGIC) : len(MAGIC) + 4])[0]
    manifest_start = len(MAGIC) + 4
    manifest_end = manifest_start + manifest_length
    manifest = json.loads(zlib.decompress(raw[manifest_start:manifest_end]))
    manifest["lane_visibility"] = visibility
    encoded = json.dumps(manifest, separators=(",", ":"), allow_nan=False).encode("utf-8")
    compressed = zlib.compress(encoded, 9)
    body = (
        MAGIC
        + struct.pack("<I", len(compressed))
        + compressed
        + raw[manifest_end:-32]
    )
    digest = hashlib.sha256(body[len(MAGIC) :]).digest()
    path.write_bytes(body + digest)


def write_store(root: Path, name: str, keys, vectors, payloads, visibility: str) -> Path:
    store = MyceliumKV(
        DIM,
        compact=True,
        path=root / name,
        lane_visibility=visibility,
        auto_flush=False,
        fsync=False,
    )
    store.put_many(keys, vectors, payloads)
    store.flush()
    return store.path


def _snapshot_record(path: Path, visibility: str) -> dict:
    snapshot = load_portable(path, apply_delta=False)
    return {
        "file": path.name,
        "count": snapshot.count,
        "dim": snapshot.dim,
        "codec": snapshot.codec.codec_id,
        "code_nbytes": snapshot.code_nbytes,
        "lane_visibility": visibility,
        "file_sha256": _sha256_file(path),
    }


def _retag_shard_set(directory: Path, visibility: str) -> dict:
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["shards"]:
        target = directory / entry["file"]
        retag_visibility(target, visibility)
        entry["sha256"] = _sha256_file(target)
    manifest["lane_visibility"] = visibility
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_fixture(output: Path) -> dict:
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    keys, vectors, payloads = make_corpus()

    with tempfile.TemporaryDirectory(prefix="mycelium-lane-visibility-") as temporary:
        work = Path(temporary)

        public_path = output / "public.mycs"
        export_snapshot(
            write_store(work, "public.myc", keys, vectors, payloads, "public"),
            public_path,
            fsync=False,
        )

        private_path = output / "private.mycs"
        export_snapshot(
            write_store(work, "private.myc", keys, vectors, payloads, "private"),
            private_path,
            fsync=False,
            release_lane=True,
        )
        retag_visibility(private_path, "private")

        shard_db = ShardedDB(
            work / "shards",
            dim=DIM,
            shards=SHARDS,
            compact=True,
            lane_visibility="private",
        )
        shard_db.put_many(keys, vectors, payloads)
        shard_manifest = shard_db.export_portable(
            output / "shards", fsync=False, release_lane=True
        )
        shard_db.close()

    shards_dir = output / "shards"
    private_dir = output / "shards-private"
    shutil.copytree(shards_dir, private_dir)
    private_manifest = _retag_shard_set(private_dir, "private")

    shards = [
        {
            "id": entry["id"],
            "file": entry["file"],
            "count": entry["count"],
            "lane_visibility": "public",
            "sha256": entry["sha256"],
        }
        for entry in shard_manifest["shards"]
    ]
    private_shards = [
        {
            "id": entry["id"],
            "file": entry["file"],
            "count": entry["count"],
            "lane_visibility": "private",
            "sha256": entry["sha256"],
        }
        for entry in private_manifest["shards"]
    ]

    fixture = {
        "schema": SCHEMA,
        "generator": "python -m experiments.lane_visibility_node_fixture",
        "dataset": {"count": COUNT, "dim": DIM, "shards": SHARDS},
        "public": _snapshot_record(public_path, "public"),
        "private": _snapshot_record(private_path, "private"),
        "sharded": {
            "manifest": "shards/manifest.json",
            "lane_visibility": shard_manifest["lane_visibility"],
            "storage_lane_visibility": shard_manifest["storage"]["lane_visibility"],
            "shard_count": shard_manifest["shard_count"],
            "count": COUNT,
            "dim": DIM,
            "shards": shards,
        },
        "sharded_private": {
            "manifest": "shards-private/manifest.json",
            "lane_visibility": private_manifest["lane_visibility"],
            "storage_lane_visibility": private_manifest["storage"]["lane_visibility"],
            "shard_count": private_manifest["shard_count"],
            "count": COUNT,
            "dim": DIM,
            "shards": private_shards,
        },
    }
    (output / "fixture.json").write_text(
        json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return fixture


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    output = Path(args.output)
    fixture = build_fixture(output)
    print(
        "lane visibility node fixture: "
        f"{fixture['public']['count']} public, {fixture['private']['count']} private, "
        f"{fixture['sharded']['count']} in {fixture['sharded']['shard_count']} shards "
        f"({output})"
    )


if __name__ == "__main__":
    main()
