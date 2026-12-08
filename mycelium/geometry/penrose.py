"""Exact Penrose rhombus tiling via de Bruijn's pentagrid.

A Penrose tiling is the dual of a "pentagrid": five families of equally spaced
parallel lines. Each pentagonal cell of the grid, described by one line index
per family ``k = (k_0..k_4)``, becomes a vertex of the tiling at

    P(k) = sum_j k_j * xi_j,    xi_j = (cos 2*pi*j/5, sin 2*pi*j/5).

Two cells that differ by one in a single index share an edge, so every tiling
edge has unit length along one of the ten directions ``+/- xi_j``. Four cells
``k, k+e_i, k+e_j, k+e_i+e_j`` bound a rhombus (thick for |i-j|=1, thin for
|i-j|=2).

This is the same object as a 2D cut-and-project of the 5D cubic lattice; see
:mod:`mycelium.geometry.quasicrystal`.
"""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass, field

import numpy as np

PHI = (1.0 + 5.0**0.5) / 2.0


def pentagrid_vectors() -> np.ndarray:
    """The five unit normals xi_j, shape (5, 2)."""
    j = np.arange(5)
    return np.stack([np.cos(2.0 * np.pi * j / 5.0), np.sin(2.0 * np.pi * j / 5.0)], axis=1)


def default_gamma() -> np.ndarray:
    """Line offsets. Generic values avoid three lines meeting at a point."""
    return np.array([j / 5.0 for j in range(5)]) + 1e-3 * np.array([0.1, 0.3, 0.7, 0.2, 0.5])


@dataclass
class PenroseTiling:
    vertices: np.ndarray  # (n, 2)
    edges: list[tuple[int, int]] = field(default_factory=list)
    rhombi: list[tuple[int, int, int, int]] = field(default_factory=list)
    cells: list[tuple[int, ...]] = field(default_factory=list, repr=False)

    @property
    def n_vertices(self) -> int:
        return self.vertices.shape[0]

    def thick_thin_ratio(self) -> float:
        """Ratio of thick (72 deg) to thin (144 deg) rhombi; tends to phi."""
        if not self.rhombi:
            return float("nan")
        angles = []
        for a, b, c, d in self.rhombi:
            u = self.vertices[b] - self.vertices[a]
            v = self.vertices[d] - self.vertices[a]
            cosang = u @ v / (np.linalg.norm(u) * np.linalg.norm(v))
            ang = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
            angles.append(min(ang, 180.0 - ang))  # acute angle: 72 thick, 36 thin
        thick = sum(1 for a in angles if a > 54.0)
        thin = len(angles) - thick
        return thick / thin if thin else float("inf")


def _clip(poly: list[np.ndarray], normal: np.ndarray, offset: float, keep_ge: bool) -> list[np.ndarray]:
    if not poly:
        return []
    out: list[np.ndarray] = []
    m = len(poly)
    for i in range(m):
        a = poly[i]
        b = poly[(i + 1) % m]
        sa = float(normal @ a) - offset
        sb = float(normal @ b) - offset
        if not keep_ge:
            sa, sb = -sa, -sb
        ina = sa >= -1e-12
        inb = sb >= -1e-12
        if ina:
            out.append(a)
        if ina != inb:
            denom = sa - sb
            if abs(denom) > 1e-15:
                t = sa / denom
                out.append(a + t * (b - a))
    return out


def _area(poly: np.ndarray) -> float:
    if len(poly) < 3:
        return 0.0
    x = poly[:, 0]
    y = poly[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def cell_polygon(k: np.ndarray, gamma: np.ndarray, box: float = 20.0) -> np.ndarray | None:
    """The pentagonal cell with line indices ``k``, or ``None`` if empty."""
    xi = pentagrid_vectors()
    poly = [np.array([-box, -box]), np.array([box, -box]),
            np.array([box, box]), np.array([-box, box])]
    for j in range(5):
        a = float(k[j]) + float(gamma[j])
        poly = _clip(poly, xi[j], a, keep_ge=True)   # xi_j . x >= a
        if not poly:
            return None
        poly = _clip(poly, xi[j], a + 1.0, keep_ge=False)  # xi_j . x <= a+1
        if not poly:
            return None
    if len(poly) < 3:
        return None
    arr = np.asarray(poly)
    if _area(arr) < 1e-12:
        return None
    return arr


def penrose_tiling(
    radius: float = 12.0,
    gamma: np.ndarray | None = None,
    max_cells: int = 200_000,
) -> PenroseTiling:
    """Build the Penrose tiling by BFS over pentagrid cells within ``radius``."""
    xi = pentagrid_vectors()
    gamma = default_gamma() if gamma is None else np.asarray(gamma, dtype=float)

    def valid(k: np.ndarray) -> bool:
        return cell_polygon(k, gamma) is not None

    def pos(k: tuple[int, ...]) -> np.ndarray:
        return xi.T @ np.asarray(k, dtype=float)

    start = None
    for k in itertools.product(range(-3, 4), repeat=5):
        if valid(np.array(k)) and np.linalg.norm(pos(k)) <= radius:
            start = k
            break
    if start is None:
        raise RuntimeError("no valid pentagrid cell found near the origin")

    cells: set[tuple[int, ...]] = set()
    queue: deque[tuple[int, ...]] = deque([start])
    while queue and len(cells) < max_cells:
        kt = queue.popleft()
        if kt in cells:
            continue
        k = np.asarray(kt)
        if not valid(k) or np.linalg.norm(pos(kt)) > radius:
            continue
        cells.add(kt)
        for j in range(5):
            for s in (1, -1):
                kn = list(kt)
                kn[j] += s
                knt = tuple(kn)
                if knt not in cells:
                    queue.append(knt)

    ordered = sorted(cells)
    index = {c: i for i, c in enumerate(ordered)}
    vertices = np.asarray([pos(c) for c in ordered], dtype=float)

    edges: list[tuple[int, int]] = []
    for c in ordered:
        for j in range(5):
            cn = list(c)
            cn[j] += 1
            cnt = tuple(cn)
            if cnt in index:
                edges.append((index[c], index[cnt]))

    rhombi: list[tuple[int, int, int, int]] = []
    seen: set[frozenset[int]] = set()
    for c in ordered:
        for i in range(5):
            for j in range(i + 1, 5):
                ci = list(c); ci[i] += 1; ci_t = tuple(ci)
                cj = list(c); cj[j] += 1; cj_t = tuple(cj)
                cij = list(c); cij[i] += 1; cij[j] += 1; cij_t = tuple(cij)
                if ci_t in index and cj_t in index and cij_t in index:
                    quad = (index[c], index[ci_t], index[cij_t], index[cj_t])
                    key = frozenset(quad)
                    if key not in seen:
                        seen.add(key)
                        rhombi.append(quad)

    return PenroseTiling(vertices=vertices, edges=edges, rhombi=rhombi, cells=ordered)
