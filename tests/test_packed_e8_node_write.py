"""Packed-e8 Node write parity: committed fixtures and receipt.

The fixtures are Python exports; ``node/`` holds the Node-mutated results.
Python re-reads the Node files here, so a plain ``pytest`` run proves the
reverse direction without needing Node on the machine.
"""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "labs/data/packed_e8_node"
RECEIPT = ROOT / "labs/data/packed_e8_node_write_receipt.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _codes_sha256(codes) -> str:
    return hashlib.sha256(b"".join(bytes(code) for code in codes)).hexdigest()


def _decoded_hex(snapshot) -> str:
    return snapshot.vectors.astype("<f4").tobytes().hex()


@pytest.fixture(scope="module")
def fixture() -> dict:
    return _load(DIRECTORY / "fixture.json")


def test_fixture_covers_dimensions_and_bits(fixture):
    assert fixture["schema"] == "mycelium-packed-e8-node-fixture@1"
    assert {(case["dim"], case["bits"]) for case in fixture["cases"]} == {
        (24, 6),
        (24, 7),
        (64, 6),
        (64, 7),
        (72, 6),
        (72, 7),
    }


def test_python_exports_match_fixture(fixture):
    for case in fixture["cases"]:
        snapshot = load_portable(DIRECTORY / case["file"], apply_delta=False)
        assert snapshot.codec.codec_id == "packed-e8"
        assert snapshot.count == case["count"]
        assert snapshot.code_nbytes == case["code_nbytes"]
        assert int(snapshot.manifest["n_blocks"]) == case["n_blocks"]
        assert snapshot.keys() == case["keys"]
        assert snapshot.payloads == case["payloads"]
        assert _codes_sha256(snapshot.codes) == case["codes_sha256"]
        assert _decoded_hex(snapshot) == case["decoded_hex"]


def test_python_reads_node_written_packed_e8(fixture):
    for case in fixture["cases"]:
        path = DIRECTORY / "node" / case["file"]
        assert path.exists(), f"missing Node-written snapshot: {path}"
        snapshot = load_portable(path, apply_delta=False)
        after = case["after"]
        assert snapshot.codec.codec_id == "packed-e8"
        assert snapshot.code_nbytes == case["code_nbytes"]
        assert snapshot.count == after["count"]
        assert snapshot.keys() == after["keys"]
        assert snapshot.payloads == after["payloads"]
        assert _codes_sha256(snapshot.codes) == after["codes_sha256"]
        assert _decoded_hex(snapshot) == after["decoded_hex"]


def test_receipt_is_green_and_matches_fixture(fixture):
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-packed-e8-node-write-receipt@1"
    assert receipt["passed"] is True
    assert all(receipt["checks"].values())
    assert [case["case"] for case in receipt["cases"]] == [
        case["name"] for case in fixture["cases"]
    ]
    for record, case in zip(receipt["cases"], fixture["cases"]):
        assert record["codec"] == "packed-e8"
        assert record["code_nbytes"] == case["code_nbytes"]
        assert record["count"] == case["after"]["count"]
        assert record["codes_sha256"] == case["after"]["codes_sha256"]
        assert record["node_inspect"]["codec"] == "packed-e8"
        assert record["node_inspect"]["checksum"] == "sha256"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to reproduce")
def test_receipt_reproduces(tmp_path):
    output = tmp_path / "fixture"
    receipt = tmp_path / "receipt.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.packed_e8_node_write",
            "--output",
            str(output),
            "--receipt",
            str(receipt),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert _load(output / "fixture.json") == _load(DIRECTORY / "fixture.json")
    assert _load(receipt) == _load(RECEIPT)
