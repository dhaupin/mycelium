"""Tests for the local forager."""

from __future__ import annotations

import copy
import json

import pytest

from mycelium import cli, forage

FORAY = {
    "schema": "mycelium-foray@1",
    "foray": "test-foray",
    "project": "mycelium-db",
    "corpus": {
        "profile": "fixed-64",
        "hash": "b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1",
    },
    "pins": {"code": "fa5e7dc7", "code_version": "0.4.0", "harness": "1"},
    "grid": {
        "kernel": ["e8"],
        "dim": [64],
        "base_bits": [6],
        "residual_bits": [5, 6],
        "block": [0],
        "fit": ["per-block-center-scale"],
    },
    "verify": {"replicas": 2},
}


def _foray(tmp_path, **overrides):
    data = copy.deepcopy(FORAY)
    data.update(overrides)
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(data))
    return path


def test_forage_run_writes_receipts_and_verifies(tmp_path):
    out = tmp_path / "out"
    summary = forage.run_foray(_foray(tmp_path), out)
    assert summary["units"] == 2
    assert len(list((out / "receipts").glob("*.json"))) == 2
    report = forage.verify_foray(out)
    assert report["valid"], report["errors"]
    assert report["checked"] == 2


def test_forage_verify_rejects_a_tampered_receipt(tmp_path):
    out = tmp_path / "out"
    forage.run_foray(_foray(tmp_path), out, max_units=1)
    path = next((out / "receipts").glob("*.json"))
    receipt = json.loads(path.read_text())
    receipt["metrics"]["bytes_per_code"] += 1
    path.write_text(json.dumps(receipt))
    report = forage.verify_foray(out)
    assert report["valid"] is False
    assert any("bytes_per_code" in error or "hash" in error for error in report["errors"])


def test_forage_refuses_a_wrong_corpus_hash(tmp_path):
    bad = _foray(
        tmp_path, corpus={"profile": "fixed-64", "hash": "00" * 32}
    )
    with pytest.raises(forage.ForageError):
        forage.run_foray(bad, tmp_path / "out")


def test_forage_cli_run_and_verify(tmp_path):
    out = tmp_path / "out"
    args = cli.build_parser().parse_args(
        ["forage", "run", str(_foray(tmp_path)), "--out", str(out), "--max-units", "1"]
    )
    result = args.handler(args)
    assert result["written"] == 1
    args = cli.build_parser().parse_args(["forage", "verify", str(out)])
    result = args.handler(args)
    assert result["valid"] is True
