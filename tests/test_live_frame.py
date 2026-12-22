"""Live docs frame generator and committed frame contract."""

from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "live_frame.py"
COMMITTED = ROOT / "web" / "public" / "data" / "live-frame.json"
DEFAULT_RECEIPT = ROOT / "labs" / "data" / "lane_default.json"
REAL_REPORT = ROOT / "labs" / "data" / "lane_real_report.json"


def _module():
    spec = importlib.util.spec_from_file_location("live_frame", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _temp_tree(tmp_path, monkeypatch):
    module = _module()
    data = tmp_path / "labs" / "data"
    data.mkdir(parents=True)
    shutil.copy2(DEFAULT_RECEIPT, data / "lane_default.json")
    shutil.copy2(REAL_REPORT, data / "lane_real_report.json")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    return module, tmp_path


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_committed_lanes_frame_matches_receipts():
    module = _module()
    assert module.main(["--check", "--quiet"]) == 0

    frame = _load_json(COMMITTED)
    module.validate_payload(frame)
    assert frame["schema"] == "mycelium-live-frame@1"
    assert frame["generated_from"] == [
        "labs/data/lane_default.json",
        "labs/data/lane_real_report.json",
    ]

    default = _load_json(DEFAULT_RECEIPT)
    report = _load_json(REAL_REPORT)
    lanes = frame["frames"]["lanes"]
    assert lanes["title"] == "Lane frontier"
    assert lanes["columns"] == ["lane", "status", "bytes", "recall@10"]
    assert lanes["scope"] == "20newsgroups-lsa holdout, 64D"
    assert lanes["rows"]

    stable = [row for row in lanes["rows"] if row["status"] == "stable"]
    assert len(stable) == 1
    stable_row = stable[0]
    assert stable_row["lane_id"] == default["example_lane_id"]
    assert stable_row["cells"][0] == "packed-residual-e8 6+5"
    assert stable_row["cells"][1] == "stable"

    report_rows = {row["lane_id"]: row for row in report["pareto"]}
    assert {row["lane_id"] for row in lanes["rows"]} == set(report_rows)
    assert {row["status"] for row in lanes["rows"]} == {"stable", "frontier"}
    assert len(lanes["rows"]) == report["pareto_count"] == 22

    default_metrics = report_rows[default["example_lane_id"]]["metrics"]
    assert stable_row["cells"][2] == f"{default_metrics['bytes_per_code']:g} B"
    assert stable_row["cells"][3] == f"{default_metrics['recall_at_10'] * 100:.1f}%"

    for row in lanes["rows"]:
        assert row["source"] == "labs/data/lane_real_report.json"
        assert row["scope"] == lanes["scope"]
        assert row["status"] in module.ALLOWED_STATUSES
        if row["status"] == "frontier":
            metrics = report_rows[row["lane_id"]]["metrics"]
            assert row["cells"] == [
                row["lane_id"],
                "frontier",
                f"{metrics['bytes_per_code']:g} B",
                f"{metrics['recall_at_10'] * 100:.1f}%",
            ]

    sources = {source["label"]: source for source in lanes["sources"]}
    assert sources["default"]["path"] == "labs/data/lane_default.json"
    assert sources["default"]["sha256"] == _sha256(DEFAULT_RECEIPT)
    assert sources["receipt"]["path"] == "labs/data/lane_real_report.json"
    assert sources["receipt"]["sha256"] == _sha256(REAL_REPORT)

    web_output, docs_output = module.output_paths()
    assert docs_output.read_bytes() == web_output.read_bytes()


def test_build_is_deterministic_and_stable_is_first():
    module = _module()
    first = module.build_payload()
    second = module.build_payload()
    assert first == second
    assert module.serialize(first) == module.serialize(second)
    rows = first["frames"]["lanes"]["rows"]
    assert rows[0]["status"] == "stable"
    rest_bytes = []
    for row in rows[1:]:
        assert row["status"] == "frontier"
        rest_bytes.append((float(row["cells"][2].split()[0]), row["lane_id"]))
    assert rest_bytes == sorted(rest_bytes)


def test_build_writes_and_check_detects_stale_output(tmp_path, monkeypatch):
    module, root = _temp_tree(tmp_path, monkeypatch)
    assert module.main(["--quiet"]) == 0
    web_output, docs_output = module.output_paths(root)
    assert web_output.is_file()
    assert docs_output.is_file()
    assert docs_output.read_bytes() == web_output.read_bytes()
    assert module.main(["--check", "--quiet"]) == 0

    # A receipt edit must require regenerated frames, even when only the
    # receipt bytes changed (the source digest is part of the frame).
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report_path.write_text(report_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert module.main(["--check", "--quiet"]) == 1

    assert module.main(["--quiet"]) == 0
    assert module.main(["--check", "--quiet"]) == 0

    # Each copy is checked on its own: a missing or stale docs copy fails too.
    docs_output.unlink()
    assert module.main(["--check", "--quiet"]) == 1
    assert module.main(["--quiet"]) == 0
    assert module.main(["--check", "--quiet"]) == 0
    docs_output.write_text(docs_output.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert module.main(["--check", "--quiet"]) == 1
    assert module.main(["--quiet"]) == 0
    assert module.main(["--check", "--quiet"]) == 0
    web_output.unlink()
    assert module.main(["--check", "--quiet"]) == 1


def test_check_rejects_unknown_status_in_existing_frame(tmp_path, monkeypatch):
    module, root = _temp_tree(tmp_path, monkeypatch)
    assert module.main(["--quiet"]) == 0
    output, _ = module.output_paths(root)
    frame = _load_json(output)
    frame["frames"]["lanes"]["rows"][0]["status"] = "experimental"
    output.write_text(json.dumps(frame), encoding="utf-8")

    with pytest.raises(module.FrameError, match="unknown frame status"):
        module.validate_payload(frame)
    assert module.main(["--check", "--quiet"]) == 1


def _set_unknown_receipt_status(report):
    report["pareto"][0]["status"] = "error"


def _remove_pareto(report):
    del report["pareto"]


def _break_pareto_count(report):
    report["pareto_count"] += 1


def _remove_default_lane(report):
    default = json.loads(DEFAULT_RECEIPT.read_text(encoding="utf-8"))
    report["pareto"] = [
        row for row in report["pareto"] if row["lane_id"] != default["example_lane_id"]
    ]
    report["pareto_count"] = len(report["pareto"])


def _break_metric(report):
    del report["pareto"][0]["metrics"]["recall_at_10"]


def _out_of_range_recall(report):
    report["pareto"][0]["metrics"]["recall_at_10"] = 1.2


def _failed_candidate(report):
    report["failed"] = 1
    report["passed"] -= 1


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (_set_unknown_receipt_status, "unsupported lane receipt status"),
        (_remove_pareto, "pareto"),
        (_break_pareto_count, "pareto_count"),
        (_remove_default_lane, "default lane"),
        (_break_metric, "recall_at_10"),
        (_out_of_range_recall, "recall_at_10"),
        (_failed_candidate, "failed candidates"),
    ],
)
def test_malformed_receipts_fail_closed(tmp_path, monkeypatch, mutate, needle):
    module, root = _temp_tree(tmp_path, monkeypatch)
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report = _load_json(report_path)
    mutate(report)
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(module.FrameError, match=needle):
        module.build_payload(root)
    assert module.main(["--quiet"]) == 1


def test_prebuild_ci_and_docs_deploy_check_the_frame():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    prebuild = package["scripts"]["prebuild"]
    assert "scripts/live_frame.py --check" in prebuild
    assert prebuild.index("scripts/live_frame.py --check") < prebuild.index("npm ci --prefix web")
    assert package["scripts"]["docs"].startswith("python3 scripts/live_frame.py --check &&")
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "scripts/live_frame.py --check" in workflow
    deploy = (ROOT / ".github" / "workflows" / "docs-deploy.yml").read_text(encoding="utf-8")
    assert "scripts/live_frame.py --check" in deploy
    for path in (
        "labs/data/lane_default.json",
        "labs/data/lane_real_report.json",
        "web/public/data/live-frame.json",
    ):
        assert path in deploy, path


def test_invalid_json_receipt_fails_closed(tmp_path, monkeypatch):
    module, root = _temp_tree(tmp_path, monkeypatch)
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report_path.write_text("{", encoding="utf-8")
    with pytest.raises(module.FrameError, match="not valid JSON"):
        module.build_payload(root)
    assert module.main(["--check", "--quiet"]) == 1


# --- minimal Liquid renderer for the docs include -------------------------
# Jekyll is not installed in the Python test lane. This renders the actual
# docs include with the Liquid subset it uses (comment, assign, if/elsif/else,
# unless, for, escape) against docs/_data/live_frame.json and the docs config
# values, then checks the rendered HTML contract.

_LIQUID_TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)


def _liquid_tokens(template: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    trim_next = False
    for match in _LIQUID_TAG.finditer(template):
        text = template[pos:match.start()]
        if trim_next:
            text = text.lstrip()
        raw = match.group(0)
        left_trim = raw.startswith("{{-") or raw.startswith("{%-")
        right_trim = raw.endswith("-}}") or raw.endswith("-%}")
        if left_trim:
            if tokens and tokens[-1][0] == "text":
                tokens[-1] = ("text", tokens[-1][1].rstrip())
            text = text.rstrip()
        if text:
            tokens.append(("text", text))
        inner = raw[2:-2]
        if left_trim:
            inner = inner[1:]
        if right_trim:
            inner = inner[:-1]
        inner = inner.strip()
        tokens.append(("output" if raw.startswith("{{") else "tag", inner))
        trim_next = right_trim
        pos = match.end()
    tail = template[pos:]
    if trim_next:
        tail = tail.lstrip()
    if tail:
        tokens.append(("text", tail))
    return tokens


def _parse_liquid(tokens):
    pos = 0

    def parse_block(stops):
        nonlocal pos
        nodes = []
        while pos < len(tokens):
            kind, content = tokens[pos]
            if kind == "text":
                nodes.append(("text", content))
                pos += 1
                continue
            if kind == "output":
                nodes.append(("output", content))
                pos += 1
                continue
            name, _, rest = content.partition(" ")
            rest = rest.strip()
            if name in stops:
                return nodes, name, rest
            pos += 1
            if name == "comment":
                while pos < len(tokens):
                    inner_kind, inner = tokens[pos]
                    pos += 1
                    if inner_kind == "tag" and inner.split()[0] == "endcomment":
                        break
                else:
                    raise AssertionError("unclosed Liquid comment in include")
            elif name == "assign":
                var, _, expr = rest.partition("=")
                nodes.append(("assign", var.strip(), expr.strip()))
            elif name == "if":
                branches = []
                body, stop, stop_rest = parse_block({"elsif", "else", "endif"})
                branches.append((rest, body))
                while stop == "elsif":
                    condition = stop_rest
                    pos += 1
                    body, stop, stop_rest = parse_block({"elsif", "else", "endif"})
                    branches.append((condition, body))
                if stop == "else":
                    pos += 1
                    body, stop, _ = parse_block({"endif"})
                    branches.append((None, body))
                if stop != "endif":
                    raise AssertionError("unclosed Liquid if in include")
                pos += 1
                nodes.append(("if", branches))
            elif name == "unless":
                body, stop, _ = parse_block({"else", "endunless"})
                else_body = None
                if stop == "else":
                    pos += 1
                    else_body, stop, _ = parse_block({"endunless"})
                if stop != "endunless":
                    raise AssertionError("unclosed Liquid unless in include")
                pos += 1
                nodes.append(("unless", (rest, body, else_body)))
            elif name == "for":
                var, sep, iterable = rest.partition(" in ")
                if not sep:
                    raise AssertionError(f"bad Liquid for tag: {rest}")
                body, stop, _ = parse_block({"endfor"})
                if stop != "endfor":
                    raise AssertionError("unclosed Liquid for in include")
                pos += 1
                nodes.append(("for", var.strip(), iterable.strip(), body))
            else:
                raise AssertionError(f"unsupported Liquid tag in include: {name}")
        return nodes, None, None

    nodes, stop, _ = parse_block(set())
    if stop is not None:
        raise AssertionError("unbalanced Liquid blocks in include")
    return nodes


def _liquid_atom(expr, env):
    expr = expr.strip()
    if len(expr) >= 2 and expr[0] == expr[-1] and expr[0] in "'\"":
        return expr[1:-1]
    if expr == "true":
        return True
    if expr == "false":
        return False
    if expr in ("nil", "null"):
        return None
    if re.match(r"^-?\d+$", expr):
        return int(expr)
    match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(.*)$", expr)
    if not match:
        raise AssertionError(f"bad Liquid expression: {expr}")
    name, rest = match.groups()
    if name not in env:
        raise AssertionError(f"undefined Liquid variable: {name}")
    value = env[name]
    pos = 0
    while pos < len(rest):
        if rest[pos] == ".":
            accessor = re.match(r"\.([A-Za-z_][A-Za-z0-9_]*)", rest[pos:])
            if not accessor:
                raise AssertionError(f"bad Liquid accessor in: {expr}")
            key = accessor.group(1)
            pos += len(accessor.group(0))
        elif rest[pos] == "[":
            end = rest.find("]", pos)
            if end == -1:
                raise AssertionError(f"unclosed Liquid index in: {expr}")
            key = _liquid_atom(rest[pos + 1:end], env)
            pos = end + 1
        else:
            raise AssertionError(f"bad Liquid accessor in: {expr}")
        if key == "size" and isinstance(value, (list, dict, str)):
            value = len(value)
        elif isinstance(value, dict):
            value = value.get(key)
        elif isinstance(value, list):
            value = value[int(key)]
        else:
            raise AssertionError(f"cannot read {key!r} from {value!r}")
    return value


def _liquid_value(expr, env):
    parts = [part.strip() for part in expr.split("|")]
    value = _liquid_atom(parts[0], env)
    for flt in parts[1:]:
        if flt == "escape":
            value = html.escape("" if value is None else str(value), quote=True)
        else:
            raise AssertionError(f"unsupported Liquid filter: {flt}")
    return value


def _liquid_condition(expr, env):
    for op in ("==", "!=", ">=", "<=", ">", "<"):
        if op in expr:
            left, right = expr.split(op, 1)
            a = _liquid_atom(left, env)
            b = _liquid_atom(right, env)
            if op == "==":
                return a == b
            if op == "!=":
                return a != b
            if op == ">=":
                return a >= b
            if op == "<=":
                return a <= b
            if op == ">":
                return a > b
            return a < b
    return bool(_liquid_atom(expr, env))


def _render_liquid_nodes(nodes, env):
    out = []
    for node in nodes:
        kind = node[0]
        if kind == "text":
            out.append(node[1])
        elif kind == "output":
            value = _liquid_value(node[1], env)
            out.append("" if value is None else str(value))
        elif kind == "assign":
            env[node[1]] = _liquid_value(node[2], env)
        elif kind == "if":
            for condition, body in node[1]:
                if condition is None or _liquid_condition(condition, env):
                    out.append(_render_liquid_nodes(body, env))
                    break
        elif kind == "unless":
            condition, body, else_body = node[1]
            if not _liquid_condition(condition, env):
                out.append(_render_liquid_nodes(body, env))
            elif else_body is not None:
                out.append(_render_liquid_nodes(else_body, env))
        elif kind == "for":
            _, var, iterable, body = node
            items = _liquid_value(iterable, env)
            if not items:
                continue
            for index, item in enumerate(items):
                child = dict(env)
                child[var] = item
                child["forloop"] = {
                    "index0": index,
                    "index": index + 1,
                    "first": index == 0,
                    "last": index == len(items) - 1,
                }
                out.append(_render_liquid_nodes(body, child))
    return "".join(out)


def _render_liquid(template: str, env: dict) -> str:
    return _render_liquid_nodes(_parse_liquid(_liquid_tokens(template)), env)


def _docs_site_env() -> dict:
    config = (ROOT / "docs" / "_config.yml").read_text(encoding="utf-8")
    repo = re.search(r"^repo:\s*(\S+)", config, re.M)
    site_url = re.search(r"^site_url:\s*(\S+)", config, re.M)
    assert repo and site_url
    return {
        "site": {
            "repo": repo.group(1),
            "site_url": site_url.group(1),
            "data": {"live_frame": _load_json(ROOT / "docs" / "_data" / "live_frame.json")},
        },
        "include": {"id": "lanes"},
    }


def test_docs_include_renders_the_lanes_frame_html():
    page = (ROOT / "docs" / "LANES.md").read_text(encoding="utf-8")
    template = (ROOT / "docs" / "_includes" / "live-frame.html").read_text(
        encoding="utf-8"
    )
    assert '{% include live-frame.html id="lanes" %}' in page
    assert "site.data.live_frame.frames[include.id]" in template
    assert "var(--" in template, "the docs include must use docs theme tokens"
    env = _docs_site_env()
    html_out = _render_liquid(template, env)
    lanes = env["site"]["data"]["live_frame"]["frames"]["lanes"]

    assert "{{" not in html_out and "{%" not in html_out
    assert 'data-live-frame="lanes"' in html_out
    assert lanes["title"] in html_out
    assert f"scope {lanes['scope']}" in html_out
    assert "live-frame__chip--stable" in html_out
    assert "live-frame__chip--frontier" in html_out
    for column in lanes["columns"]:
        assert f"<th>{column}</th>" in html_out, column
    assert html_out.count("<tr data-status=") == len(lanes["rows"])
    assert html_out.count('data-status="stable"') == 1
    assert html_out.count('data-status="frontier"') == len(lanes["rows"]) - 1
    assert 'class="live-frame__stable"' in html_out
    for row in lanes["rows"]:
        for cell in row["cells"]:
            assert cell in html_out, cell
    assert html_out.count('<code>stable</code>') >= 1
    repo = env["site"]["repo"]
    assert f'href="{repo}/blob/main/labs/data/lane_default.json"' in html_out
    assert f'href="{repo}/blob/main/labs/data/lane_real_report.json"' in html_out
    assert f'href="{env["site"]["site_url"]}/data/live-frame.json"' in html_out

    empty = _render_liquid(template, {"site": env["site"], "include": {"id": "missing"}})
    assert "data-live-frame" not in empty


def test_root_and_labs_marker_blocks_match_the_frame():
    module = _module()
    payload = module.build_payload()
    rendered = module.render_marker_files(ROOT, payload)
    readme = ROOT / "README.md"
    labs_readme = ROOT / "labs" / "README.md"
    assert readme in rendered
    assert labs_readme in rendered
    assert rendered[readme] == readme.read_text(encoding="utf-8")
    assert rendered[labs_readme] == labs_readme.read_text(encoding="utf-8")
    assert "<!-- live-frame:" not in (ROOT / "labs" / "LAWS.md").read_text(
        encoding="utf-8"
    )

    lanes = payload["frames"]["lanes"]
    marker = "<!-- live-frame:lanes -->"
    readme_text = rendered[readme]
    labs_text = rendered[labs_readme]
    assert readme_text.count(marker) == 2
    assert labs_text.count(marker) == 2
    header = "| " + " | ".join(lanes["columns"]) + " |"
    for text in (readme_text, labs_text):
        assert lanes["title"] in text
        assert f"scope {lanes['scope']}" in text
        assert header in text
        for row in lanes["rows"]:
            assert "| " + " | ".join(row["cells"]) + " |" in text
    assert (
        "[labs/data/lane_default.json](labs/data/lane_default.json)" in readme_text
    )
    assert (
        "[labs/data/lane_real_report.json](labs/data/lane_real_report.json)"
        in readme_text
    )
    assert "[live-frame.json](web/public/data/live-frame.json)" in readme_text
    assert "[labs/data/lane_default.json](data/lane_default.json)" in labs_text
    assert (
        "[labs/data/lane_real_report.json](data/lane_real_report.json)" in labs_text
    )
    assert (
        "[live-frame.json](../web/public/data/live-frame.json)" in labs_text
    )


def test_marker_block_regenerates_and_check_detects_drift(tmp_path, monkeypatch):
    module, root = _temp_tree(tmp_path, monkeypatch)
    readme = root / "README.md"
    marker = "<!-- live-frame:lanes -->"
    readme.write_text(
        f"# Test\n\n{marker}\nstale value\n{marker}\n\nTail.\n", encoding="utf-8"
    )
    assert module.main(["--quiet"]) == 0
    payload = module.build_payload(root)
    lanes = payload["frames"]["lanes"]
    text = readme.read_text(encoding="utf-8")
    assert "stale value" not in text
    assert text.count(marker) == 2
    assert lanes["title"] in text
    assert f"scope {lanes['scope']}" in text
    for row in lanes["rows"]:
        assert "| " + " | ".join(row["cells"]) + " |" in text
    assert text.startswith("# Test\n\n")
    assert text.endswith("\n\nTail.\n")
    assert module.main(["--check", "--quiet"]) == 0

    # Manual edits inside the block fail the check until regeneration.
    readme.write_text(text.replace(lanes["scope"], "old scope"), encoding="utf-8")
    assert module.main(["--check", "--quiet"]) == 1
    assert module.main(["--quiet"]) == 0
    assert module.main(["--check", "--quiet"]) == 0

    # A receipt edit changes the rendered block and must force a regen too.
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report = _load_json(report_path)
    report["pareto"][0]["metrics"]["recall_at_10"] = 0.123
    report_path.write_text(json.dumps(report), encoding="utf-8")
    assert module.main(["--check", "--quiet"]) == 1
    assert module.main(["--quiet"]) == 0
    assert module.main(["--check", "--quiet"]) == 0
    assert "12.3%" in readme.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("content", "needle"),
    [
        ("# Test\n<!-- live-frame:lanes -->\n", "expected a start and end marker"),
        (
            "# Test\n<!-- live-frame:lanes-->\n<!-- live-frame:lanes-->\n",
            "malformed live-frame marker",
        ),
        (
            "# Test\n<!-- live-frame:missing -->\n<!-- live-frame:missing -->\n",
            "unknown frame",
        ),
    ],
)
def test_marker_mistakes_fail_closed(tmp_path, monkeypatch, content, needle):
    module, root = _temp_tree(tmp_path, monkeypatch)
    (root / "README.md").write_text(content, encoding="utf-8")
    with pytest.raises(module.FrameError, match=needle):
        module.render_marker_files(root, module.build_payload(root))
    assert module.main(["--quiet"]) == 1
