"""Construction of duoprisms {p} x {q} in R^4.

A duoprism is the Cartesian product of two regular polygons, placed in two
orthogonal planes. The {5}x{12} duoprism ("pitwadip") has 5*12 = 60 vertices,
12 pentagonal-prism cells and 5 dodecagonal-prism cells (17 facets total).
"""

from __future__ import annotations

import numpy as np

from .polytope import Polytope


def polygon_vertices(n: int, radius: float = 1.0, phase: float = 0.0) -> np.ndarray:
    """Vertices of a regular ``n``-gon, shape (n, 2)."""
    if n < 3:
        raise ValueError("a polygon needs at least 3 vertices")
    angles = phase + 2.0 * np.pi * np.arange(n) / n
    return np.stack([radius * np.cos(angles), radius * np.sin(angles)], axis=1)


def duoprism(
    p: int,
    q: int,
    radius_p: float = 1.0,
    radius_q: float = 1.0,
    phase_p: float = 0.0,
    phase_q: float = 0.0,
) -> Polytope:
    """The duoprism {p} x {q} in R^4.

    Vertex ``(i, j)`` is ``(A_i, B_j)`` with ``A`` a p-gon in the xy-plane and
    ``B`` a q-gon in the zw-plane.
    """
    A = polygon_vertices(p, radius_p, phase_p)
    B = polygon_vertices(q, radius_q, phase_q)

    verts = np.empty((p * q, 4), dtype=float)
    index: dict[tuple[int, int], int] = {}
    k = 0
    for i in range(p):
        for j in range(q):
            verts[k, :2] = A[i]
            verts[k, 2:] = B[j]
            index[(i, j)] = k
            k += 1

    edges: list[tuple[int, int]] = []
    for i in range(p):
        for j in range(q):
            # ring in the q-gon direction (fixed i)
            edges.append((index[(i, j)], index[(i, (j + 1) % q)]))
            # ring in the p-gon direction (fixed j)
            edges.append((index[(i, j)], index[((i + 1) % p, j)]))

    return Polytope(verts, edges)


def duoprism_cells(p: int, q: int) -> list[tuple[str, list[tuple[int, int]]]]:
    """Combinatorial cells of {p} x {q} as (label, list of (i, j) vertices).

    Returns p prism cells (one per q-gon side) and q prism cells (one per
    p-gon side). Useful for reporting/face-count checks.
    """
    cells: list[tuple[str, list[tuple[int, int]]]] = []
    for i in range(p):
        cells.append((f"q-prism@{i}", [(i, j) for j in range(q)]))
    for j in range(q):
        cells.append((f"p-prism@{j}", [(i, j) for i in range(p)]))
    return cells
