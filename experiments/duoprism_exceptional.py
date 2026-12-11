"""T11: bounded duoprism / exceptional-polytope sweep.

Hypothesis (stated before the run): a non-generic rotation of a {3}x{3},
{4}x{4}, or {3}x{5} duoprism, or the duoprism intersection itself, yields a
known exceptional 4-polytope (24-cell, 120-cell, or 600-cell), or else a
reproducible candidate with a distinct vertex/edge/f-vector signature.

The sweep is a fixed rational angle grid, so it is deterministic and needs no
seed. ``random_so4(seed=0)`` is included only as a seeded generic control.

Run:  python -m experiments.duoprism_exceptional
      python -m experiments.duoprism_exceptional --full --json /tmp/t11.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull, HalfspaceIntersection, QhullError

from mycelium.geometry.duoprism import duoprism, polygon_vertices
from mycelium.geometry.intersection import (
    convex_hull,
    hull_edges,
    intersect_polytopes,
    unique_hyperplanes,
)
from mycelium.geometry.regular_polytopes import cell8, cell16, cell24, cell600
from mycelium.geometry.rotation import general_rotation, random_so4

REPO = Path(__file__).resolve().parent.parent
DEFAULT_JSON = REPO / "labs" / "data" / "t11_duoprism_sweep.json"

DUOPRISMS = ((3, 3), (4, 4), (3, 5))

# Textbook f-vectors (vertices, edges, faces, cells). The 120-cell has no
# constructor in this repo (regular_polytopes.cell120 raises), so its entry is
# the published signature.
KNOWN_SIGNATURES: dict[str, tuple[int, int, int, int]] = {
    "24-cell": (24, 96, 96, 24),
    "120-cell": (600, 1200, 720, 120),
    "600-cell": (120, 720, 1200, 600),
}

# Textbook f-vectors of the constructible regular 4-polytopes, used to guard
# ``f_vector`` at runtime.
CONSTRUCTIBLE_SIGNATURES: dict[str, tuple[int, int, int, int]] = {
    "8-cell": (16, 32, 24, 8),
    "16-cell": (8, 24, 32, 16),
    "24-cell": (24, 96, 96, 24),
    "600-cell": (120, 720, 1200, 600),
}

# 2*pi*k/m for the polygon-symmetry-relevant m, k = 1 .. m//2.
SYMMETRY_ORDERS = (3, 4, 5, 6, 8, 10, 12)
# Generic controls: irrational-ish angles that hit no polygon symmetry.
GENERIC_ANGLES = (("0.37rad", 0.37), ("1.0rad", 1.0), ("pi/7", np.pi / 7), ("pi/11", np.pi / 11))

TOL = 1e-7


def _angle_grid() -> list[tuple[str, float]]:
    grid = [("0", 0.0)]
    for m in SYMMETRY_ORDERS:
        for k in range(1, m // 2 + 1):
            grid.append((f"{k}/{m}", 2.0 * np.pi * k / m))
    return grid


def f_vector(vertices: np.ndarray, tol: float = TOL) -> tuple[int, int, int, int] | None:
    """(vertices, edges, faces, cells) of a 4D convex hull.

    ``cells`` counts distinct facet hyperplanes. ``faces`` sums the 2-faces of
    each 3D cell (projected to 3D and deduplicated by hyperplane) and halves the
    total, because every 2-face belongs to exactly two cells. Validated against
    the 8/16/24/600-cell textbook f-vectors.
    """
    v = np.asarray(vertices, dtype=float)
    if v.shape[0] < 5:
        return None
    try:
        hull = convex_hull(v)
    except QhullError:
        return None
    planes = unique_hyperplanes(hull.equations)
    values = v @ planes[:, :-1].T + planes[:, -1]
    on_plane = np.abs(values) <= tol

    n_faces = 0
    for k in range(planes.shape[0]):
        idx = np.where(on_plane[:, k])[0]
        pts = v[idx]
        if len(idx) < 3:
            continue
        if len(idx) == 3:
            n_faces += 1
            continue
        centre = pts.mean(axis=0)
        _, _, vt = np.linalg.svd(pts - centre, full_matrices=False)
        try:
            cell = ConvexHull((pts - centre) @ vt[:3].T)
        except QhullError:
            continue
        n_faces += unique_hyperplanes(cell.equations).shape[0]

    return len(v), len(hull_edges(v)), n_faces // 2, int(planes.shape[0])


def degree_stats(vertices: np.ndarray, edges: list[tuple[int, int]]) -> dict[str, float]:
    deg = np.zeros(len(vertices), dtype=int)
    for a, b in edges:
        deg[a] += 1
        deg[b] += 1
    return {"min": int(deg.min()), "max": int(deg.max()), "mean": round(float(deg.mean()), 4)}


def edge_stats(vertices: np.ndarray, edges: list[tuple[int, int]]) -> dict[str, float]:
    if not edges:
        return {"n": 0, "distinct": 0, "cv": 0.0}
    lengths = np.array([np.linalg.norm(vertices[a] - vertices[b]) for a, b in edges])
    return {
        "n": len(edges),
        "distinct": len({round(float(x), 6) for x in lengths}),
        "cv": round(float(lengths.std() / lengths.mean()), 6),
    }


def polygon_intersection_size(n: int, angle: float) -> int:
    """Vertices of an n-gon intersected with its ``angle`` rotation (2D)."""
    a = polygon_vertices(n)
    b = a @ general_rotation({"xy": angle})[:2, :2].T
    planes = unique_hyperplanes(np.vstack([ConvexHull(a).equations, ConvexHull(b).equations]))
    try:
        return int(HalfspaceIntersection(planes, np.zeros(2)).intersections.shape[0])
    except QhullError:
        return 0


def duoprism_signature(p: int, q: int) -> tuple[int, int, int, int]:
    """(V, E, F, C) of {p}x{q}: pq, 2pq, pq+p+q, p+q."""
    return p * q, 2 * p * q, p * q + p + q, p + q


def _signature_label(sig: tuple[int, int, int, int]) -> str | None:
    for name, known in KNOWN_SIGNATURES.items():
        if sig == known:
            return name
    return None


def measure(
    vertices_a: np.ndarray,
    vertices_b: np.ndarray,
    p: int,
    q: int,
    product: tuple[int, int] | None = None,
) -> dict:
    """Measure one intersection; ``product`` is the 2D (n_p, n_q) prediction."""
    rep = intersect_polytopes(vertices_a, vertices_b)
    iv = rep.intersection_vertices
    sig = f_vector(iv)
    record: dict = {
        "V": int(rep.n_intersection_vertices),
        "volume": round(float(rep.intersection_volume), 6),
        "volume_ratio": round(float(rep.volume_ratio), 6),
        "signature": list(sig) if sig else None,
        "match": _signature_label(sig) if sig else None,
        "duoprism_signature": list(duoprism_signature(p, q)),
        "is_duoprism_signature": bool(sig) and sig == duoprism_signature(p, q),
    }
    if sig:
        edges = hull_edges(iv)
        record["E"], record["F"], record["C"] = sig[1], sig[2], sig[3]
        record["edge_lengths"] = edge_stats(iv, edges)
        record["vertex_degrees"] = degree_stats(iv, edges)
        record["euler_check"] = sig[0] - sig[1] + sig[2] - sig[3]
    if product is not None:
        n_p, n_q = product
        record["product_prediction"] = {"n_p": n_p, "n_q": n_q, "V": n_p * n_q}
        record["product_match"] = int(rep.n_intersection_vertices) == n_p * n_q
    return record


def self_check() -> dict[str, list[int]]:
    """Recompute the constructible known f-vectors as a guard on ``f_vector``."""
    builders = {"8-cell": cell8, "16-cell": cell16, "24-cell": cell24, "600-cell": cell600}
    return {name: list(f_vector(build().vertices) or []) for name, build in builders.items()}


def sweep() -> dict:
    grid = _angle_grid()
    cases: list[dict] = []

    for p, q in DUOPRISMS:
        poly = duoprism(p, q)
        va = poly.vertices

        # Plane-preserving rotations: R = R_xy(a) + R_zw(b). The intersection is
        # the product (P n R_xy P) x (Q n R_zw Q) of two 2D polygon
        # intersections, so V = n_p * n_q and the f-vector is a duoprism's.
        for label_a, a in grid:
            n_p = polygon_intersection_size(p, a)
            for label_b, b in grid:
                n_q = polygon_intersection_size(q, b)
                R = general_rotation({"xy": a, "zw": b})
                cases.append(
                    {
                        "duoprism": f"{{{p}}}x{{{q}}}",
                        "family": "plane-preserving",
                        "rotation": {"xy": round(a, 9), "zw": round(b, 9)},
                        "rotation_label": {"xy": label_a, "zw": label_b},
                        **measure(va, va @ R.T, p, q, product=(n_p, n_q)),
                    }
                )

        # Plane-mixing rotations: R = R_xw(a) + R_yz(b) or R = R_xz(a) + R_yw(b).
        # These break the duoprism's plane decomposition, so the product theorem
        # does not apply and the intersection must be measured.
        angles = grid + [(lbl, ang) for lbl, ang in GENERIC_ANGLES]
        for planes in (("xz", "yw"), ("xw", "yz")):
            for label_a, a in angles:
                for label_b, b in angles:
                    R = general_rotation({planes[0]: a, planes[1]: b})
                    cases.append(
                        {
                            "duoprism": f"{{{p}}}x{{{q}}}",
                            "family": "plane-mixing",
                            "rotation": {planes[0]: round(a, 9), planes[1]: round(b, 9)},
                            "rotation_label": {planes[0]: label_a, planes[1]: label_b},
                            **measure(va, va @ R.T, p, q),
                        }
                    )

    # Seeded generic control (random_so4(seed=0)) for each duoprism.
    for p, q in DUOPRISMS:
        va = duoprism(p, q).vertices
        R = random_so4(seed=0)
        cases.append(
            {
                "duoprism": f"{{{p}}}x{{{q}}}",
                "family": "random-control",
                "rotation": {"random_so4": 0},
                "rotation_label": {"random_so4": "seed=0"},
                **measure(va, va @ R.T, p, q),
            }
        )

    # Cross-family intersections: two different duoprisms, identity and
    # half-step rotations. Secondary block; the product theorem does not apply.
    for p, q in DUOPRISMS:
        for r, s in DUOPRISMS:
            if (p, q) >= (r, s):
                continue
            va = duoprism(p, q).vertices
            vb = duoprism(r, s).vertices
            for label, angles in (
                ("identity", {}),
                ("halfstep-both", {"xy": np.pi / p, "zw": np.pi / r}),
            ):
                R = general_rotation(angles) if angles else np.eye(4)
                cases.append(
                    {
                        "duoprism": f"{{{p}}}x{{{q}}} n {{{r}}}x{{{s}}}",
                        "family": "cross",
                        "rotation": {k: round(v, 9) for k, v in angles.items()},
                        "rotation_label": {"case": label},
                        **measure(va, vb @ R.T, min(p, r), min(q, s)),
                    }
                )

    return {"cases": cases, "summary": summarise(cases)}


def summarise(cases: list[dict]) -> dict:
    by_family: dict[str, int] = {}
    for c in cases:
        by_family[c["family"]] = by_family.get(c["family"], 0) + 1

    matches = [c for c in cases if c.get("match")]
    product_cases = [c for c in cases if "product_match" in c]
    degree_cases = [c for c in cases if "vertex_degrees" in c]

    signatures: dict[str, dict] = {}
    for c in cases:
        sig = c.get("signature")
        if not sig:
            continue
        key = ",".join(str(x) for x in sig)
        entry = signatures.setdefault(key, {"count": 0, "example": c["duoprism"], "max_V": sig[0]})
        entry["count"] += 1
        entry["max_V"] = max(entry["max_V"], sig[0])

    max_v: dict[str, int] = {}
    max_v_family: dict[str, int] = {}
    for c in cases:
        if c["family"] == "cross":
            continue
        key = c["duoprism"]
        max_v[key] = max(max_v.get(key, 0), c["V"])
        max_v_family[c["family"]] = max(max_v_family.get(c["family"], 0), c["V"])

    # A plane-preserving intersection is the product of two 2D polygon
    # intersections, so its f-vector must be the duoprism one:
    # (V, 2V, V + C, C) with C = n_p + n_q.
    n_formula = 0
    for c in product_cases:
        sig = c.get("signature")
        pred = c.get("product_prediction") or {}
        if not sig:
            continue
        cells = pred.get("n_p", 0) + pred.get("n_q", 0)
        if list(sig) == [sig[0], 2 * sig[0], sig[0] + cells, cells]:
            n_formula += 1

    means = [c["vertex_degrees"]["mean"] for c in degree_cases]
    scored = [c for c in cases if c.get("signature")]
    near_misses = {}
    for name, known in KNOWN_SIGNATURES.items():
        best = min(
            scored,
            key=lambda c: (abs(c["V"] - known[0]), abs(c["signature"][1] - known[1])),
        )
        near_misses[name] = {
            "duoprism": best["duoprism"],
            "family": best["family"],
            "rotation_label": best["rotation_label"],
            "signature": best["signature"],
            "d_V": best["V"] - known[0],
            "d_E": best["signature"][1] - known[1],
        }

    # Every measured signature whose vertex count equals a known polytope's.
    vertex_counts = {sig[0] for sig in KNOWN_SIGNATURES.values()}
    same_v: dict[str, list[list[int]]] = {}
    for c in scored:
        if c["V"] in vertex_counts:
            same_v.setdefault(str(c["V"]), set()).add(tuple(c["signature"]))
    same_v = {k: [list(s) for s in sorted(v)] for k, v in same_v.items()}

    return {
        "n_cases": len(cases),
        "by_family": by_family,
        "n_signature_matches": len(matches),
        "matches": matches[:10],
        "n_product_cases": len(product_cases),
        "n_product_match": sum(1 for c in product_cases if c["product_match"]),
        "n_duoprism_formula": n_formula,
        "n_degree4": sum(
            1
            for c in degree_cases
            if c["vertex_degrees"]["min"] == 4 and c["vertex_degrees"]["max"] == 4
        ),
        "n_with_degrees": len(degree_cases),
        "max_mean_degree": max(means) if means else 0.0,
        "max_V_by_duoprism": max_v,
        "max_V_by_family": max_v_family,
        "max_V_overall": max((c["V"] for c in cases if c["family"] != "cross"), default=0),
        "distinct_signatures": len(signatures),
        "near_misses": near_misses,
        "signatures_at_known_vertex_counts": same_v,
        "signatures": dict(sorted(signatures.items(), key=lambda kv: -kv[1]["max_V"])),
    }


def _notable(cases: list[dict], limit: int = 24, flagged_limit: int = 40) -> list[dict]:
    """Full records worth keeping: matches, non-degree-4, and the largest hulls."""
    flagged = [
        c
        for c in cases
        if c.get("match")
        or ("vertex_degrees" in c and c["vertex_degrees"]["min"] != 4)
        or ("product_match" in c and not c["product_match"])
    ][:flagged_limit]
    ranked = sorted(cases, key=lambda c: -c["V"])[:limit]
    seen: set[int] = set()
    out = []
    for c in flagged + ranked:
        if id(c) in seen:
            continue
        seen.add(id(c))
        out.append(c)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", default=str(DEFAULT_JSON), help="output JSON path")
    parser.add_argument("--full", action="store_true", help="write every case, not just notable ones")
    args = parser.parse_args(argv)

    check = self_check()
    for name, sig in check.items():
        if tuple(sig) != CONSTRUCTIBLE_SIGNATURES[name]:
            raise SystemExit(f"f_vector self-check failed for {name}: {sig}")

    result = sweep()
    summary = result["summary"]
    cases = result["cases"]

    print(f"T11 duoprism sweep: {summary['n_cases']} cases")
    print(f"  f-vector self-check : {check}")
    print(f"  families            : {summary['by_family']}")
    print(f"  exceptional matches : {summary['n_signature_matches']}")
    print(
        f"  product theorem     : {summary['n_product_match']}/{summary['n_product_cases']} "
        "plane-preserving cases match V = n_p * n_q"
    )
    print(
        f"  duoprism f-vector    : {summary['n_duoprism_formula']}/{summary['n_product_cases']} "
        "plane-preserving cases match (V, 2V, V+C, C)"
    )
    print(
        f"  degree-4 vertices   : {summary['n_degree4']}/{summary['n_with_degrees']} cases"
    )
    print(f"  max mean degree     : {summary['max_mean_degree']}")
    print(f"  max V per duoprism  : {summary['max_V_by_duoprism']}")
    print(f"  max V per family    : {summary['max_V_by_family']}")
    print(f"  max V overall       : {summary['max_V_overall']}")
    print(f"  distinct f-vectors  : {summary['distinct_signatures']}")
    print("\nknown signatures (V, E, F, C):")
    for name, sig in KNOWN_SIGNATURES.items():
        print(f"  {name:9} {sig}")
    print("\ntop distinct f-vectors (V, E, F, C) x count:")
    for key, entry in list(summary["signatures"].items())[:12]:
        print(f"  ({key}) x {entry['count']}  e.g. {entry['example']}")

    payload = {
        "experiment": "T11",
        "hypothesis": (
            "A non-generic rotation or a {3}x{3}, {4}x{4}, or {3}x{5} duoprism "
            "intersection yields a known exceptional polytope (24-cell, 120-cell, "
            "600-cell) or a reproducible candidate with a distinct f-vector signature."
        ),
        "seed": "none (fixed rational grid); random_so4(seed=0) control included",
        "known_signatures": {k: list(v) for k, v in KNOWN_SIGNATURES.items()},
        "f_vector_self_check": self_check(),
        "summary": summary,
        "notable_cases": _notable(cases),
    }
    if args.full:
        payload["cases"] = cases
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
