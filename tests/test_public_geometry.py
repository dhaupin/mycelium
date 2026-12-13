"""Geometry payloads for the browser viewer."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEOMETRY = ROOT / "web" / "public" / "data" / "geometry"


def load(name: str) -> dict:
    return json.loads((GEOMETRY / name).read_text(encoding="utf-8"))


def test_penrose_payload_keeps_vertices_rhombi_and_pentagrid():
    data = load("penrose.json")
    assert len(data["vertices"]) > 100
    assert len(data["rhombi"]) > 100
    assert len(data["grid"]["normals"]) == 5
    assert len(data["grid"]["offsets"]) == 5
    assert 1.60 < data["ratio"] < 1.65


def test_duoprism_payloads_have_both_copies_and_the_intersection():
    for slug in ("halfstep-p", "halfstep-both", "generic-6deg"):
        data = load(f"duoprism-{slug}.json")
        names = [group["name"] for group in data["groups"]]
        assert names == ["copy A", "copy B (rotated)", "intersection"]
        for group in data["groups"]:
            assert all(len(vertex) == 4 for vertex in group["vertices"])
            assert all(len(edge) == 2 for edge in group["edges"])


def test_d4_payload_has_the_cell_and_point_layers():
    data = load("d4.json")
    assert [group["name"] for group in data["groups"]] == ["24-cell Voronoi cell"]
    assert [point["name"] for point in data["points"]] == [
        "kissing vectors (24)",
        "D4 points (sample)",
    ]
    assert len(data["points"][0]["vertices"]) == 24
    assert len(data["points"][1]["vertices"]) == 160


def test_polytope_payloads_have_the_expected_vertex_counts():
    assert len(load("600cell.json")["groups"][0]["vertices"]) == 120
    assert len(load("24cell.json")["groups"][0]["vertices"]) == 24
    compare = load("compare120.json")
    assert len(compare["groups"]) == 2
    assert len(compare["groups"][0]["vertices"]) == 120
