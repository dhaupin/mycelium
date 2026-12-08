"""Compare E8 and D4 product quantization at matched settings.

Run: python -m experiments.e8_vs_d4
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from experiments.d4_real import load_embeddings
from experiments.d4_store import _measure, clustered
from mycelium.lattice import d4, e8
from mycelium.store import (
    D4PQIndex,
    D4ProductQuantizer,
    E8PQIndex,
    E8ProductQuantizer,
    code_bits,
)

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"
MATCHED_DENSITY = 2.0**0.125


def _d4_key_bits(pq, vector):
    return sum(int(key).bit_length() for key in pq.encode(vector))


def _d4_coord_bits(pq, vector):
    return sum(
        int(abs(coordinate)).bit_length()
        for key in pq.encode(vector)
        for coordinate in d4.decode(key)
    )


def _e8_bits(pq, vector):
    return code_bits(pq.encode(vector))


def _quantizer_row(pq, sample, bit_fn):
    return {
        "mse": round(pq.reconstruction_mse(sample), 6),
        "bits": round(float(np.mean([bit_fn(pq, vector) for vector in sample])), 2),
    }


def _bench(data, queries):
    sample = data[:600]

    d4pq = D4ProductQuantizer(64, affine=True).fit(data)
    d4_row = _quantizer_row(d4pq, sample, _d4_key_bits)
    d4_row["coord_bits"] = _quantizer_row(d4pq, sample, _d4_coord_bits)["bits"]
    d4_row["blocks"] = 16
    d4_index = D4PQIndex(64, candidates=300, affine=True).add(data)
    d4_row["recall_100"] = _measure(d4_index, queries, data, candidates=100)
    d4_row["recall_300"] = _measure(d4_index, queries, data, candidates=300)

    e8_rows = {}
    for name, scale in (
        ("same_scale", 1.0),
        ("matched_density", MATCHED_DENSITY),
        ("fine", 0.8),
    ):
        pq = E8ProductQuantizer(64, affine=True, cell_scale=scale).fit(data)
        row = _quantizer_row(pq, sample, _e8_bits)
        row["cell_scale"] = round(scale, 6)
        row["blocks"] = 8
        index = E8PQIndex(64, candidates=300, affine=True, cell_scale=scale).add(data)
        row["recall_100"] = _measure(index, queries, data, candidates=100)
        row["recall_300"] = _measure(index, queries, data, candidates=300)
        e8_rows[name] = row

    return {"d4": d4_row, "e8": e8_rows}


def run():
    rng = np.random.default_rng(11)
    g_d4 = d4.normalized_second_moment(rng.uniform(-6, 6, (40000, 4)), "d4")
    g_e8 = e8.normalized_second_moment(rng.uniform(-6, 6, (40000, 8)))
    theory = {
        "g_d4": round(g_d4, 6),
        "g_e8": round(g_e8, 6),
        "e8_advantage_pct": round((1.0 - g_e8 / g_d4) * 100.0, 2),
    }

    rng = np.random.default_rng(7)
    data = clustered(rng, 10000, 64, 100, 0.25, 2.0)
    queries = clustered(rng, 200, 64, 100, 0.25, 2.0)
    synthetic = {"n": 10000, "queries": 200, "dim": 64, **_bench(data, queries)}

    embeddings, meta = load_embeddings(64, seed=7)
    rng = np.random.default_rng(7)
    order = rng.permutation(len(embeddings))
    train = embeddings[order[:8000]]
    real_queries = embeddings[order[8000:8300]]
    real = {
        "n": 8000,
        "queries": 300,
        "dim": 64,
        "dataset": meta,
        **_bench(train, real_queries),
    }

    return {"theory": theory, "synthetic": synthetic, "real": real}


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "e8_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
