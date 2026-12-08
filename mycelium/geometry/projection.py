"""Projections from R^4 to R^3 for visualization."""

from __future__ import annotations

import numpy as np


def project_perspective(vertices: np.ndarray, distance: float = 3.0) -> np.ndarray:
    """Perspective projection from a camera at w = distance looking at origin.

    Vertices with ``w >= distance`` are clamped just in front of the camera to
    avoid division by zero.
    """
    if distance <= 0:
        raise ValueError("distance must be positive")
    w = vertices[:, 3]
    denom = np.maximum(distance - w, 1e-6)
    factor = distance / denom
    return vertices[:, :3] * factor[:, None]


def project_stereographic(vertices: np.ndarray, pole: float = 1.0) -> np.ndarray:
    """Stereographic projection from the pole ``w = pole`` onto R^3."""
    w = vertices[:, 3]
    denom = pole - w
    denom = np.where(np.abs(denom) < 1e-9, 1e-9, denom)
    return vertices[:, :3] / denom[:, None]


def project_orthographic(vertices: np.ndarray) -> np.ndarray:
    """Drop the fourth coordinate."""
    return vertices[:, :3]
