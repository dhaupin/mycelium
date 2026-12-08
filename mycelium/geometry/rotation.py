"""Rotations in R^4.

4D is special: a rotation can act in *two independent planes at once*. When
both planes turn by the same angle it is called an **isoclinic** (or Clifford)
rotation. The isoclinic rotations form two 3-spheres and are exactly the left
and right multiplication maps of unit quaternions, which is the mathematical
thread connecting duoprisms to the 600-cell and the icosian ring.
"""

from __future__ import annotations

import numpy as np

# The six coordinate planes of R^4.
PLANES: dict[str, tuple[int, int]] = {
    "xy": (0, 1),
    "xz": (0, 2),
    "xw": (0, 3),
    "yz": (1, 2),
    "yw": (1, 3),
    "zw": (2, 3),
}


def plane_rotation(i: int, j: int, angle: float, dim: int = 4) -> np.ndarray:
    """Rotation by ``angle`` in the (i, j) coordinate plane."""
    R = np.eye(dim)
    c, s = np.cos(angle), np.sin(angle)
    R[i, i] = c
    R[i, j] = -s
    R[j, i] = s
    R[j, j] = c
    return R


def general_rotation(angles: dict[str, float] | None = None) -> np.ndarray:
    """Compose plane rotations given as ``{"xy": a, "zw": b, ...}``."""
    R = np.eye(4)
    for name, angle in (angles or {}).items():
        if name not in PLANES:
            raise KeyError(f"unknown plane {name!r}; choose from {sorted(PLANES)}")
        i, j = PLANES[name]
        R = plane_rotation(i, j, angle) @ R
    return R


def isoclinic(theta: float, chirality: str = "right") -> np.ndarray:
    """Isoclinic rotation: xy and zw turn by ``theta`` simultaneously.

    ``chirality="right"`` turns both planes the same way; ``"left"`` turns the
    zw-plane the opposite way. Together these are the two families of Clifford
    rotations.
    """
    if chirality not in {"right", "left"}:
        raise ValueError("chirality must be 'right' or 'left'")
    sign = 1.0 if chirality == "right" else -1.0
    return plane_rotation(2, 3, sign * theta) @ plane_rotation(0, 1, theta)


# --- Quaternions -----------------------------------------------------------
# A unit quaternion is a point on S^3; left/right multiplication are the two
# isoclinic families of SO(4). This is the "successor to vectors" bridge.

def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a0, a1, a2, a3 = a
    b0, b1, b2, b3 = b
    return np.array(
        [
            a0 * b0 - a1 * b1 - a2 * b2 - a3 * b3,
            a0 * b1 + a1 * b0 + a2 * b3 - a3 * b2,
            a0 * b2 - a1 * b3 + a2 * b0 + a3 * b1,
            a0 * b3 + a1 * b2 - a2 * b1 + a3 * b0,
        ]
    )


def quat_conj(q: np.ndarray) -> np.ndarray:
    return np.array([q[0], -q[1], -q[2], -q[3]])


def quat_normalize(q: np.ndarray) -> np.ndarray:
    return q / np.linalg.norm(q)


def quat_from_axis_angle(axis: np.ndarray, angle: float) -> np.ndarray:
    axis = np.asarray(axis, dtype=float)
    axis = axis / np.linalg.norm(axis)
    return np.concatenate([[np.cos(angle / 2.0)], np.sin(angle / 2.0) * axis])


def quat_left_matrix(q: np.ndarray) -> np.ndarray:
    """4x4 matrix of the map ``x -> q * x`` (a right isoclinic rotation)."""
    q0, q1, q2, q3 = q
    return np.array(
        [
            [q0, -q1, -q2, -q3],
            [q1, q0, -q3, q2],
            [q2, q3, q0, -q1],
            [q3, -q2, q1, q0],
        ]
    )


def quat_right_matrix(q: np.ndarray) -> np.ndarray:
    """4x4 matrix of the map ``x -> x * q`` (a left isoclinic rotation)."""
    q0, q1, q2, q3 = q
    return np.array(
        [
            [q0, -q1, -q2, -q3],
            [q1, q0, q3, -q2],
            [q2, -q3, q0, q1],
            [q3, q2, -q1, q0],
        ]
    )


def quat_rotation(q: np.ndarray) -> np.ndarray:
    """The 4x4 map ``x -> q * x * conj(q)``.

    Fixes the real axis and rotates the imaginary 3-space; this is the usual
    unit-quaternion representation of a 3D rotation, embedded in SO(4).
    """
    return quat_left_matrix(q) @ quat_right_matrix(quat_conj(q))


def random_so4(seed: int | None = None) -> np.ndarray:
    """A Haar-ish random rotation via a random unit quaternion pair."""
    rng = np.random.default_rng(seed)
    ql = quat_normalize(rng.normal(size=4))
    qr = quat_normalize(rng.normal(size=4))
    return quat_left_matrix(ql) @ quat_right_matrix(qr)


def is_rotation(R: np.ndarray, tol: float = 1e-9) -> bool:
    R = np.asarray(R, dtype=float)
    return (
        R.shape[0] == R.shape[1]
        and np.allclose(R @ R.T, np.eye(R.shape[0]), atol=tol)
        and np.linalg.det(R) > 0
    )
