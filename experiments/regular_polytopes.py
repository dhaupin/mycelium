"""Generate regular 4-polytopes and write 4D viewers.

Run: python -m experiments.regular_polytopes
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from mycelium.geometry.regular_polytopes import cell8, cell16, cell24, cell600
from mycelium.geometry.rotation import quat_mul, quat_normalize
from mycelium.viz import save_html

OUT = Path(__file__).resolve().parent / "out"


def quaternion_closure(polytope) -> int:
    """Number of pairwise products that leave the (normalized) vertex set."""
    vertices = polytope.vertices
    unit = vertices / np.linalg.norm(vertices, axis=1)[:, None]
    keys = {tuple(np.round(v, 6)) for v in unit}
    bad = 0
    for a in unit:
        for b in unit:
            product = quat_normalize(quat_mul(a, b))
            if tuple(np.round(product, 6)) not in keys:
                bad += 1
    return bad


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    expected = {
        "8-cell": (cell8, 16, 32),
        "16-cell": (cell16, 8, 24),
        "24-cell": (cell24, 24, 96),
        "600-cell": (cell600, 120, 720),
    }
    for name, (build, n_vertices, n_edges) in expected.items():
        poly = build()
        ok = poly.n_vertices == n_vertices and poly.n_edges == n_edges
        print(
            f"{name:9}: {poly.n_vertices:3d} vertices, {poly.n_edges:4d} edges "
            f"{'ok' if ok else 'MISMATCH'}"
        )

    print(f"600-cell quaternion closure: {quaternion_closure(cell600())} bad products")

    p600 = cell600()
    save_html(
        OUT / "600cell.html",
        groups=[
            {"name": "600-cell", "color": "#7cc7ff", "alpha": 0.5,
             "vertices": p600.vertices, "edges": p600.edges}
        ],
        title="600-cell (120 vertices = unit quaternions)",
    )
    p24 = cell24()
    save_html(
        OUT / "24cell.html",
        groups=[
            {"name": "24-cell (D4 roots)", "color": "#8affc1", "alpha": 0.7,
             "vertices": p24.vertices, "edges": p24.edges}
        ],
        title="24-cell (D4 lattice cell)",
    )
    print(f"wrote {OUT/'600cell.html'} and {OUT/'24cell.html'}")


if __name__ == "__main__":
    main()
