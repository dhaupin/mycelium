"""Scan duoprisms {p}x{q} and verify the half-step doubling theorem.

Claim (verified numerically here): for a duoprism {p}x{q}, intersecting it with
a copy rotated by pi/p in the p-gon plane yields the duoprism {2p}x{q}. Half a
step in both planes yields {2p}x{2q}.

Run: python -m experiments.duoprism_family_scan
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from mycelium.geometry.duoprism import duoprism
from mycelium.geometry.intersection import intersect_polytopes
from mycelium.geometry.rotation import plane_rotation

OUT = Path(__file__).resolve().parent / "out"


def half_step(p: int, q: int, both: bool):
    R = plane_rotation(0, 1, np.pi / p)
    if both:
        R = plane_rotation(2, 3, np.pi / q) @ R
    return R


def expected_volume(p: int, q: int, both: bool) -> float:
    """Volume of {2p}x{q} (or {2p}x{2q}) from the 2D polygon areas."""
    r_2p = np.cos(np.pi / p) / np.cos(np.pi / (2 * p))
    area_2p = p * r_2p**2 * np.sin(np.pi / p)
    if both:
        r_2q = np.cos(np.pi / q) / np.cos(np.pi / (2 * q))
        area_2q = q * r_2q**2 * np.sin(np.pi / q)
        return float(area_2p * area_2q)
    area_q = 0.5 * q * np.sin(2 * np.pi / q)
    return float(area_2p * area_q)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for both in (False, True):
        for p in range(3, 9):
            for q in range(3, 13):
                A = duoprism(p, q)
                R = half_step(p, q, both)
                rep = intersect_polytopes(A.vertices, A.vertices @ R.T)
                iv = rep.intersection_vertices
                radii = np.linalg.norm(iv, axis=1)
                n_expected = (4 if both else 2) * p * q
                f_expected = (2 * p + 2 * q) if both else (2 * p + q)
                rows.append(
                    {
                        "p": p,
                        "q": q,
                        "both": both,
                        "n": rep.n_intersection_vertices,
                        "n_expected": n_expected,
                        "facets": rep.n_intersection_facets,
                        "facets_expected": f_expected,
                        "volume": rep.intersection_volume,
                        "volume_expected": expected_volume(p, q, both),
                        "radius_cv": float(radii.std() / radii.mean()),
                    }
                )

    n_ok = sum(r["n"] == r["n_expected"] for r in rows)
    f_ok = sum(r["facets"] == r["facets_expected"] for r in rows)
    v_ok = sum(
        abs(r["volume"] - r["volume_expected"]) <= 1e-6 * max(1.0, r["volume_expected"])
        for r in rows
    )
    s_ok = sum(r["radius_cv"] < 1e-9 for r in rows)

    print(f"checked {len(rows)} duoprisms x 2 rotation modes")
    print(f"  vertex count   matches 2pq / 4pq : {n_ok}/{len(rows)}")
    print(f"  facet count    matches 2p+q/2p+2q : {f_ok}/{len(rows)}")
    print(f"  volume         matches polygon formula: {v_ok}/{len(rows)}")
    print(f"  vertices on a common sphere (cv<1e-9): {s_ok}/{len(rows)}")

    with (OUT / "family_scan.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (OUT / "family_scan.json").write_text(
        json.dumps(
            {
                "n_cases": len(rows),
                "vertex_count_ok": n_ok,
                "facet_count_ok": f_ok,
                "volume_ok": v_ok,
                "spherical_ok": s_ok,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"wrote {OUT/'family_scan.csv'}")


if __name__ == "__main__":
    main()
