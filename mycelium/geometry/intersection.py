"""Convex-geometry analysis of intersecting 4D polytopes.

Both duoprisms are convex, so their intersection is the convex polytope defined
by the union of their facet half-spaces. SciPy's Qhull bindings do the heavy
lifting (convex hulls and half-space intersection both work in R^4).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.spatial import ConvexHull, HalfspaceIntersection


@dataclass
class IntersectionReport:
    n_vertices_a: int
    n_vertices_b: int
    n_shared_vertices: int
    n_a_inside_b: int
    n_b_inside_a: int
    n_intersection_vertices: int
    intersection_volume: float
    volume_a: float
    volume_b: float
    n_facets_a: int
    n_facets_b: int
    n_intersection_facets: int
    intersection_vertices: np.ndarray = field(repr=False)
    shared_pairs: list[tuple[int, int]] = field(default_factory=list, repr=False)

    @property
    def volume_ratio(self) -> float:
        """Intersection volume as a fraction of the smaller input volume."""
        denom = min(self.volume_a, self.volume_b)
        return self.intersection_volume / denom if denom > 0 else 0.0


def convex_hull(vertices: np.ndarray) -> ConvexHull:
    return ConvexHull(np.asarray(vertices, dtype=float))


def unique_hyperplanes(equations: np.ndarray, decimals: int = 6) -> np.ndarray:
    """Collapse coplanar Qhull simplices into one hyperplane each.

    Qhull triangulates non-simplicial facets; their simplices share a hyperplane
    equation. Deduplicating recovers the true facet count.
    """
    if equations.size == 0:
        return equations
    key = np.round(equations, decimals)
    _, idx = np.unique(key, axis=0, return_index=True)
    return equations[np.sort(idx)]


def points_inside(points: np.ndarray, hull: ConvexHull, tol: float = 1e-8) -> np.ndarray:
    """Boolean mask: which points satisfy every half-space of ``hull``."""
    eq = unique_hyperplanes(hull.equations)
    values = points @ eq[:, :-1].T + eq[:, -1]
    return np.all(values <= tol, axis=1)


def find_coincidences(
    a: np.ndarray, b: np.ndarray, tol: float = 1e-7
) -> list[tuple[int, int]]:
    """Pairs (i, j) with ``|a_i - b_j| <= tol``."""
    pairs: list[tuple[int, int]] = []
    for i, va in enumerate(a):
        d = np.linalg.norm(b - va, axis=1)
        j = int(np.argmin(d))
        if d[j] <= tol:
            pairs.append((i, j))
    return pairs


def hull_edges(vertices: np.ndarray, tol: float = 1e-7) -> list[tuple[int, int]]:
    """True 1-skeleton of a 4D convex hull.

    In d dimensions a generic edge lies on exactly d-1 facets, whereas a vertex
    lies on d. Two vertices sharing at least ``d-1`` facet hyperplanes are
    therefore adjacent.
    """
    vertices = np.asarray(vertices, dtype=float)
    hull = convex_hull(vertices)
    planes = unique_hyperplanes(hull.equations)
    values = vertices @ planes[:, :-1].T + planes[:, -1]
    member = (values > -tol).astype(np.int32)
    shared = member @ member.T
    need = vertices.shape[1] - 1
    edges: list[tuple[int, int]] = []
    n = vertices.shape[0]
    for i in range(n):
        for j in range(i + 1, n):
            if shared[i, j] >= need:
                edges.append((i, j))
    return edges


def intersect_polytopes(
    vertices_a: np.ndarray,
    vertices_b: np.ndarray,
    interior_point: np.ndarray | None = None,
    tol: float = 1e-7,
) -> IntersectionReport:
    """Full intersection report for two convex vertex sets in R^4."""
    va = np.asarray(vertices_a, dtype=float)
    vb = np.asarray(vertices_b, dtype=float)
    ha = convex_hull(va)
    hb = convex_hull(vb)
    eq_a = unique_hyperplanes(ha.equations)
    eq_b = unique_hyperplanes(hb.equations)

    shared = find_coincidences(va, vb, tol=tol)
    inside_b = points_inside(va, hb, tol=tol)
    inside_a = points_inside(vb, ha, tol=tol)

    # Deduplicate across the two hulls: when the rotated copy coincides with
    # the original (e.g. a pi rotation maps the polytope onto itself) the same
    # facet plane would otherwise be fed to Qhull twice and corrupt the result.
    halfspaces = unique_hyperplanes(np.vstack([eq_a, eq_b]))
    if interior_point is None:
        interior_point = np.zeros(va.shape[1])
    interior_point = np.asarray(interior_point, dtype=float)

    if np.any(eq_a[:, :-1] @ interior_point + eq_a[:, -1] >= 0) or np.any(
        eq_b[:, :-1] @ interior_point + eq_b[:, -1] >= 0
    ):
        raise ValueError("interior_point is not strictly inside both polytopes")

    try:
        hi = HalfspaceIntersection(halfspaces, interior_point)
        inter_vertices = np.asarray(hi.intersections, dtype=float)
        if inter_vertices.shape[0] >= va.shape[1] + 1:
            hull_i = convex_hull(inter_vertices)
            inter_volume = float(hull_i.volume)
            n_inter_facets = int(unique_hyperplanes(hull_i.equations).shape[0])
        else:
            inter_volume = 0.0
            n_inter_facets = 0
    except Exception:
        inter_vertices = np.empty((0, va.shape[1]))
        inter_volume = 0.0
        n_inter_facets = 0

    return IntersectionReport(
        n_vertices_a=va.shape[0],
        n_vertices_b=vb.shape[0],
        n_shared_vertices=len(shared),
        n_a_inside_b=int(inside_b.sum()),
        n_b_inside_a=int(inside_a.sum()),
        n_intersection_vertices=inter_vertices.shape[0],
        intersection_volume=inter_volume,
        volume_a=float(ha.volume),
        volume_b=float(hb.volume),
        n_facets_a=int(eq_a.shape[0]),
        n_facets_b=int(eq_b.shape[0]),
        n_intersection_facets=n_inter_facets,
        intersection_vertices=inter_vertices,
        shared_pairs=shared,
    )
