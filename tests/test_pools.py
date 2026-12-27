"""Official pool catalog and catch-all symbiont selection."""

from __future__ import annotations

import pytest

from mycelium.forage import ForageError, verify_foray
from mycelium.pools import (
    default_pool,
    official_pools,
    pool_summary,
    resolve_pools,
)
from mycelium.symbiont import SymbiontConfig, run_symbiont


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
