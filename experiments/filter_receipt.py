"""T56 receipt: the same payload filter through API, Python CLI, and Node CLI."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/filter_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
SHARDED_FIXTURE = ROOT / "labs/data/succession_node"
DIM = 64
COUNT = 128
K = 5
WHERE = {"$and": [{"bucket": 1}, {"i": {"$gte": 10}}]}


def _vectors() -> np.ndarray:
    rows = np.arange(COUNT, dtype=float)[:, None]
    columns = np.arange(DIM, dtype=float)[None, :]
    return (rows * 0.013 + columns * 0.007).astype(float)


def _payloads() -> list[dict]:
    return [
        {"bucket": index % 4, "i": index, "source": "even" if index % 2 == 0 else "odd"}
        for index in range(COUNT)
    ]


def _run_json(command: list[str], cwd: Path) -> dict:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(command)}\n"
            f"stdout={proc.stdout}\nstderr={proc.stderr}"
        )
    return json.loads(proc.stdout)


def build(output: Path) -> dict:
    from mycelium import MyceliumDB

    vectors = _vectors()
    payloads = _payloads()
    with tempfile.TemporaryDirectory(prefix="mycelium-filter-receipt-") as temporary:
        directory = Path(temporary)
        database = directory / "db.npz"
        portable = directory / "db.mycs"
        with MyceliumDB.open(database, dim=DIM, auto_flush=False) as db:
            db.put_many([f"k{index:03d}" for index in range(COUNT)], vectors, payloads)
            api_hits = db.search(vectors[0], k=K, where=WHERE)
            unfiltered = db.search(vectors[0], k=K)
            db.export_portable(portable)

        cli = _run_json(
            [
                sys.executable,
                "-m",
                "mycelium",
                "search",
                str(database),
                "--vector",
                json.dumps(vectors[0].tolist()),
                "-k",
                str(K),
                "--where",
                json.dumps(WHERE),
                "--json",
            ],
            directory,
        )
        node = _run_json(
            [
                "node",
                str(NODE_CLI),
                "search",
                str(portable),
                "--vector",
                json.dumps(vectors[0].tolist()),
                "--k",
                str(K),
                "--where",
                json.dumps(WHERE),
                "--json",
            ],
            directory,
        )

        fixture = json.loads((SHARDED_FIXTURE / "fixture.json").read_text(encoding="utf-8"))
        shard_query = fixture["queries"][0]["vector"]
        node_sharded = _run_json(
            [
                "node",
                str(NODE_CLI),
                "search",
                str(SHARDED_FIXTURE / "shards"),
                "--vector",
                json.dumps(shard_query),
                "--k",
                str(K),
                "--where",
                json.dumps({"bucket": 2}),
                "--json",
            ],
            directory,
        )

    api_keys = [hit.key for hit in api_hits]
    cli_keys = [hit["key"] for hit in cli["results"]]
    node_keys = [hit["key"] for hit in node["results"]]
    shard_keys = [hit["key"] for hit in node_sharded["results"]]
    checks = {
        "api_matches_where": all(
            hit.payload["bucket"] == 1 and hit.payload["i"] >= 10 for hit in api_hits
        ),
        "python_cli_matches_api": cli_keys == api_keys,
        "node_single_matches_api": node_keys == api_keys,
        "unfiltered_still_returns_k": len(unfiltered) == K,
        "node_sharded_matches_where": all(
            hit["payload"]["bucket"] == 2 for hit in node_sharded["results"]
        ),
    }
    if not all(checks.values()):
        raise RuntimeError(f"filter receipt check failed: {checks}")

    report = {
        "schema": "mycelium-filter-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "count": COUNT,
        "k": K,
        "where": WHERE,
        "api": {"keys": api_keys, "buckets": [hit.payload["bucket"] for hit in api_hits]},
        "python_cli": {"keys": cli_keys, "schema": cli["schema"], "where": cli["where"]},
        "node_single": {"keys": node_keys, "kind": node["kind"], "where": node["where"]},
        "node_sharded": {
            "keys": shard_keys,
            "kind": node_sharded["kind"],
            "where": node_sharded["where"],
            "count": node_sharded["count"],
        },
        "checks": checks,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build(args.output)
    print(json.dumps({"ok": True, "output": str(args.output), "checks": report["checks"]}))


if __name__ == "__main__":
    main()
