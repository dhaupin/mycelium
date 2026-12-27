"""Tests for the opt-in symbiont loop (no network)."""

from __future__ import annotations

import json

import pytest

from mycelium.lane_lab import build_profile
from mycelium.symbiont import (
    SymbiontConfig,
    SymbiontError,
    run_symbiont,
    symbiont_device,
)


class FakeClient:
    device_id = "symbiont-test"
    device_name = "symbiont-test"

    def __init__(self):
        self.pushed = []
        self.handshakes = 0

    def handshake(self):
        self.handshakes += 1
        return {"writeAuth": True}

    def pull(self, since=0, *, include_self=False):
        return {"records": [], "failures": [], "serverSeq": 0, "head": 0}

    def push(self, data):
        self.pushed.append(data)
        return {"seq": len(self.pushed)}


def _foray(tmp_path):
    data = {
        "schema": "mycelium-foray@1",
        "foray": "symbiont-test",
        "project": "mycelium-db",
        "corpus": {"profile": "fixed-64", "hash": build_profile("fixed-64")["hash"]},
        "pins": {"code": "test", "harness": "1"},
        "grid": {
            "kernel": ["e8"],
            "dim": [64],
            "base_bits": [6],
            "residual_bits": [5],
            "block": [0],
            "fit": ["per-block-center-scale"],
        },
    }
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(data))
    return path


def test_symbiont_claims_runs_verifies_and_publishes(tmp_path):
    out = tmp_path / "out"
    client = FakeClient()
    report = run_symbiont(
        SymbiontConfig(
            foray=_foray(tmp_path),
            out=out,
            share=100,
            max_units=1,
            idle_only=False,
            publish=True,
        ),
        client=client,
        once=True,
    )
    assert report["units"] == 1
    assert report["published"] == 1
    assert len(report["claimed"]) == 1
    assert client.handshakes == 1
    assert len(client.pushed) == 2  # claim, then receipt snapshot
    assert (out / "receipts").is_dir()


def test_symbiont_can_run_without_a_chain(tmp_path):
    out = tmp_path / "out"
    report = run_symbiont(
        SymbiontConfig(
            foray=_foray(tmp_path),
            out=out,
            share=100,
            max_units=1,
            idle_only=False,
            publish=False,
        ),
        once=True,
    )
    assert report["units"] == 1
    assert report["published"] == 0
    assert len(list((out / "receipts").glob("*.json"))) == 1


def test_package_exports_the_symbiont_api():
    import mycelium

    for name in (
        "ForageError",
        "run_foray",
        "verify_foray",
        "SymbiontConfig",
        "run_symbiont",
        "official_pools",
        "resolve_pools",
    ):
        assert name in mycelium.__all__
        assert hasattr(mycelium, name)


def test_symbiont_identity_is_not_the_primary_device():
    assert symbiont_device("laptop") != "laptop"
    assert symbiont_device("laptop") == symbiont_device("laptop")


@pytest.mark.parametrize("share", [0, 101])
def test_share_must_be_a_percentage(tmp_path, share):
    with pytest.raises(SymbiontError):
        SymbiontConfig(foray=_foray(tmp_path), out=tmp_path / "out", share=share)


def test_once_does_not_run_when_the_host_is_busy(tmp_path, monkeypatch):
    import mycelium.symbiont as symbiont

    monkeypatch.setattr(symbiont, "idle_capacity", lambda: 0.0)
    report = run_symbiont(
        SymbiontConfig(
            foray=_foray(tmp_path),
            out=tmp_path / "out",
            share=100,
            max_units=1,
            idle_only=True,
            publish=False,
        ),
        once=True,
    )
    assert report["units"] == 0
    assert report["stopped"] == "not_idle"
