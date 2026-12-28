"""T469: documented HTTP routes and fields match the server route table."""

from __future__ import annotations

import re
from pathlib import Path

from mycelium_ext.connectors.http_api_server import HTTP_ROUTES, _match_http_route

ROOT = Path(__file__).resolve().parents[1]
HTTP_DOC = ROOT / "docs" / "HTTP_API.md"
API_DOC = ROOT / "docs" / "API.md"


def _endpoint_rows():
    text = HTTP_DOC.read_text(encoding="utf-8")
    section = text.split("## Endpoints", 1)[1].split("### Query", 1)[0]
    rows = []
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 5 or cells[0] == "Method":
            continue
        if set(cells[0]) <= {"-", " "}:
            continue
        rows.append(cells)
    return rows


def _first_code(cell: str) -> str:
    match = re.search(r"`([^`]+)`", cell)
    assert match, f"expected a code span in {cell!r}"
    return match.group(1)


def _fields(cell: str) -> set[str]:
    return set(re.findall(r"`([a-z_][a-z0-9_]*)`", cell))


def _expected_routes():
    routes = {}
    for route in HTTP_ROUTES:
        key = (route.method, route.path)
        assert key not in routes, f"duplicate route in HTTP_ROUTES: {key}"
        routes[key] = (
            set(route.body_fields) | set(route.item_fields),
            set(route.query_fields),
        )
    return routes


def test_endpoint_table_matches_http_routes_and_fields():
    expected = _expected_routes()
    documented = {}
    for method_cell, path_cell, body_cell, query_cell, _purpose in _endpoint_rows():
        key = (_first_code(method_cell), _first_code(path_cell))
        assert key not in documented, f"duplicate documented route: {key}"
        documented[key] = (_fields(body_cell), _fields(query_cell))
    assert set(documented) == set(expected)
    for key, fields in expected.items():
        assert documented[key] == fields, key


def test_route_matcher_handles_every_declared_route():
    for route in HTTP_ROUTES:
        path = (
            route.path.replace("{name}", "documents")
            .replace("{table}", "documents")
            .replace("{key}", "doc-1")
        )
        parts = [part for part in path.split("/") if part]
        matched, params = _match_http_route(route.method, parts)
        assert matched is route, route
        assert set(params) == set(re.findall(r"{([a-z_]+)}", route.path))


def test_api_doc_http_route_mentions_match_the_route_table():
    expected = _expected_routes()
    text = API_DOC.read_text(encoding="utf-8")
    assert "/mycelium/http-api" in text
    # docs/API.md is a Python/Node reference and currently names no concrete HTTP
    # routes. Any future method/path mention must match HTTP_ROUTES.
    for method, path in re.findall(
        r"`(GET|POST|PUT|DELETE|PATCH)\s+(/[^`\s]+)`", text
    ):
        assert (method, path) in expected, f"docs/API.md names unknown route {method} {path}"
    route_paths = {route.path for route in HTTP_ROUTES}
    for path in re.findall(r"`(/[^`\s]*)`", text):
        if path.startswith(("/v1/", "/rest/v1/", "/d1/")):
            assert path in route_paths, f"docs/API.md names unknown path {path}"
