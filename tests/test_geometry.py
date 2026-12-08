"""Correctness tests for the 4D geometry core."""

import numpy as np
import pytest
from scipy.spatial import ConvexHull

from mycelium.geometry.duoprism import duoprism, duoprism_cells, polygon_vertices
from mycelium.geometry.intersection import (
    hull_edges,
    intersect_polytopes,
    unique_hyperplanes,
)
from mycelium.geometry.projection import project_perspective, project_orthographic
from mycelium.geometry.rotation import (
    PLANES,
    general_rotation,
    is_rotation,
    isoclinic,
    plane_rotation,
    quat_left_matrix,
    quat_normalize,
    quat_right_matrix,
    quat_rotation,
    random_so4,
)


def _regular_polygon_area(n, r=1.0):
    return 0.5 * n * r * r * np.sin(2 * np.pi / n)


def test_polygon_vertices():
    v = polygon_vertices(5)
    assert v.shape == (5, 2)
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0)
    assert np.allclose(v.mean(axis=0), 0.0, atol=1e-12)


def test_duoprism_combinatorics():
    poly = duoprism(5, 12)
    assert poly.dim == 4
    assert poly.n_vertices == 60
    assert poly.n_edges == 2 * 5 * 12
    # every edge has the same length: unit chords of a 5-gon or 12-gon
    lens = poly.edge_lengths()
    expected = {
        np.linalg.norm(polygon_vertices(5)[0] - polygon_vertices(5)[1]),
        np.linalg.norm(polygon_vertices(12)[0] - polygon_vertices(12)[1]),
    }
    for val in lens:
        assert min(abs(val - e) for e in expected) < 1e-9


def test_duoprism_cells_and_volume():
    poly = duoprism(5, 12)
    cells = duoprism_cells(5, 12)
    assert len(cells) == 5 + 12
    hull = ConvexHull(poly.vertices)
    planes = unique_hyperplanes(hull.equations)
    assert planes.shape[0] == 17
    expected_volume = _regular_polygon_area(5) * _regular_polygon_area(12)
    assert hull.volume == pytest.approx(expected_volume, rel=1e-9)


def test_rotations_are_valid():
    for name, (i, j) in PLANES.items():
        R = plane_rotation(i, j, 0.7)
        assert is_rotation(R)
    R = general_rotation({"xy": 0.3, "zw": -0.8, "xz": 1.1})
    assert is_rotation(R)
    assert is_rotation(random_so4(seed=1))


def test_isoclinic_planes():
    theta = 0.9
    R = isoclinic(theta, "right")
    # both coordinate planes turn by the same angle
    assert np.allclose(R[:2, :2], plane_rotation(0, 1, theta)[:2, :2])
    assert np.allclose(R[2:, 2:], plane_rotation(2, 3, theta)[2:, 2:])
    L = isoclinic(theta, "left")
    assert np.allclose(L[2:, 2:], plane_rotation(2, 3, -theta)[2:, 2:])


def test_quaternion_matrices_are_isoclinic_rotations():
    q = quat_normalize(np.array([0.3, -0.5, 0.7, 0.2]))
    L = quat_left_matrix(q)
    R = quat_right_matrix(q)
    assert is_rotation(L)
    assert is_rotation(R)
    # left/right multiplication commute (they act on different factors)
    assert np.allclose(L @ R, R @ L)
    # x -> q x q* fixes the real axis
    M = quat_rotation(q)
    assert np.allclose(M @ np.array([1.0, 0, 0, 0]), [1, 0, 0, 0])
    assert is_rotation(M)


def test_projections_shapes():
    poly = duoprism(5, 12)
    for fn in (project_perspective, project_orthographic):
        out = fn(poly.vertices)
        assert out.shape == (60, 3)
        assert np.all(np.isfinite(out))


def test_identity_intersection_is_self():
    poly = duoprism(5, 12)
    rep = intersect_polytopes(poly.vertices, poly.vertices.copy())
    assert rep.n_shared_vertices == 60
    assert rep.n_a_inside_b == 60
    assert rep.n_b_inside_a == 60
    assert rep.n_intersection_vertices == 60
    assert rep.intersection_volume == pytest.approx(rep.volume_a, rel=1e-6)
    assert rep.n_intersection_facets == 17


def test_rotated_intersection_is_smaller():
    poly = duoprism(5, 12)
    R = isoclinic(0.4, "right")
    rep = intersect_polytopes(poly.vertices, poly.vertices @ R.T)
    assert 0.0 < rep.intersection_volume < rep.volume_a
    assert rep.n_shared_vertices == 0


def test_hull_edges_of_duoprism():
    poly = duoprism(5, 12)
    edges = hull_edges(poly.vertices)
    assert len(edges) == poly.n_edges
    assert len(set(edges)) == len(edges)
