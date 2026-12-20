"""Regenerate the golden conformance corpus.

Run from the repository root:

    python -m experiments.conformance.generate

This is the only writer of ``experiments/conformance/golden/``. The corpus is
small on purpose: six 64D vectors across five lanes (E8 6+5, E8 7+5, D4 6, and
the two opt-in high-recall lanes E8-HP 6+10 and E8-E8 6+10) plus four delta
records. Review the diff before committing; a change here means the reference
bytes moved.

The snapshot bytes are built with the canonical framing in ``spec.py`` from a
frozen ``created`` timestamp so regeneration is deterministic. The harness also
exports the same corpus through the product writer and checks that its codes
match these bytes; see ``harness._product_writer``.
"""

from __future__ import annotations

import json
import zlib

import numpy as np

from mycelium.store.codec_hp import (
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
)
from mycelium.store.delta import DeltaRecord, append_delta
from mycelium.store.packed import PackedD4Codec, PackedResidualE8Codec

from . import corpus as corpus_module
from . import spec

DIM = 64
COUNT = 6
SEED = 20261210
CREATED = "2026-12-10T00:00:00+00:00"
LANES = {
    "e8_6_5": ("e8.v1.d64.b8.q6.r5", PackedResidualE8Codec(DIM, 6, 5)),
    "e8_7_5": ("e8.v1.d64.b8.q7.r5", PackedResidualE8Codec(DIM, 7, 5)),
    "d4_6": ("d4.v1.d64.b4.q6", PackedD4Codec(DIM, 6)),
    "e8_hp_6_10": (
        "e8-hp.v1.d64.b8.q6.r10",
        PackedResidualE8HPCodec(DIM, 6, 10),
    ),
    "e8_e8_6_10": (
        "e8-e8.v1.d64.b8.q6.r10",
        PackedResidualE8LatticeCodec(DIM, 6, 10),
    ),
}


def _payloads() -> list[dict]:
    return [
        {"text": f"vector {index}", "metadata": {"index": index}}
        for index in range(COUNT)
    ]


def _vectors() -> np.ndarray:
    return np.random.default_rng(SEED).normal(size=(COUNT, DIM))


def _manifest(codec, keys: list[str], payloads: list[dict]) -> dict:
    manifest = codec.describe()
    manifest.update(
        {
            "format": "mycelium-snapshot",
            "version": 2,
            "created": CREATED,
            "dim": DIM,
            "count": COUNT,
            "metric": "l2",
            "lane_visibility": "public",
            "keys": keys,
            "payloads": payloads,
        }
    )
    return manifest


def build() -> dict:
    vectors = _vectors()
    keys = [f"vec-{index:03d}" for index in range(COUNT)]
    payloads = _payloads()
    queries = [
        vectors[0] * 0.75 + vectors[1] * 0.25,
        vectors[2] * 0.6 + vectors[3] * 0.4,
    ]
    golden = corpus_module.GOLDEN_DIR
    golden.mkdir(parents=True, exist_ok=True)

    lanes = {}
    for name, (lane_id, codec) in LANES.items():
        codec.fit(vectors)
        codes = [codec.encode(vector) for vector in vectors]
        decoded = [codec.decode(code) for code in codes]
        manifest = _manifest(codec, keys, payloads)
        manifest_bytes = json.dumps(
            manifest, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        raw = spec.build_snapshot(zlib.compress(manifest_bytes, 9), b"".join(codes))
        snapshot = f"{name}.mycs"
        (golden / snapshot).write_bytes(raw)
        lanes[name] = {
            "lane_id": lane_id,
            "codec": manifest["codec"],
            "base_bits": manifest.get("base_bits", manifest.get("bits")),
            "residual_bits": manifest.get("residual_bits"),
            "code_nbytes": manifest["code_nbytes"],
            "snapshot": snapshot,
            "snapshot_bytes": len(raw),
            "snapshot_sha256": spec.sha256_hex(raw),
            "manifest_sha256": spec.sha256_hex(manifest_bytes),
            "codes_sha256": corpus_module.codes_sha256(codes),
            "decoded_sha256": corpus_module.decoded_sha256(decoded),
            "codes_hex": [code.hex() for code in codes],
        }

    delta_spec = [
        (1, "vec-000", 0, payloads[0]),
        (1, "vec-001", 1, payloads[1]),
        (2, "vec-002", None, None),
        (1, "extra-000", 3, {"text": "extra"}),
    ]
    delta_records = [
        DeltaRecord(
            op=op,
            key=key,
            vector=None if index is None else vectors[index],
            payload=payload,
        )
        for op, key, index, payload in delta_spec
    ]
    delta_path = golden / "puts.mycd"
    delta_path.unlink(missing_ok=True)
    journal = append_delta(delta_path, delta_records, fsync=False)

    return {
        "schema": "mycelium-conformance-corpus@1",
        "dim": DIM,
        "count": COUNT,
        "seed": SEED,
        "keys": keys,
        "payloads": payloads,
        "vectors": vectors.tolist(),
        "queries": [query.tolist() for query in queries],
        "lanes": lanes,
        "delta": {
            "file": "puts.mycd",
            "bytes": delta_path.stat().st_size,
            "sha256": spec.sha256_hex(delta_path.read_bytes()),
            "version": journal.version,
            "deletes": journal.deletes,
            "records": [
                {
                    "op": op,
                    "key": key,
                    "payload": payload,
                    "vector": index,
                }
                for op, key, index, payload in delta_spec
            ],
        },
    }


def main() -> None:
    corpus = build()
    corpus_module.CORPUS_PATH.write_text(
        json.dumps(corpus, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    total = sum(
        path.stat().st_size for path in corpus_module.GOLDEN_DIR.iterdir() if path.is_file()
    )
    print(json.dumps({
        "corpus": str(corpus_module.CORPUS_PATH.relative_to(corpus_module.ROOT)),
        "lanes": list(corpus["lanes"]),
        "golden_bytes": total,
    }, indent=2))


if __name__ == "__main__":
    main()
