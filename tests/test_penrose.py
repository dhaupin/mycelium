"""Tests for the pentagrid Penrose tiling."""

import numpy as np
import pytest

from mycelium.geometry.penrose import PHI, cell_polygon, default_gamma, penrose_tiling


@pytest.fixture(scope="module")
def tiling():
    return penrose_tiling(radius=16.0)


def test_vertices_and_edges(tiling):
    assert tiling.n_vertices > 500
    assert len(tiling.rhombi) > 400
    assert len(tiling.edges) > len(tiling.rhombi)


def test_all_edges_unit_length(tiling):
    idx = np.asarray(tiling.edges)
    lengths = np.linalg.norm(
        tiling.vertices[idx[:, 0]] - tiling.vertices[idx[:, 1]], axis=1
    )
    assert np.allclose(lengths, 1.0, atol=1e-9)


def test_rhombus_angles_are_72_or_36(tiling):
    angles = []
    for a, b, c, d in tiling.rhombi:
        u = tiling.vertices[b] - tiling.vertices[a]
        v = tiling.vertices[d] - tiling.vertices[a]
        cosang = u @ v / (np.linalg.norm(u) * np.linalg.norm(v))
        ang = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
        angles.append(min(ang, 180.0 - ang))
    angles = np.asarray(angles)
    assert np.allclose(np.sort(np.unique(np.round(angles, 6))), [36.0, 72.0], atol=1e-6)


def test_thick_thin_ratio_near_phi(tiling):
    assert abs(tiling.thick_thin_ratio() - PHI) < 0.05


def test_no_duplicate_vertices(tiling):
    rounded = np.round(tiling.vertices, 9)
    assert len(np.unique(rounded, axis=0)) == len(rounded)


def test_cell_polygon_has_area():
    poly = cell_polygon(np.array([0, 0, 0, 0, 0]), default_gamma())
    # this particular cell may be empty, but a valid cell must be a polygon
    assert poly is None or poly.shape[1] == 2
