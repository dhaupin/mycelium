"""Guards for the T11 duoprism / exceptional-polytope sweep."""

import numpy as np

from experiments.duoprism_exceptional import (
    KNOWN_SIGNATURES,
    f_vector,
    measure,
    polygon_intersection_size,
)
from mycelium.geometry.duoprism import duoprism
from mycelium.geometry.regular_polytopes import cell24, cell600
from mycelium.geometry.rotation import general_rotation


def test_f_vector_reproduces_known_polytopes():
    assert f_vector(cell24().vertices) == (24, 96, 96, 24)
    assert f_vector(cell600().vertices) == (120, 720, 1200, 600)


def test_half_step_intersection_is_doubled_duoprism():
    V = duoprism(4, 4).vertices
    R = general_rotation({"xy": np.pi / 4, "zw": np.pi / 4})
    record = measure(V, V @ R.T, 4, 4, product=(8, 8))
    assert record["signature"] == [64, 128, 80, 16]  # {8}x{8}
    assert record["product_match"] is True
    assert record["match"] is None

    V = duoprism(3, 3).vertices
    R = general_rotation({"xy": np.pi / 3})
    assert measure(V, V @ R.T, 3, 3)["V"] == 18  # {6}x{3}


def test_plane_preserving_intersection_is_a_product():
    angles = (0.0, np.pi / 3, np.pi / 4, 0.37)
    for p, q in ((3, 3), (4, 4), (3, 5)):
        V = duoprism(p, q).vertices
        for a in angles:
            for b in angles:
                n_p = polygon_intersection_size(p, a)
                n_q = polygon_intersection_size(q, b)
                R = general_rotation({"xy": a, "zw": b})
                record = measure(V, V @ R.T, p, q, product=(n_p, n_q))
                assert record["product_match"] is True
                cells = n_p + n_q
                assert record["signature"] == [n_p * n_q, 2 * n_p * n_q, n_p * n_q + cells, cells]


def test_bounded_slice_has_no_exceptional_signature():
    angles = (np.pi / 4, np.pi / 3, 1.0)
    seen = []
    for p, q in ((3, 3), (4, 4)):
        V = duoprism(p, q).vertices
        for a in angles:
            for b in angles:
                for planes in (("xz", "yw"), ("xw", "yz")):
                    R = general_rotation({planes[0]: a, planes[1]: b})
                    record = measure(V, V @ R.T, p, q)
                    seen.append(record)
                    assert record["match"] is None
                    assert record["V"] < KNOWN_SIGNATURES["600-cell"][0]

    assert seen
    assert all(record["signature"] for record in seen)
