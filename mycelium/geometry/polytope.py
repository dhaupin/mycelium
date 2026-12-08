"""A minimal vertex/edge polytope in arbitrary dimension."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Polytope:
    """A set of vertices in R^d plus the edges connecting them.

    Only the combinatorics needed for experimentation are stored: vertices and
    edges. Higher-dimensional faces are recovered on demand from the convex
    hull (see :mod:`mycelium.geometry.intersection`).
    """

    vertices: np.ndarray
    edges: list[tuple[int, int]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.vertices = np.asarray(self.vertices, dtype=float)
        if self.vertices.ndim != 2:
            raise ValueError("vertices must be a 2D array of shape (n, d)")
        self.edges = list(self.edges)

    @property
    def dim(self) -> int:
        return self.vertices.shape[1]

    @property
    def n_vertices(self) -> int:
        return self.vertices.shape[0]

    @property
    def n_edges(self) -> int:
        return len(self.edges)

    @property
    def centroid(self) -> np.ndarray:
        return self.vertices.mean(axis=0)

    def rotated(self, matrix: np.ndarray) -> "Polytope":
        """Return a copy rotated by ``matrix`` (acting on the left)."""
        matrix = np.asarray(matrix, dtype=float)
        if matrix.shape != (self.dim, self.dim):
            raise ValueError(f"expected a {self.dim}x{self.dim} matrix")
        return Polytope(self.vertices @ matrix.T, list(self.edges))

    def edge_lengths(self) -> np.ndarray:
        if not self.edges:
            return np.empty(0)
        idx = np.asarray(self.edges)
        return np.linalg.norm(
            self.vertices[idx[:, 0]] - self.vertices[idx[:, 1]], axis=1
        )

    def unique_vertices(self, tol: float = 1e-9) -> np.ndarray:
        """Collapse vertices that coincide within ``tol`` (order-preserving)."""
        kept: list[np.ndarray] = []
        for v in self.vertices:
            if not any(np.linalg.norm(v - k) <= tol for k in kept):
                kept.append(v)
        return np.asarray(kept, dtype=float)
