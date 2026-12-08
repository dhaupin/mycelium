"""Tests for the cut-and-project machinery."""

import numpy as np

from mycelium.geometry.quasicrystal import (
    icosahedral_physical,
    orthogonal_split,
    penrose_physical,
    penrose_points,
    quasicrystal_4d_points,
    unique_rows,
)


def test_orthogonal_split_5d_to_2d():
    P, Q = orthogonal_split(penrose_physical())
    assert P.shape == (2, 5)
    assert Q.shape == (3, 5)
    assert np.allclose(P @ P.T, np.eye(2))
    assert np.allclose(Q @ Q.T, np.eye(3))
    assert np.allclose(P.T @ P + Q.T @ Q, np.eye(5))


def test_orthogonal_split_6d_to_3d():
    P, Q = orthogonal_split(icosahedral_physical())
    assert P.shape == (3, 6)
    assert Q.shape == (3, 6)
    assert np.allclose(P @ P.T, np.eye(3))
    assert np.allclose(Q @ Q.T, np.eye(3))
    assert np.allclose(P.T @ P + Q.T @ Q, np.eye(6))


def test_unique_rows_removes_duplicates():
    pts = np.array([[0.0, 0.0], [1.0, 2.0], [0.0, 0.0], [1.0, 2.0]])
    assert len(unique_rows(pts)) == 2


def test_penrose_points_are_unique_and_bounded():
    pts = penrose_points(k_range=4)
    assert len(pts) > 100
    assert len(np.unique(np.round(pts, 9), axis=0)) == len(pts)
    assert np.isfinite(pts).all()


def test_4d_projection_produces_points():
    pts = quasicrystal_4d_points(k_range=2)
    assert pts.shape[1] == 4
    assert len(pts) > 0
