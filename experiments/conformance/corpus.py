"""Golden corpus loading and the Python oracle receipt.

The corpus is generated once by ``python -m experiments.conformance.generate``
and committed. Every runtime is compared against it; nothing here regenerates
or refits the frozen manifest, so a codec drift cannot hide behind a refit.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from mycelium.portable import read_snapshot
from mycelium.store.delta import read_delta
from mycelium.store.lane_spec import LaneSpec
from mycelium.store.packed import PackedD4Codec, PackedResidualE8Codec

from . import spec

ROOT = Path(__file__).resolve().parents[2]
CORPUS_PATH = ROOT / "experiments/conformance/golden/corpus.json"
GOLDEN_DIR = CORPUS_PATH.parent


def load_corpus() -> dict:
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


def lane_names(corpus: dict) -> list[str]:
    return list(corpus["lanes"])


def snapshot_path(corpus: dict, name: str) -> Path:
    return GOLDEN_DIR / corpus["lanes"][name]["snapshot"]


def codec_from_manifest(manifest: dict):
    """Build the product codec from a manifest without refitting it."""
    dim = int(manifest["dim"])
    if manifest["codec"] == "packed-d4":
        codec = PackedD4Codec(dim, int(manifest["bits"]))
        blocks = codec.n_blocks
        codec.center = np.asarray(manifest["center"], dtype=float).reshape(blocks, 4)
        codec.scale = np.asarray(manifest["scale"], dtype=float).reshape(blocks)
        return codec
    codec = PackedResidualE8Codec(
        dim, int(manifest["base_bits"]), int(manifest["residual_bits"])
    )
    blocks = dim // 8
    codec.base.center = np.asarray(manifest["base_center"], dtype=float).reshape(blocks, 8)
    codec.base.scale = np.asarray(manifest["base_scale"], dtype=float).reshape(blocks)
    return codec


def _sha256(parts) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part)
    return digest.hexdigest()


def decoded_sha256(vectors) -> str:
    return _sha256(np.asarray(vector, dtype="<f8").tobytes() for vector in vectors)


def codes_sha256(codes) -> str:
    return _sha256(bytes(code) for code in codes)


def top_k_indices(decoded, queries, k: int) -> list[list[int]]:
    results = []
    for query in queries:
        distances = np.sum((decoded - np.asarray(query, dtype=float)) ** 2, axis=1)
        order = np.argsort(distances, kind="stable")[:k]
        results.append([int(index) for index in order])
    return results


def top_k_keys(decoded, queries, k: int, keys: list[str]) -> list[list[str]]:
    return [
        [keys[index] for index in row]
        for row in top_k_indices(decoded, queries, k)
    ]


def top_k_distances(decoded, queries, k: int) -> list[list[float]]:
    results = []
    for query in queries:
        distances = np.sum((decoded - np.asarray(query, dtype=float)) ** 2, axis=1)
        order = np.argsort(distances, kind="stable")[:k]
        results.append([round(float(distances[index]), 6) for index in order])
    return results


def python_lane_receipt(corpus: dict, name: str, k: int = 3, path: Path | None = None) -> dict:
    """Read the golden snapshot with the product reader and decode it."""
    meta = corpus["lanes"][name]
    manifest, codes, magic = read_snapshot(path or snapshot_path(corpus, name))
    codec = codec_from_manifest(manifest)
    per_code = [codes[index * codec.nbytes : (index + 1) * codec.nbytes]
                for index in range(manifest["count"])]
    decoded = np.asarray([codec.decode(code) for code in per_code])
    reencoded = [codec.encode(vector) for vector in corpus["vectors"]]
    refit = _refit_delta(manifest, corpus["vectors"], codec)
    return {
        "count": manifest["count"],
        "dim": manifest["dim"],
        "codec": manifest["codec"],
        "code_nbytes": manifest["code_nbytes"],
        "lane_id": LaneSpec.from_lane_id(meta["lane_id"]).lane_id(),
        "magic": magic.decode("ascii").strip(),
        "keys": manifest["keys"],
        "payloads": manifest["payloads"],
        "codes_sha256": codes_sha256(per_code),
        "decoded_sha256": decoded_sha256(decoded),
        "top_k": top_k_keys(decoded, corpus["queries"], k, manifest["keys"]),
        "top_k_distances": top_k_distances(decoded, corpus["queries"], k),
        "reencode_matches_golden": [code.hex() for code in reencoded] == meta["codes_hex"],
        "fit_max_delta": refit,
    }


def _refit_delta(manifest: dict, vectors, codec) -> float:
    """Largest absolute difference between a fresh fit and the frozen manifest."""
    if manifest["codec"] == "packed-d4":
        fresh = PackedD4Codec(codec.dim, codec.bits).fit(vectors)
        pairs = [(fresh.center, codec.center), (fresh.scale, codec.scale)]
    else:
        fresh = PackedResidualE8Codec(
            codec.dim, codec.base_bits, codec.residual_bits
        ).fit(vectors)
        pairs = [(fresh.base.center, codec.base.center), (fresh.base.scale, codec.base.scale)]
    worst = 0.0
    for left, right in pairs:
        worst = max(worst, float(np.max(np.abs(np.asarray(left) - np.asarray(right)))))
    return worst


def python_receipt(corpus: dict, k: int = 3) -> dict:
    return {
        "lanes": {
            name: python_lane_receipt(corpus, name, k) for name in lane_names(corpus)
        },
        "delta": python_delta_receipt(corpus),
    }


def python_delta_receipt(corpus: dict) -> dict:
    path = GOLDEN_DIR / corpus["delta"]["file"]
    journal = read_delta(path)
    records = []
    for record in journal.records:
        records.append(
            {
                "op": record.op,
                "key": record.key,
                "payload": record.payload,
                "vector_sha256": None
                if record.vector is None
                else _sha256([np.asarray(record.vector, dtype="<f4").tobytes()]),
            }
        )
    return {
        "bytes": path.stat().st_size,
        "sha256": spec.sha256_hex(path.read_bytes()),
        "version": journal.version,
        "records": records,
        "deletes": journal.deletes,
    }
