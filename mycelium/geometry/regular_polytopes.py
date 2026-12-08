"""Vertices and 1-skeletons of the regular 4-polytopes.

The 600-cell is the 4D analogue of the pentagon's 5-fold structure: its 120
vertices are exactly the unit quaternions of the binary icosahedral group, so
they are closed under quaternion multiplication. That is the cleanest sense in
which 4D geometry offers a "successor to vectors": rotations become numbers you
can multiply.

The 24-cell is the Voronoi cell of the D4 lattice (the densest lattice packing
in 4D); its vertices are the 24 roots of D4.
"""

from __future__ import annotations

from itertools import combinations, permutations, product

import numpy as np

from .polytope import Polytope

PHI = (1.0 + 5.0**0.5) / 2.0


def _even_permutations(n: int) -> list[tuple[int, ...]]:
    result = []
    for p in permutations(range(n)):
        inversions = sum(p[i] > p[j] for i in range(n) for j in range(i + 1, n))
        if inversions % 2 == 0:
            result.append(p)
    return result


def _dedupe(points: list[list[float]], decimals: int = 9) -> np.ndarray:
    arr = np.asarray(points, dtype=float)
    _, idx = np.unique(np.round(arr, decimals), axis=0, return_index=True)
    return arr[np.sort(idx)]


def _polytope_from_vertices(vertices: np.ndarray, tol: float = 1e-6) -> Polytope:
    """Connect vertices at the minimum inter-vertex distance."""
    n = len(vertices)
    dist = np.linalg.norm(vertices[:, None, :] - vertices[None, :, :], axis=2)
    np.fill_diagonal(dist, np.inf)
    dmin = dist.min()
    edges = [(i, j) for i in range(n) for j in range(i + 1, n) if dist[i, j] <= dmin + tol]
    return Polytope(vertices, edges)


def cell8() -> Polytope:
    """Tesseract / 8-cell: 16 vertices, 32 edges."""
    vertices = np.array(list(product((1.0, -1.0), repeat=4)))
    return _polytope_from_vertices(vertices)


def cell16() -> Polytope:
    """16-cell: 8 vertices, 24 edges."""
    vertices = []
    for i in range(4):
        for s in (1.0, -1.0):
            v = [0.0, 0.0, 0.0, 0.0]
            v[i] = s
            vertices.append(v)
    return _polytope_from_vertices(_dedupe(vertices))


def cell24() -> Polytope:
    """24-cell: 24 vertices (the D4 roots), 96 edges."""
    vertices = []
    for i, j in combinations(range(4), 2):
        for si in (1.0, -1.0):
            for sj in (1.0, -1.0):
                v = [0.0, 0.0, 0.0, 0.0]
                v[i] = si
                v[j] = sj
                vertices.append(v)
    return _polytope_from_vertices(_dedupe(vertices))


def cell600() -> Polytope:
    """600-cell: 120 vertices (unit quaternions of the binary icosahedral group)."""
    vertices: list[list[float]] = []
    for i in range(4):
        for s in (1.0, -1.0):
            v = [0.0, 0.0, 0.0, 0.0]
            v[i] = s
            vertices.append(v)
    for signs in product((0.5, -0.5), repeat=4):
        vertices.append(list(signs))
    base = [0.0, 0.5, 1.0 / (2.0 * PHI), PHI / 2.0]
    seen: set[tuple[float, ...]] = set()
    for perm in _even_permutations(4):
        arranged = [base[perm[i]] for i in range(4)]
        for signs in product((1.0, -1.0), repeat=4):
            v = [arranged[i] * signs[i] for i in range(4)]
            key = tuple(np.round(v, 9))
            if key not in seen:
                seen.add(key)
                vertices.append(v)
    return _polytope_from_vertices(_dedupe(vertices))


def cell120() -> Polytope:
    """120-cell: not implemented yet."""
    raise NotImplementedError("120-cell construction not implemented yet")
