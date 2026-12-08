"""Cut-and-project quasicrystals from higher-dimensional cubic lattices.

A Penrose tiling is a 2D slice of a 5D cubic lattice. The same recipe gives
3D and 4D quasicrystals:

- 5D -> 2D : Penrose (5-fold, golden ratio)
- 6D -> 3D : icosahedral quasicrystal (icosahedral symmetry)
- 8D -> 4D : the 4D analogue, tied to the 600-cell / H4 symmetry

The construction: pick ``n`` physical vectors ``p_j`` in R^d with
``sum_j p_j p_j^T = I_d``. The orthogonal complement gives internal vectors
``q_j`` in R^(n-d). A lattice point ``k in Z^n`` is kept when its internal
projection ``sum k_j q_j`` lands inside the window (the projection of the unit
cube). Its physical position is ``sum k_j p_j``.
"""

from __future__ import annotations

import itertools

import numpy as np
from scipy.spatial import ConvexHull


def orthogonal_split(physical: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Split R^n into physical and internal parts.

    ``physical`` is (n, d) with ``sum_j p_j p_j^T = I_d``. Returns
    ``(P, Q)`` with shapes (d, n) and (n-d, n), both with orthonormal rows.
    """
    p = np.asarray(physical, dtype=float)
    n, d = p.shape
    P = p.T
    if not np.allclose(P @ P.T, np.eye(d), atol=1e-8):
        raise ValueError("physical vectors must satisfy sum_j p_j p_j^T = I_d")
    Gq = np.eye(n) - P.T @ P
    values, vectors = np.linalg.eigh(Gq)
    order = np.argsort(values)[::-1]
    internal = vectors[:, order[: n - d]]
    Q = internal.T
    Q, _ = np.linalg.qr(Q.T)  # re-orthonormalise against round-off
    return P, Q.T


def _window_hull(internal: np.ndarray) -> ConvexHull:
    """Convex hull of the internal projection of the unit cube.

    ``internal`` is (n-d, n); its columns are the internal vectors q_j.
    """
    n = internal.shape[1]
    q = internal.T  # (n, n-d): one internal vector per lattice axis
    sums = [
        np.asarray(mask, dtype=float) @ q
        for mask in itertools.product((0, 1), repeat=n)
    ]
    return ConvexHull(np.asarray(sums))


def cut_and_project(
    physical: np.ndarray,
    k_range: int = 4,
    radius: float | None = None,
) -> np.ndarray:
    """Generate quasicrystal points in R^d from an n-D cubic lattice."""
    p = np.asarray(physical, dtype=float)
    n, d = p.shape
    P, Q = orthogonal_split(p)
    window = _window_hull(Q)  # internal vectors are the columns of Q
    eq = window.equations

    axes = [np.arange(-k_range, k_range + 1)] * n
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, n)
    internal = grid @ Q.T
    inside = np.all(internal @ eq[:, :-1].T + eq[:, -1] <= 1e-9, axis=1)
    points = grid[inside] @ p
    points = unique_rows(points)
    if radius is not None:
        points = points[np.linalg.norm(points, axis=1) <= radius]
    return points


def unique_rows(points: np.ndarray, decimals: int = 9) -> np.ndarray:
    """Drop duplicate points (the physical projection has a kernel)."""
    points = np.asarray(points, dtype=float)
    if len(points) == 0:
        return points
    _, idx = np.unique(np.round(points, decimals), axis=0, return_index=True)
    return points[np.sort(idx)]


def penrose_physical() -> np.ndarray:
    """5D -> 2D physical vectors: scaled 5th roots of unity."""
    j = np.arange(5)
    u = np.stack([np.cos(2 * np.pi * j / 5), np.sin(2 * np.pi * j / 5)], axis=1)
    return np.sqrt(2.0 / 5.0) * u


def penrose_points(k_range: int = 6, radius: float | None = None) -> np.ndarray:
    """Penrose vertex set as a 2D cut-and-project of Z^5."""
    return cut_and_project(penrose_physical(), k_range=k_range, radius=radius)


def icosahedron_axes() -> np.ndarray:
    """The six 5-fold axes of an icosahedron (unit vectors), shape (6, 3)."""
    phi = (1.0 + 5.0**0.5) / 2.0
    axes = np.array(
        [
            [0.0, 1.0, phi],
            [0.0, 1.0, -phi],
            [1.0, phi, 0.0],
            [-1.0, phi, 0.0],
            [phi, 0.0, 1.0],
            [phi, 0.0, -1.0],
        ]
    )
    return axes / np.linalg.norm(axes, axis=1)[:, None]


def icosahedral_physical() -> np.ndarray:
    """6D -> 3D physical vectors for the icosahedral quasicrystal."""
    return icosahedron_axes() / np.sqrt(2.0)


def icosahedral_points(k_range: int = 4, radius: float | None = None) -> np.ndarray:
    """3D icosahedral quasicrystal points from a 6D cubic lattice."""
    return cut_and_project(icosahedral_physical(), k_range=k_range, radius=radius)


def hypercubic_4d_physical() -> np.ndarray:
    """8D -> 4D physical vectors: the 4D cross-polytope scaled to orthonormal.

    This demonstrates the 4D machinery; it has hyperoctahedral symmetry rather
    than the 5-fold H4 symmetry of the 600-cell (that projection is an open
    next step).
    """
    p = np.zeros((8, 4))
    for i in range(4):
        p[2 * i, i] = 1.0 / np.sqrt(2.0)
        p[2 * i + 1, i] = -1.0 / np.sqrt(2.0)
    return p


def quasicrystal_4d_points(k_range: int = 3, radius: float | None = None) -> np.ndarray:
    """4D cut-and-project of an 8D cubic lattice (demonstration)."""
    return cut_and_project(hypercubic_4d_physical(), k_range=k_range, radius=radius)


def nearest_neighbour_directions(points: np.ndarray, cutoff_scale: float = 1.3) -> np.ndarray:
    """Distinct unit directions of the shortest inter-point vectors."""
    pts = np.asarray(points, dtype=float)
    if len(pts) < 2:
        return np.empty((0, pts.shape[1]))
    d2 = ((pts[:, None, :] - pts[None, :, :]) ** 2).sum(axis=2)
    np.fill_diagonal(d2, np.inf)
    dmin = np.sqrt(d2.min())
    mask = (d2 > 0) & (d2 <= (cutoff_scale * dmin) ** 2)
    i, j = np.where(mask)
    vectors = pts[j] - pts[i]
    unit = vectors / np.linalg.norm(vectors, axis=1)[:, None]
    dirs: list[np.ndarray] = []
    for u in unit:
        if not any(min(np.linalg.norm(u - d), np.linalg.norm(u + d)) < 1e-6 for d in dirs):
            dirs.append(u)
    return np.asarray(dirs)
