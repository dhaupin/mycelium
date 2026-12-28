"""Official pool catalog and catch-all symbiont selection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mycelium.forage import ForageError, verify_foray
from mycelium.pools import (
    default_pool,
    official_pools,
    pool_summary,
    resolve_pools,
)
from mycelium.symbiont import SymbiontConfig, run_symbiont
from mycelium.views import device_view, pool_progress, work_summary


def test_catalog_is_data_only_and_valid():
    catalog = official_pools()
    assert len(catalog) == 4
    assert default_pool() == "*"
    assert {row["id"] for row in pool_summary()} == {
        "e8-64",
        "d4-64",
        "e8-128",
        "d4-128",
    }
    assert all(pool["foray"]["project"] == "mycelium-db" for pool in catalog)


def test_star_combines_every_official_pool():
    assert [pool["id"] for pool in resolve_pools("*")] == [
        pool["id"] for pool in official_pools()
    ]
    assert [pool["id"] for pool in resolve_pools("e8-64,d4-128")] == [
        "e8-64",
        "d4-128",
    ]


def test_unknown_pool_fails_closed():
    with pytest.raises(ForageError, match="unknown pool"):
        resolve_pools("not-a-pool")


def test_default_pool_runs_locally_and_verifies(tmp_path):
    out = tmp_path / "haul"
    report = run_symbiont(
        SymbiontConfig(out=out, max_units=1, idle_only=False),
        once=True,
    )
    assert report["pool"] == "*"
    assert report["units"] == 1
    assert len(report["forays"]) == 4
    assert report["published"] == 0
    assert (out / "forays" / "mycelium-official-e8-64" / "receipts").is_dir()
    verified = verify_foray(out)
    assert verified["valid"] is True
    assert verified["checked"] == 1


def test_cli_lists_the_same_catalog():
    from mycelium import cli

    args = cli.build_parser().parse_args(["forage", "pools"])
    data = args.handler(args)
    assert data["default"] == "*"
    assert data["units"] == 8
    assert [row["id"] for row in data["pools"]] == [
        "e8-64",
        "d4-64",
        "e8-128",
        "d4-128",
    ]


def test_local_views_report_work_and_pool_progress(tmp_path):
    out = tmp_path / "haul"
    run_symbiont(
        SymbiontConfig(out=out, max_units=1, idle_only=False),
        once=True,
    )
    work = work_summary(out)
    assert work["receipts"] == 1
    assert work["signed"] == 0
    assert work["forays"][0]["pool"] == "e8-64"
    assert work["rows"][0]["lane_id"].startswith("e8.v1.d64")

    progress = pool_progress(out)
    assert progress["units"] == 8
    assert progress["done"] == 1
    assert progress["pools"][0]["id"] == "e8-64"
    assert progress["pools"][0]["done"] == 1


def test_device_view_marks_this_device_and_counts_work():
    state = {
        "devices": {
            "a": {"name": "alpha", "lastSeen": "2026-01-01T00:00:00Z", "currentShard": "s1"},
            "b": {"name": "beta", "lastSeen": "2026-01-01T00:01:00Z"},
        },
        "claims": {"s1": {"device": "a"}},
        "receipts": {"h1": {"device": "a"}, "h2": {"device": "a"}},
    }
    view = device_view(state, "a")
    assert view["roster"] == 2
    alpha = view["devices"][0]
    assert alpha["id"] == "a"
    assert alpha["this"] is True
    assert alpha["claims"] == 1
    assert alpha["receipts"] == 2
    assert view["devices"][1]["this"] is False


def test_device_view_reads_the_current_shard_from_a_live_claim():
    state = {
        "devices": {
            "a": {"name": "alpha", "lastSeen": "2026-01-01T00:00:00Z"},
            "b": {
                "name": "beta",
                "lastSeen": "2026-01-01T00:01:00Z",
                "currentShard": "s-record",
            },
        },
        "claims": {
            "s-old": {
                "shard": "s-old",
                "device": "a",
                "issued": "2026-01-01T00:00:00+00:00",
                "expires": "2026-01-01T00:15:00+00:00",
            },
            "s-new": {
                "shard": "s-new",
                "device": "a",
                "issued": "2026-01-01T00:10:00+00:00",
                "expires": "2026-01-01T00:25:00+00:00",
            },
            "s-other": {
                "shard": "s-other",
                "device": "b",
                "issued": "2026-01-01T00:02:00+00:00",
                "expires": "2026-01-01T00:17:00+00:00",
            },
        },
        "receipts": {},
    }
    view = device_view(state, "a", now="2026-01-01T00:05:00+00:00")
    by_id = {row["id"]: row for row in view["devices"]}
    assert by_id["a"]["currentShard"] == "s-new"
    # A currentShard recorded on the device record still wins over claims.
    assert by_id["b"]["currentShard"] == "s-record"


def test_device_view_drops_an_expired_claim():
    state = {
        "devices": {"a": {"name": "alpha", "lastSeen": "2026-01-01T00:00:00Z"}},
        "claims": {
            "s-old": {
                "shard": "s-old",
                "device": "a",
                "issued": "2026-01-01T00:00:00+00:00",
                "expires": "2026-01-01T00:15:00+00:00",
            }
        },
        "receipts": {},
    }
    view = device_view(state, "a", now="2026-01-01T00:16:00+00:00")
    assert view["devices"][0]["currentShard"] is None


def test_cli_exposes_the_view_commands():
    from mycelium import cli

    args = cli.build_parser().parse_args(["forage", "work"])
    assert args.dir == "haul"
    args = cli.build_parser().parse_args(["forage", "pools", "--dir", "haul"])
    assert args.dir == "haul"
    args = cli.build_parser().parse_args(["forage", "devices", "--device", "me"])
    assert args.device == "me"


def test_site_pool_data_matches_the_catalog():
    root = Path(__file__).resolve().parents[1]
    served = json.loads((root / "web" / "public" / "data" / "pools.json").read_text())
    catalog = json.loads(
        (root / "mycelium" / "data" / "pools" / "official.json").read_text()
    )
    assert served == catalog
