"""Tests for the one-command codec pilot readiness gate."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCAFFOLD = ROOT / "scripts/codec_scaffold.py"
PILOT = ROOT / "scripts/check_codec_pilot.py"
NODE = shutil.which("node")
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import check_codec_pilot as pilot_gate  # noqa: E402


def _run_python(script: Path, *args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )


def _scaffold(tmp_path: Path, *, codec_id: str = "demo-lattice", dim: int = 8) -> Path:
    out = tmp_path / "pkg"
    completed = _run_python(
        SCAFFOLD,
        "--codec-id",
        codec_id,
        "--dim-multiple",
        str(dim),
        "--out",
        str(out),
    )
    assert completed.returncode == 0, completed.stderr
    return out


def _gate(out: Path, *extra: str) -> tuple[subprocess.CompletedProcess, dict]:
    completed = _run_python(PILOT, "--package", str(out), "--skip-docs", "--json", *extra)
    try:
        report = json.loads(completed.stdout)
    except Exception:
        report = {}
    return completed, report


def _check(report: dict, name: str) -> dict:
    return next(item for item in report["checks"] if item["name"] == name)


def test_pilot_gate_passes_scaffold_end_to_end(tmp_path):
    from mycelium.store import codec_registry

    before = set(codec_registry.ENTRIES)
    out = _scaffold(tmp_path)
    completed, report = _gate(out)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert report["schema"] == "mycelium-codec-pilot@1"
    assert report["ok"] is True
    assert report["codec_id"] == "demo-lattice"
    assert report["registry_status"] == "unregistered"
    names = [item["name"] for item in report["checks"]]
    assert names == [
        "package_files",
        "python_import",
        "python_contract",
        "starter_tests",
        "golden_fixture",
        "fail_closed",
        "node_parity",
        "registry",
        "docs",
    ]
    for item in report["checks"]:
        assert item["ok"] is True, item
    assert _check(report, "golden_fixture")["cases"] == 2
    assert _check(report, "fail_closed")["checks"] > 0
    assert _check(report, "starter_tests")["exit_code"] == 0
    assert "skipped" not in _check(report, "starter_tests")["output_tail"]
    if NODE:
        assert _check(report, "node_parity")["passed"] > 0
    else:
        assert _check(report, "node_parity")["ok"] is False
    assert _check(report, "docs")["repo_docs"] == "skipped"
    assert set(codec_registry.ENTRIES) == before

    human = _run_python(PILOT, "--package", str(out), "--skip-docs")
    assert human.returncode == 0, human.stdout + human.stderr
    assert "PASS codec pilot gate" in human.stdout


@pytest.mark.parametrize("dim", [1, 4, 8])
def test_pilot_gate_supports_dimension_multiples(tmp_path, dim):
    out = _scaffold(tmp_path, codec_id=f"demo-lattice-{dim}", dim=dim)
    completed, report = _gate(out)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert report["ok"] is True
    assert _check(report, "golden_fixture")["ok"] is True


def test_pilot_gate_runs_repo_docs_check_and_package_readme_check(tmp_path):
    out = _scaffold(tmp_path)
    passing = tmp_path / "docs_pass.py"
    passing.write_text("print('docs ok')\n", encoding="utf-8")
    report = pilot_gate.run_gate(out, skip_docs=False, docs_script=passing)
    assert report["ok"] is True, report["errors"]
    docs = _check(report, "docs")
    assert docs["ok"] is True
    assert docs["repo_docs"] == "passed"
    assert docs["package_readme"] is True

    failing = tmp_path / "docs_fail.py"
    failing.write_text("import sys\nprint('missing link: labs/TASKS.md')\nsys.exit(1)\n", encoding="utf-8")
    failed_report = pilot_gate.run_gate(out, skip_docs=False, docs_script=failing)
    assert failed_report["ok"] is False
    failed_docs = _check(failed_report, "docs")
    assert failed_docs["ok"] is False
    assert failed_docs["repo_docs"] == "failed"
    assert "repository docs check failed" in failed_docs["detail"]

    readme = out / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8").replace("golden.json", "fixture.dat"), encoding="utf-8")
    readme_report = pilot_gate.run_gate(out, skip_docs=True)
    assert readme_report["ok"] is False
    assert _check(readme_report, "docs")["ok"] is False
    assert "package README is missing" in _check(readme_report, "docs")["detail"]


def test_pilot_gate_rejects_tampered_golden_fixture(tmp_path):
    out = _scaffold(tmp_path)
    golden_path = out / "golden.json"
    original = json.loads(golden_path.read_text(encoding="utf-8"))

    tampered_code = json.loads(json.dumps(original))
    code_hex = tampered_code["cases"][0]["codes_hex"][0]
    replacement = "0" if code_hex[0] != "0" else "1"
    tampered_code["cases"][0]["codes_hex"][0] = replacement + code_hex[1:]
    golden_path.write_text(json.dumps(tampered_code), encoding="utf-8")
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert report["ok"] is False
    assert _check(report, "golden_fixture")["ok"] is False
    assert "encode 0 bytes differ" in _check(report, "golden_fixture")["detail"]
    if NODE:
        assert _check(report, "node_parity")["ok"] is False

    tampered_decoded = json.loads(json.dumps(original))
    raw = bytearray.fromhex(tampered_decoded["cases"][0]["decoded_hex"][0])
    first = int.from_bytes(raw[:4], "little", signed=True)
    raw[:4] = (first + 0x10000000).to_bytes(4, "little", signed=True)
    tampered_decoded["cases"][0]["decoded_hex"][0] = raw.hex()
    golden_path.write_text(json.dumps(tampered_decoded), encoding="utf-8")
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert report["ok"] is False
    assert _check(report, "golden_fixture")["ok"] is False
    assert "decode 0 coordinate 0 mismatch" in _check(report, "golden_fixture")["detail"]

    tampered_manifest = json.loads(json.dumps(original))
    tampered_manifest["cases"][0]["manifest"]["scale"][0] = 0.0
    golden_path.write_text(json.dumps(tampered_manifest), encoding="utf-8")
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert _check(report, "golden_fixture")["ok"] is False
    assert "scale must be positive" in _check(report, "golden_fixture")["detail"]


@pytest.mark.skipif(NODE is None, reason="node is required for Node parity checks")
def test_pilot_gate_rejects_broken_node_adapter(tmp_path):
    out = _scaffold(tmp_path)
    adapter = out / "node_adapter.mjs"
    source = adapter.read_text(encoding="utf-8")
    broken = source.replace(
        "export function encode(codec, vector) {\n",
        "export function encode(codec, vector) {\n  return new Uint8Array(codec.dim);\n",
        1,
    )
    assert broken != source
    adapter.write_text(broken, encoding="utf-8")
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert report["ok"] is False
    assert _check(report, "node_parity")["ok"] is False
    assert "encode" in _check(report, "node_parity")["detail"]

    syntax = source.replace("export function encode(", "export function encode((", 1)
    adapter.write_text(syntax, encoding="utf-8")
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert _check(report, "node_parity")["ok"] is False
    assert "cannot import" in _check(report, "node_parity")["detail"]


def test_pilot_gate_rejects_missing_files_and_broken_python_codec(tmp_path):
    out = _scaffold(tmp_path)
    (out / "golden.json").unlink()
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert report["ok"] is False
    assert _check(report, "package_files")["ok"] is False
    assert "missing required file: golden.json" in _check(report, "package_files")["detail"]

    out = _scaffold(tmp_path / "second", codec_id="demo-lattice-2")
    codec_path = out / "python_codec.py"
    source = codec_path.read_text(encoding="utf-8")
    broken = source.replace(
        'if not np.isfinite(array).all():\n            raise ValueError("codec input must be finite")',
        'if False:\n            raise ValueError("codec input must be finite")',
        1,
    )
    assert broken != source
    codec_path.write_text(broken, encoding="utf-8")
    completed, report = _gate(out)
    assert completed.returncode != 0
    assert report["ok"] is False
    assert _check(report, "fail_closed")["ok"] is False
    assert "encode accepted NaN" in _check(report, "fail_closed")["detail"]
    assert _check(report, "starter_tests")["ok"] is False


def test_pilot_gate_require_registered_fails_for_unregistered_scaffold(tmp_path):
    out = _scaffold(tmp_path)
    completed, report = _gate(out, "--require-registered")
    assert completed.returncode != 0
    assert report["ok"] is False
    assert report["registry_status"] == "unregistered"
    assert _check(report, "registry")["ok"] is False
    assert "not registered" in _check(report, "registry")["detail"]


def test_registry_check_accepts_matching_codec_and_rejects_mismatch(tmp_path, monkeypatch):
    from mycelium.store.codec_registry import CodecEntry

    out = _scaffold(tmp_path)
    _module, codec_cls, codec_id, dim_multiple = pilot_gate._load_package_codec(out)
    golden_file = out / "golden.json"

    matching = CodecEntry(
        codec_id,
        lambda dim, base_bits, residual_bits: codec_cls(dim, base_bits, residual_bits),
        "pilot",
    )
    monkeypatch.setattr("mycelium.store.codec_registry.resolve", lambda name: matching)
    check, status = pilot_gate._registry_check(
        codec_id, codec_cls, dim_multiple, golden_file, require_registered=True
    )
    assert check["ok"] is True, check
    assert status == "pilot"
    assert check["registered"] is True

    class WrongCodec(codec_cls):
        def encode(self, vector):
            return bytes([0]) * self.nbytes

    mismatched = CodecEntry(
        codec_id,
        lambda dim, base_bits, residual_bits: WrongCodec(dim, base_bits, residual_bits),
        "pilot",
    )
    monkeypatch.setattr("mycelium.store.codec_registry.resolve", lambda name: mismatched)
    bad_check, _ = pilot_gate._registry_check(
        codec_id, codec_cls, dim_multiple, golden_file, require_registered=True
    )
    assert bad_check["ok"] is False
    assert "registered codec encode" in bad_check["detail"]

    deprecated = CodecEntry(
        codec_id,
        lambda dim, base_bits, residual_bits: codec_cls(dim, base_bits, residual_bits),
        "deprecated",
    )
    monkeypatch.setattr("mycelium.store.codec_registry.resolve", lambda name: deprecated)
    dep_check, _ = pilot_gate._registry_check(
        codec_id, codec_cls, dim_multiple, golden_file, require_registered=True
    )
    assert dep_check["ok"] is False
    assert "unsupported status" in dep_check["detail"]


@pytest.mark.skipif(NODE is None, reason="node is required for the repository parity check")
def test_pilot_gate_repo_flag_runs_registered_parity_gate(tmp_path):
    out = _scaffold(tmp_path)
    completed, report = _gate(out, "--repo")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert report["ok"] is True
    repo = _check(report, "repo_parity")
    assert repo["ok"] is True
    assert repo["cases"] > 0
