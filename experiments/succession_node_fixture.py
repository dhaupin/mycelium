"""T54: write Python storage generations for the independent Node verifier.

Run from the repository root:

    python -m experiments.succession_node_fixture

The output directory (``labs/data/succession_node`` by default) holds:

* ``single.mycs`` - one compact E8 ``MYCS3`` snapshot (6 base + 5 residual);
* ``shards/`` - a four-shard portable set with ``manifest.json`` and one
  ``MYCS3`` file per shard;
* ``fixture.json`` - the Python reference: ordered keys, payloads, checksums,
  raw code bytes, decoded vector bytes, and top-k for a fixed query set.

``tests/succession_portable.test.mjs`` reads those files with the existing Node
readers and compares every field. The decoded reference is written with the
same float32 store order the Node reader uses (base rounded to float32 before
the residual add), so the decoded bytes compare exactly rather than within a
tolerance.

Do not hand-edit the output. Regenerate and commit the directory together.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

import numpy as np

from mycelium.portable_reader import load_portable
from mycelium.store.succession import Generation, export_portable, write_generation

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-succession-node-fixture@1"
DEFAULT_OUTPUT = ROOT / "labs/data/succession_node"

DIM = 64
COUNT = 128
SEED = 7
TOP_K = 5
E8 = Generation(
    "e8-6-5", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5
)
SHARDED = Generation(
    "e8-4-shard",
    compact=True,
    codec="packed-residual-e8",
    base_bits=6,
    residual_bits=5,
    shards=4,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(value) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(data)


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def make_corpus(count: int = COUNT, dim: int = DIM, seed: int = SEED):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"doc-{index:04d}" for index in range(count)]
    payloads = [
        {"id": key, "bucket": index % 7, "text": f"record {index} for succession"}
        for index, key in enumerate(keys)
    ]
    return keys, vectors, payloads


def make_queries(vectors) -> list[dict]:
    return [
        {"name": "row-000", "vector": vectors[0].tolist()},
        {"name": "row-017", "vector": vectors[17].tolist()},
        {"name": "row-063", "vector": vectors[63].tolist()},
        {
            "name": "blend-010-011-012",
            "vector": ((vectors[10] + vectors[11] + vectors[12]) / 3.0).tolist(),
        },
    ]


def decode_float32(snapshot) -> np.ndarray:
    """Decode codes exactly as the Node reader stores them.

    Node decodes the E8 base into a ``Float32Array`` and then adds the residual
    in place, so the base is rounded to float32 before the add. Mirroring that
    order lets Python and Node compare decoded bytes instead of a tolerance.
    """
    codec = snapshot.codec
    if codec.codec_id != "packed-residual-e8":
        raise ValueError(f"fixture decoder only handles packed-residual-e8, not {codec.codec_id}")
    rows = []
    for code in snapshot.codes:
        base = np.asarray(codec.base.decode(code[: codec.base.nbytes]), dtype=float)
        residual_bytes = code[codec.base.nbytes : codec.base.nbytes + codec.residual_nbytes]
        scale = float(
            np.frombuffer(
                code[codec.base.nbytes + codec.residual_nbytes :], dtype=np.float32
            )[0]
        )
        accumulator = int.from_bytes(residual_bytes, "little")
        residual = np.empty(codec.dim, dtype=float)
        shift = 0
        for index in range(codec.dim):
            residual[index] = ((accumulator >> shift) & codec.residual_mask) - codec.residual_offset
            shift += codec.residual_bits
        rows.append(np.float32(np.float32(base) + residual * scale))
    return np.asarray(rows, dtype=np.float32)


def _decoded_sha256(snapshot) -> str:
    return _sha256_bytes(decode_float32(snapshot).tobytes())


def _merge_top(snapshots, vector, k: int = TOP_K) -> list:
    matches = []
    for snapshot in snapshots:
        matches.extend(snapshot.nearest(vector, k))
    matches.sort(key=lambda match: (match.distance, match.key))
    return matches[:k]


def _top_k_record(name: str, matches) -> dict:
    return {
        "query": name,
        "ids": [match.key for match in matches],
        "distances": [round(float(match.distance), 6) for match in matches],
    }


def _top_k(snapshot, queries: list[dict], k: int = TOP_K) -> list[dict]:
    return [
        _top_k_record(query["name"], snapshot.nearest(query["vector"], k))
        for query in queries
    ]


def _sharded_top_k(snapshots, queries: list[dict], k: int = TOP_K) -> list[dict]:
    return [
        _top_k_record(query["name"], _merge_top(snapshots, query["vector"], k))
        for query in queries
    ]


def _snapshot_record(snapshot, path: Path) -> dict:
    return {
        "count": snapshot.count,
        "dim": snapshot.dim,
        "codec": snapshot.codec.codec_id,
        "base_bits": int(snapshot.manifest.get("base_bits", 0)),
        "residual_bits": int(snapshot.manifest.get("residual_bits", 0)),
        "code_nbytes": snapshot.code_nbytes,
        "file_bytes": path.stat().st_size,
        "file_sha256": _sha256_file(path),
        "keys": snapshot.keys(),
        "payloads": snapshot.payloads,
        "keys_sha256": _sha256_json(snapshot.keys()),
        "payloads_sha256": _sha256_json(snapshot.payloads),
        "codes_sha256": _sha256_bytes(b"".join(snapshot.codes)),
        "decoded_sha256": _decoded_sha256(snapshot),
    }


def build_fixture(output: Path) -> dict:
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    keys, vectors, payloads = make_corpus()
    queries = make_queries(vectors)

    with tempfile.TemporaryDirectory(prefix="mycelium-succession-node-") as temporary:
        work = Path(temporary)

        single_db = write_generation(work / "single.myc", E8, keys, vectors, payloads)
        single_path = output / "single.mycs"
        export_portable(single_db, E8, single_path, DIM)

        shard_db = write_generation(work / "shard.myc", SHARDED, keys, vectors, payloads)
        shard_dir = output / "shards"
        shard_manifest = export_portable(shard_db, SHARDED, shard_dir, DIM)

    single = load_portable(single_path, apply_delta=False)
    single_record = _snapshot_record(single, single_path)
    single_record["file"] = single_path.name
    single_record["checksum"] = "sha256"
    single_record["top_k"] = _top_k(single, queries)

    shard_records = []
    shard_snapshots = []
    for entry in shard_manifest["shards"]:
        path = shard_dir / entry["file"]
        snapshot = load_portable(path, apply_delta=False)
        shard_snapshots.append(snapshot)
        record = _snapshot_record(snapshot, path)
        record.update(
            {
                "id": entry["id"],
                "file": entry["file"],
                "manifest_sha256": entry["sha256"],
                "manifest_count": entry["count"],
                "manifest_codec": entry["codec"],
                "manifest_code_nbytes": entry["code_nbytes"],
            }
        )
        shard_records.append(record)

    global_keys = [key for snapshot in shard_snapshots for key in snapshot.keys()]
    global_payloads = [item for snapshot in shard_snapshots for item in snapshot.payloads]
    sharded = {
        "manifest": "shards/manifest.json",
        "schema": shard_manifest["schema"],
        "spec_hash": shard_manifest["spec_hash"],
        "shard_count": shard_manifest["shard_count"],
        "dim": shard_manifest["dim"],
        "storage": shard_manifest["storage"],
        "count": len(global_keys),
        "keys": global_keys,
        "payloads": global_payloads,
        "keys_sha256": _sha256_json(global_keys),
        "payloads_sha256": _sha256_json(global_payloads),
        "shards": shard_records,
        "top_k": _sharded_top_k(shard_snapshots, queries),
    }

    fixture = {
        "schema": SCHEMA,
        "generator": "python -m experiments.succession_node_fixture",
        "dataset": {"count": COUNT, "dim": DIM, "seed": SEED},
        "top_k": TOP_K,
        "lane": {
            "codec": "packed-residual-e8",
            "base_bits": 6,
            "residual_bits": 5,
        },
        "queries": queries,
        "single": single_record,
        "sharded": sharded,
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
        "succession node fixture: "
        f"{fixture['single']['count']} single, "
        f"{fixture['sharded']['count']} in {fixture['sharded']['shard_count']} shards "
        f"({output})"
    )


if __name__ == "__main__":
    main()
