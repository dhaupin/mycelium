"""Tests for the working codec scaffold and the registered-codec parity gate."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCAFFOLD = ROOT / "scripts/codec_scaffold.py"
PARITY = ROOT / "scripts/check_codec_parity.py"
NODE = shutil.which("node")
GENERATED = {
    "python_codec.py",
    "test_codec_starter.py",
    "node_adapter.mjs",
    "golden.json",
    "README.md",
}


def _run_python(script: Path, *args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )


def _scaffold(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    out = tmp_path / "codec-pkg"
    return _run_python(
        SCAFFOLD,
        "--codec-id",
        "demo-lattice",
        "--dim-multiple",
        "8",
        "--out",
        str(out),
        *extra,
    )


def test_scaffold_writes_working_package_only_under_out(tmp_path):
    before = {path.relative_to(tmp_path) for path in tmp_path.rglob("*")}
    completed = _scaffold(tmp_path)
    assert completed.returncode == 0, completed.stderr
    out = tmp_path / "codec-pkg"
    assert {path.name for path in out.iterdir()} == GENERATED
    after = {path.relative_to(tmp_path) for path in tmp_path.rglob("*")}
    assert all(part == "codec-pkg" for part in {path.parts[0] for path in after - before})

    codec_source = (out / "python_codec.py").read_text(encoding="utf-8")
    for needle in (
        'CODEC_ID = "demo-lattice"',
        "DIM_MULTIPLE = 8",
        "class DemoLatticeCodec",
        "def fit(self, vectors)",
        "def fit_arrays(self)",
        "def load_fit(self, meta",
        "def describe(self)",
        "def encode(self, vector)",
        "def decode(self, code",
        "def encode_batch(self, vectors)",
        "def decode_batch(self, codes)",
        "def compression_ratio",
        "np.isfinite",
    ):
        assert needle in codec_source, needle
    assert "NotImplementedError" not in codec_source
    assert "TODO" not in codec_source

    starter_test = (out / "test_codec_starter.py").read_text(encoding="utf-8")
    assert "DemoLatticeCodec" in starter_test
    assert "test_codec_contract" in starter_test
    assert "golden.json" in starter_test
    assert "pytest.mark.skip" not in starter_test

    golden = json.loads((out / "golden.json").read_text(encoding="utf-8"))
    assert golden["schema"] == "mycelium-codec-golden@1"
    assert golden["codec_id"] == "demo-lattice"
    assert len(golden["cases"]) == 2
    for case in golden["cases"]:
        assert case["manifest"]["codec"] == "demo-lattice"
        assert set(case) >= {
            "name",
            "manifest",
            "fit_vectors",
            "vectors",
            "codes_hex",
            "decoded_hex",
        }
        dim = case["manifest"]["dim"]
        assert dim % 8 == 0
        assert case["manifest"]["code_nbytes"] == dim
        assert len(case["manifest"]["center"]) == dim
        assert len(case["manifest"]["scale"]) == dim
        assert len(case["vectors"]) == len(case["codes_hex"]) == len(case["decoded_hex"])
        assert all(len(code_hex) == dim * 2 for code_hex in case["codes_hex"])
        assert all(len(decoded_hex) == dim * 8 for decoded_hex in case["decoded_hex"])

    readme = (out / "README.md").read_text(encoding="utf-8")
    for needle in (
        "scripts/check_codec_pilot.py",
        "scripts/check_codec_parity.py",
        "Never change the default lane directly",
        "shared/codec-core.js",
        "golden.json",
        "register",
    ):
        assert needle in readme, needle

    node_check = subprocess.run(
        [NODE or "node", "--check", str(out / "node_adapter.mjs")],
        text=True,
        capture_output=True,
        check=False,
    ) if NODE else None
    if node_check is not None:
        assert node_check.returncode == 0, node_check.stderr

    compile_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "py_compile",
            str(out / "python_codec.py"),
            str(out / "test_codec_starter.py"),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert compile_result.returncode == 0, compile_result.stderr


def test_scaffold_starter_tests_pass_immediately(tmp_path):
    completed = _scaffold(tmp_path, "--name", "MyDemoCodec")
    assert completed.returncode == 0, completed.stderr
    out = tmp_path / "codec-pkg"
    assert "class MyDemoCodec" in (out / "python_codec.py").read_text(encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test_codec_starter.py"],
        cwd=out,
        text=True,
        capture_output=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "skipped" not in run.stdout
    assert "passed" in run.stdout


def test_scaffold_refuses_existing_out_unless_forced_and_rejects_bad_inputs(tmp_path):
    out = tmp_path / "codec-pkg"
    out.mkdir()
    sentinel = out / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    refused = _scaffold(tmp_path)
    assert refused.returncode != 0
    assert "already exists" in refused.stderr
    assert not (out / "python_codec.py").exists()
    assert sentinel.read_text(encoding="utf-8") == "keep"

    forced = _scaffold(tmp_path, "--force")
    assert forced.returncode == 0, forced.stderr
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert {path.name for path in out.iterdir()} == GENERATED | {"keep.txt"}

    for args in (
        ["--codec-id", "Bad_ID", "--out", str(tmp_path / "bad")],
        ["--codec-id", "good-id", "--dim-multiple", "0", "--out", str(tmp_path / "zero")],
        ["--codec-id", "good-id", "--name", "not a class", "--out", str(tmp_path / "name")],
    ):
        bad = _run_python(SCAFFOLD, *args)
        assert bad.returncode != 0, args
    assert not (tmp_path / "bad").exists()
    assert not (tmp_path / "zero").exists()
    assert not (tmp_path / "name").exists()


@pytest.mark.skipif(NODE is None, reason="node is required for the parity gate")
def test_parity_gate_passes_all_committed_fixtures_and_reports_json():
    completed = _run_python(PARITY, "--all", "--json")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["schema"] == "mycelium-codec-parity@1"
    assert report["cases"] > 0
    assert report["failed"] == 0
    assert report["passed"] > 0
    assert report["python"]["failed"] == 0
    assert report["node"]["failed"] == 0
    names = {Path(item["path"]).name for item in report["fixtures"]}
    assert names == {
        "packed_e8.json",
        "packed_e8_base.json",
        "packed_residual_e8_e8.json",
        "packed_residual_e8_hp.json",
        "scalar_int8.json",
    }
    assert len(report["results"]) == len(names)
    for item in report["results"]:
        assert item["failed"] == 0
        assert "node" in item
        assert item["node"]["failed"] == 0

    single = _run_python(
        PARITY,
        "--fixture",
        str(ROOT / "labs/data/codec_golden/scalar_int8.json"),
        "--json",
    )
    assert single.returncode == 0, single.stdout + single.stderr
    one = json.loads(single.stdout)
    assert one["cases"] == 2
    assert one["failed"] == 0

    human = _run_python(PARITY, "--fixture", str(ROOT / "labs/data/codec_golden/scalar_int8.json"))
    assert human.returncode == 0, human.stdout + human.stderr
    assert "PASS py" in human.stdout
    assert "PASS node" in human.stdout


@pytest.mark.skipif(NODE is None, reason="node is required for the parity gate")
def test_parity_gate_catches_tampered_code_and_decoded_bytes(tmp_path):
    original = json.loads(
        (ROOT / "labs/data/codec_golden/scalar_int8.json").read_text(encoding="utf-8")
    )

    tampered_code = json.loads(json.dumps(original))
    code_hex = tampered_code["cases"][0]["codes_hex"][0]
    replacement = "0" if code_hex[0] != "0" else "1"
    tampered_code["cases"][0]["codes_hex"][0] = replacement + code_hex[1:]
    code_path = tmp_path / "tampered_code.json"
    code_path.write_text(json.dumps(tampered_code), encoding="utf-8")
    code_run = _run_python(PARITY, "--fixture", str(code_path), "--json")
    assert code_run.returncode != 0
    code_report = json.loads(code_run.stdout)
    assert code_report["failed"] > 0
    assert code_report["python"]["failed"] > 0
    assert code_report["node"]["failed"] > 0
    assert "encode" in code_run.stdout
    assert code_report["results"][0]["cases"] == 2
    case_result = code_report["results"][0]["results"][0]
    assert case_result["case"] == original["cases"][0]["name"]
    assert any(
        check["kind"] == "encode" and not check["ok"]
        for check in case_result["checks"]
    )

    tampered_decoded = json.loads(json.dumps(original))
    decoded_hex = tampered_decoded["cases"][0]["decoded_hex"][0]
    raw = bytearray.fromhex(decoded_hex)
    first = int.from_bytes(raw[:4], "little", signed=True)
    raw[:4] = (first + 0x10000000).to_bytes(4, "little", signed=True)
    tampered_decoded["cases"][0]["decoded_hex"][0] = raw.hex()
    decoded_path = tmp_path / "tampered_decoded.json"
    decoded_path.write_text(json.dumps(tampered_decoded), encoding="utf-8")
    decoded_run = _run_python(PARITY, "--fixture", str(decoded_path), "--json")
    assert decoded_run.returncode != 0
    decoded_report = json.loads(decoded_run.stdout)
    assert decoded_report["failed"] > 0
    assert decoded_report["python"]["failed"] > 0
    assert decoded_report["node"]["failed"] > 0
    assert "coordinate 0" in decoded_run.stdout


def test_parity_gate_rejects_unregistered_scaffold_and_unknown_codec(tmp_path):
    scaffolded = _run_python(
        SCAFFOLD,
        "--codec-id",
        "demo-lattice",
        "--out",
        str(tmp_path / "pkg"),
    )
    assert scaffolded.returncode == 0, scaffolded.stderr
    scaffold_run = _run_python(
        PARITY, "--fixture", str(tmp_path / "pkg/golden.json"), "--json"
    )
    assert scaffold_run.returncode != 0
    assert "unknown mycelium codec" in scaffold_run.stdout
    if NODE:
        assert "no Node adapter registered" in scaffold_run.stdout

    unknown = {
        "schema": "mycelium-codec-golden@1",
        "generator": "test",
        "cases": [
            {
                "name": "unknown_case",
                "manifest": {"codec": "not-registered", "dim": 8, "code_nbytes": 8},
                "vectors": [[0.0] * 8],
                "codes_hex": ["00" * 8],
                "decoded_hex": ["00" * 32],
            }
        ],
    }
    path = tmp_path / "unknown.json"
    path.write_text(json.dumps(unknown), encoding="utf-8")
    unknown_run = _run_python(PARITY, "--fixture", str(path), "--json")
    assert unknown_run.returncode != 0
    report = json.loads(unknown_run.stdout)
    assert report["failed"] > 0
    assert "unknown mycelium codec" in unknown_run.stdout
    if NODE:
        assert "no Node adapter registered" in unknown_run.stdout
