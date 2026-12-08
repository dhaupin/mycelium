"""Compare fixed-width packed D4 and E8 codes at matched bytes.

Run: python -m experiments.packed_e8
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from experiments.d4_real import load_embeddings
from experiments.d4_store import clustered
from mycelium.store.packed import (
    PackedD4Codec,
    PackedD4PQIndex,
    PackedE8Codec,
    PackedE8PQIndex,
)

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"

CODECS = [
    ("d4_6", PackedD4Codec, 6, PackedD4PQIndex),
    ("d4_8", PackedD4Codec, 8, PackedD4PQIndex),
    ("e8_6", PackedE8Codec, 6, PackedE8PQIndex),
    ("e8_8", PackedE8Codec, 8, PackedE8PQIndex),
]


def _truth(data, queries):
    return [
        set(np.argsort(np.sum((data - query) ** 2, axis=1))[:10])
        for query in queries
    ]


def _evaluate(data, queries, truth, codec_class, bits, index_class):
    codec = codec_class(data.shape[1], bits).fit(data)
    mse = codec.reconstruction_mse(data)
    index = index_class(data.shape[1], bits=bits, candidates=300).add(data)
    hits = 0
    start = time.perf_counter()
    for query, expected in zip(queries, truth):
        ids, _ = index.search(query, k=10)
        hits += len(set(ids) & expected)
    elapsed = time.perf_counter() - start
    return {
        "bits": bits,
        "bytes": codec.nbytes,
        "compression": round(codec.compression_ratio, 3),
        "mse": round(mse, 5),
        "recall_10": round(hits / (len(queries) * 10), 4),
        "search_ms": round(elapsed / len(queries) * 1000.0, 3),
    }


def run():
    rng = np.random.default_rng(11)
    synthetic = clustered(rng, 5000, 64, 50, 0.25, 2.0)
    synthetic_queries = clustered(rng, 200, 64, 50, 0.25, 2.0)

    real, real_meta = load_embeddings(64)
    real = np.asarray(real, dtype=float)
    real_queries = real[:200]
    real_data = real[200:]

    datasets = {
        "synthetic": (synthetic, synthetic_queries),
        "real": (real_data, real_queries),
    }
    report = {
        "synthetic": {
            "n": len(synthetic),
            "queries": len(synthetic_queries),
            "dim": 64,
            "codecs": {},
        },
        "real": {
            "source": real_meta["source"],
            "n": len(real_data),
            "queries": len(real_queries),
            "dim": int(real.shape[1]),
            "codecs": {},
        },
    }
    for key, (data, queries) in datasets.items():
        truth = _truth(data, queries)
        for name, codec_class, bits, index_class in CODECS:
            report[key]["codecs"][name] = _evaluate(
                data, queries, truth, codec_class, bits, index_class
            )
    return report


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "packed_e8_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
