"""Tests for the regular 4-polytopes and the quaternion structure."""

import numpy as np
import pytest

from mycelium.geometry.regular_polytopes import cell8, cell16, cell24, cell600
from mycelium.geometry.rotation import quat_mul, quat_normalize


@pytest.mark.parametrize(
    "build, n_vertices, n_edges",
    [(cell8, 16, 32), (cell16, 8, 24), (cell24, 24, 96), (cell600, 120, 720)],
)
def test_vertex_and_edge_counts(build, n_vertices, n_edges):
    poly = build()
    assert poly.n_vertices == n_vertices
    assert poly.n_edges == n_edges


def test_600_cell_is_closed_under_quaternion_multiplication():
    vertices = cell600().vertices
    unit = vertices / np.linalg.norm(vertices, axis=1)[:, None]
    keys = {tuple(np.round(v, 6)) for v in unit}
    for a in unit:
        for b in unit:
            product = quat_normalize(quat_mul(a, b))
            assert tuple(np.round(product, 6)) in keys


def test_600_cell_edge_length_is_inverse_phi():
    poly = cell600()
    idx = np.asarray(poly.edges)
    lengths = np.linalg.norm(
        poly.vertices[idx[:, 0]] - poly.vertices[idx[:, 1]], axis=1
    )
    phi = (1.0 + 5.0**0.5) / 2.0
    assert np.allclose(lengths, 1.0 / phi, atol=1e-9)


def test_24_cell_vertices_are_d4_roots():
    vertices = cell24().vertices
    assert len(vertices) == 24
    for v in vertices:
        nonzero = np.abs(v[np.abs(v) > 1e-9])
        assert len(nonzero) == 2
        assert np.allclose(nonzero, 1.0)
