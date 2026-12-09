"""T58 receipt: Python and Node key-ordered scan parity."""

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
DEFAULT_OUTPUT = ROOT / "labs/data/scan_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
SHARDS = ROOT / "labs/data/succession_node/shards"
DIM = 8
COUNT = 12
PAGE = 5
WHERE = {"bucket": 1}


def _vectors() -> np.ndarray:
    rows = np.arange(COUNT, dtype=float)[:, None]
    columns = np.arange(DIM, dtype=float)[None, :]
    return (rows * 0.13 + columns * 0.07).astype(float)


def _payloads() -> list[dict]:
    return [
        {"bucket": index % 3, "i": index, "source": "even" if index % 2 == 0 else "odd"}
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
    keys = [f"doc-{index:03d}" for index in range(COUNT)]
    with tempfile.TemporaryDirectory(prefix="mycelium-scan-receipt-") as temporary:
        directory = Path(temporary)
        database = directory / "db.npz"
        portable = directory / "db.mycs"
        with MyceliumDB.open(database, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(keys, vectors, payloads)
            first = db.scan(limit=PAGE)
            second = db.scan(limit=PAGE, after=first.next_after)
            third = db.scan(limit=PAGE, after=second.next_after)
            api_keys = [item.key for page in (first, second, third) for item in page.items]
            api_filtered = db.scan(where=WHERE, limit=2)
            api_reverse = db.scan(reverse=True, limit=3)
            api_vectors = db.scan(prefix="doc-0", limit=1, include_vectors=True)
            db.export_portable(portable)

        cli = _run_json(
            [
                sys.executable,
                "-m",
                "mycelium",
                "scan",
                str(database),
                "--prefix",
                "doc-0",
                "--where",
                json.dumps(WHERE),
                "--limit",
                "2",
                "--json",
            ],
            directory,
        )
        node = _run_json(
            [
                "node",
                str(NODE_CLI),
                "scan",
                str(portable),
                "--prefix",
                "doc-0",
                "--where",
                json.dumps(WHERE),
                "--limit",
                "2",
                "--json",
            ],
            directory,
        )
        node_sharded = _run_json(
            [
                "node",
                str(NODE_CLI),
                "scan",
                str(SHARDS),
                "--limit",
                "5",
                "--json",
            ],
            directory,
        )

    expected_keys = sorted(keys)
    expected_filtered = [key for key, payload in zip(keys, payloads) if payload["bucket"] == 1]
    checks = {
        "pages_cover_keys": api_keys == expected_keys,
        "first_page_has_more": first.has_more is True,
        "last_page_is_final": third.has_more is False and third.next_after is None,
        "filter_keys": [item.key for item in api_filtered.items] == expected_filtered[:2],
        "reverse_keys": [item.key for item in api_reverse.items] == expected_keys[::-1][:3],
        "vectors_present": api_vectors.items[0].vector is not None
        and len(api_vectors.items[0].vector) == DIM,
        "python_cli_matches_api": [item["key"] for item in cli["results"]]
        == [item.key for item in api_filtered.items],
        "node_single_matches_api": [item["key"] for item in node["results"]]
        == [item.key for item in api_filtered.items],
        "node_sharded_is_sorted": [item["key"] for item in node_sharded["results"]]
        == sorted(item["key"] for item in node_sharded["results"]),
        "node_sharded_has_more": node_sharded["has_more"] is True,
    }
    if not all(checks.values()):
        raise RuntimeError(f"scan receipt check failed: {checks}")

    report = {
        "schema": "mycelium-scan-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "count": COUNT,
        "page": PAGE,
        "where": WHERE,
        "api": {
            "pages": [
                [item.key for item in page.items] for page in (first, second, third)
            ],
            "filtered": [item.key for item in api_filtered.items],
            "reverse": [item.key for item in api_reverse.items],
        },
        "python_cli": {"keys": [item["key"] for item in cli["results"]]},
        "node_single": {
            "keys": [item["key"] for item in node["results"]],
            "kind": node["kind"],
        },
        "node_sharded": {
            "keys": [item["key"] for item in node_sharded["results"]],
            "kind": node_sharded["kind"],
            "count": node_sharded["count"],
            "has_more": node_sharded["has_more"],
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
