"""Experiment: intersect two {5}x{12} duoprisms in R^4.

Run:  python -m experiments.duoprism_intersection

Writes a JSON report and interactive HTML viewers to experiments/out/.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from mycelium.geometry.duoprism import duoprism
from mycelium.geometry.intersection import hull_edges, intersect_polytopes
from mycelium.geometry.rotation import isoclinic, plane_rotation
from mycelium.viz import save_html, viewer_data as build_viewer_data

OUT = Path(__file__).resolve().parent / "out"
P, Q = 5, 12


def rot_xy_zw(a: float, b: float) -> np.ndarray:
    """Rotate the xy-plane by ``a`` and the zw-plane by ``b`` independently."""
    return plane_rotation(2, 3, b) @ plane_rotation(0, 1, a)


def analyze(name: str, A, R: np.ndarray):
    B = A.vertices @ R.T
    rep = intersect_polytopes(A.vertices, B)
    iv = rep.intersection_vertices
    radii = np.linalg.norm(iv, axis=1) if len(iv) else np.array([0.0])
    metrics = {
        "name": name,
        "n_intersection_vertices": rep.n_intersection_vertices,
        "n_intersection_facets": rep.n_intersection_facets,
        "intersection_volume": round(rep.intersection_volume, 6),
        "volume_ratio": round(rep.volume_ratio, 6),
        "n_shared_vertices": rep.n_shared_vertices,
        "vertex_radius": round(float(radii.mean()), 6),
        "vertex_radius_cv": float(radii.std() / radii.mean()) if radii.mean() else 0.0,
    }
    return rep, B, iv, metrics


def viewer_data(A, B, iv) -> dict:
    inter_edges = hull_edges(iv) if len(iv) >= 5 else []
    return build_viewer_data(
        groups=[
            {"name": "copy A", "color": "#4aa3ff", "alpha": 0.22, "width": 0.9,
             "vertices": A.vertices, "edges": A.edges},
            {"name": "copy B (rotated)", "color": "#ff7a45", "alpha": 0.22, "width": 0.9,
             "vertices": B, "edges": A.edges},
            {"name": "intersection", "color": "#ffd166", "alpha": 0.95, "width": 1.4,
             "vertices": iv, "edges": inter_edges},
        ],
    )


def viewer(path: Path, title: str, A, B, iv) -> None:
    save_html(path, **viewer_data(A, B, iv), title=title)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    A = duoprism(P, Q)
    V = A.vertices

    cases = {
        # half a pentagon step -> intersection is the duoprism {10}x{12}
        "halfstep-p": rot_xy_zw(np.pi / P, 0.0),
        # half steps in both planes -> intersection is {10}x{24}
        "halfstep-both": rot_xy_zw(np.pi / P, np.pi / Q),
        # generic rotation: a genuinely new 240-vertex polytope (not a duoprism)
        "generic-6deg": isoclinic(2 * np.pi / 60, "right"),
    }

    report = {"duoprism": f"{{{P}}}x{{{Q}}}", "cases": []}
    print(f"{P}x{Q} duoprism: {A.n_vertices} vertices, {A.n_edges} edges\n")
    header = f"{'case':22} {'IV':>5} {'IF':>4} {'volume':>10} {'ratio':>7} {'shared':>6} {'radius':>9} {'radius_cv':>10}"
    print(header)
    print("-" * len(header))

    for slug, R in cases.items():
        rep, B, iv, metrics = analyze(slug, A, R)
        report["cases"].append(metrics)
        viewer(OUT / f"{slug}.html", f"{{5}}x{{12}} - {slug}", A, B, iv)
        print(
            f"{slug:22} {metrics['n_intersection_vertices']:5d} "
            f"{metrics['n_intersection_facets']:4d} "
            f"{metrics['intersection_volume']:10.5f} "
            f"{metrics['volume_ratio']:7.4f} "
            f"{metrics['n_shared_vertices']:6d} "
            f"{metrics['vertex_radius']:9.5f} "
            f"{metrics['vertex_radius_cv']:10.2e}"
        )

    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    index = ["<!DOCTYPE html><html><head><meta charset='utf-8'>",
             "<title>mycelium - duoprism experiments</title>",
             "<style>body{background:#0b0d12;color:#cfd6e4;font:14px/1.6 ui-monospace,monospace;"
             "max-width:760px;margin:40px auto;padding:0 16px}a{color:#7cc7ff}"
             "td,th{padding:4px 10px;text-align:right;border-bottom:1px solid #232a3a}"
             "th:first-child,td:first-child{text-align:left}</style></head><body>",
             "<h1>Two {5}x{12} duoprisms in R^4</h1>",
             "<p>Each viewer shows copy A (blue), the rotated copy B (orange), and the "
             "convex intersection (yellow). Drag to orbit, scroll to zoom, slide the "
             "xy/zw controls to rotate the whole configuration in 4D.</p>",
             "<p><b>halfstep-p</b>: rotating one polygon plane by half a step "
             "(pi/p) makes the intersection the duoprism {2p}x{q} = {10}x{12}. "
             "<b>halfstep-both</b>: half steps in both planes give {10}x{24}. "
             "<b>generic-6deg</b>: a generic rotation gives a 240-vertex polytope "
             "that is <i>not</i> a duoprism.</p><ul>"]
    for slug in cases:
        index.append(f"<li><a href='{slug}.html'>{slug}</a></li>")
    index.append("</ul><h2>Metrics</h2><table><tr><th>case</th><th>vertices</th>"
                 "<th>facets</th><th>volume</th><th>ratio</th><th>radius CV</th></tr>")
    for m in report["cases"]:
        index.append(
            f"<tr><td>{m['name']}</td><td>{m['n_intersection_vertices']}</td>"
            f"<td>{m['n_intersection_facets']}</td><td>{m['intersection_volume']:.5f}</td>"
            f"<td>{m['volume_ratio']:.4f}</td><td>{m['vertex_radius_cv']:.2e}</td></tr>"
        )
    index.append("</table></body></html>")
    (OUT / "index.html").write_text("\n".join(index), encoding="utf-8")

    print(f"\nwrote {len(cases)} viewers + report to {OUT}")


if __name__ == "__main__":
    main()
