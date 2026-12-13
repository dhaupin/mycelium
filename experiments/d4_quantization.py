"""D4 quantization experiments: exact decoding, error, keys, and an ANN index.

Run: python -m experiments.d4_quantization
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import numpy as np

from mycelium.lattice import d4
from mycelium.viz import save_html, viewer_data as build_viewer_data

OUT = Path(__file__).resolve().parent / "out"


def _edges(vertices: np.ndarray) -> list[tuple[int, int]]:
    n = len(vertices)
    dist = np.linalg.norm(vertices[:, None] - vertices[None], axis=2)
    np.fill_diagonal(dist, np.inf)
    dmin = dist.min()
    return [
        (i, j)
        for i in range(n)
        for j in range(i + 1, n)
        if dist[i, j] <= dmin + 1e-9
    ]


def viewer_data() -> dict:
    """Return the D4 viewer payload shared by the standalone page and the site."""
    vertices = d4.voronoi_vertices()
    rng = np.random.default_rng(11)
    sample = d4.quantize_batch(rng.uniform(-2, 2, (160, 4))).astype(float)
    return build_viewer_data(
        groups=[
            {
                "name": "24-cell Voronoi cell",
                "color": "#8affc1",
                "alpha": 0.75,
                "vertices": vertices,
                "edges": _edges(vertices),
            }
        ],
        points=[
            {
                "name": "kissing vectors (24)",
                "color": "#ffb347",
                "vertices": d4.kissing_vectors().astype(float),
            },
            {"name": "D4 points (sample)", "color": "#4aa3ff", "vertices": sample},
        ],
    )


def build_viewer(path: str | Path) -> None:
    """Write the D4 Voronoi-cell viewer (also used by the site builder)."""
    save_html(
        path,
        **viewer_data(),
        title="D4 quantizer: 24-cell Voronoi cell + 24 kissing vectors",
    )


def _brute_nearest(v: np.ndarray, data: np.ndarray) -> int:
    return int(np.argmin(np.sum((data - v) ** 2, axis=1)))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)

    # 1. exactness of the nearest-point decoder against a local brute force
    mismatches = 0
    for _ in range(300):
        v = rng.uniform(-3, 3, 4)
        point = d4.nearest_d4(v)
        base = np.floor(v).astype(int)
        best = np.inf
        for offset in np.ndindex(5, 5, 5, 5):
            x = base + np.array(offset) - 2
            if int(x.sum()) % 2:
                continue
            best = min(best, float(np.sum((v - x) ** 2)))
        if np.sum((v - point) ** 2) > best + 1e-9:
            mismatches += 1

    # 2. scale-free quantization error versus Z^4
    vectors = rng.uniform(-1, 1, (40000, 4))
    g_d4 = d4.normalized_second_moment(vectors, "d4")
    g_z4 = d4.normalized_second_moment(vectors, "z4")

    # 3. integer keys for quantized points
    points = d4.quantize_batch(rng.uniform(-30, 30, (20000, 4)))
    keys = [d4.encode(point) for point in points]
    counts = Counter(keys)
    key_stats = {
        "points": len(keys),
        "unique_keys": len(counts),
        "mean_bucket": round(len(keys) / len(counts), 3),
        "max_bucket": max(counts.values()),
    }

    # 4. D4-cell ANN index: search the query cell and its 24 neighbours
    n = 20000
    data = rng.uniform(-6, 6, (n, 4))
    cells: dict[tuple[int, ...], list[int]] = {}
    for index, x in enumerate(data):
        cell = tuple(int(c) for c in d4.nearest_d4(x))
        cells.setdefault(cell, []).append(index)

    queries = rng.uniform(-6, 6, (300, 4))
    ann = {}
    for rings in (0, 1):
        hits = 0
        candidates = 0
        t0 = time.time()
        for v in queries:
            cell = d4.nearest_d4(v)
            keyset = {tuple(int(c) for c in cell)}
            if rings:
                keyset |= {tuple(int(c) for c in q) for q in d4.neighbours(cell)}
            ids: list[int] = []
            for key in keyset:
                ids.extend(cells.get(key, []))
            candidates += len(ids)
            predicted = -1
            if ids:
                distances = np.sum((data[ids] - v) ** 2, axis=1)
                predicted = ids[int(np.argmin(distances))]
            hits += predicted == _brute_nearest(v, data)
        ann[f"rings_{rings}"] = {
            "recall": round(hits / len(queries), 4),
            "avg_candidates": round(candidates / len(queries), 2),
            "candidate_fraction": round(candidates / len(queries) / n, 5),
            "seconds": round(time.time() - t0, 3),
        }

    t0 = time.time()
    for v in queries:
        _brute_nearest(v, data)
    brute_ms = (time.time() - t0) / len(queries) * 1000

    report = {
        "exactness": {"queries": 300, "mismatches": mismatches},
        "normalized_second_moment": {
            "d4": round(g_d4, 6),
            "z4": round(g_z4, 6),
            "gain_percent": round((g_z4 - g_d4) / g_z4 * 100, 2),
        },
        "keys": key_stats,
        "ann": {
            "n": n,
            "queries": len(queries),
            "occupied_cells": len(cells),
            "brute_ms_per_query": round(brute_ms, 3),
            **ann,
        },
    }
    (OUT / "d4_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    build_viewer(OUT / "d4.html")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
