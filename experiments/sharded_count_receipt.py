"""T73 receipt: bounded counts across local and portable shards."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/sharded_count_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 8
KEYS = [f"doc-{index:04d}" for index in range(10)]


def _node(*args: str) -> dict:
    proc = subprocess.run(
        ["node", str(NODE_CLI), *args, "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node failed: {args}\n{proc.stdout}\n{proc.stderr}")
    return json.loads(proc.stdout)


def _counts(db) -> dict:
    return {
        "all": db.count(),
        "prefix": db.count(prefix="doc-0000"),
        "range": db.count(after="doc-0002", before="doc-0006"),
        "filtered": db.count({"n": {"$gte": 7}}),
        "combined": db.count({"n": {"$gte": 4}}, after="doc-0003", before="doc-0008"),
    }


def build(output: Path) -> dict:
    from mycelium.store.sharding import ShardedDB

    with tempfile.TemporaryDirectory(prefix="mycelium-sharded-count-") as temporary:
        directory = Path(temporary)
        root = directory / "shards"
        portable = directory / "portable"

        db = ShardedDB(root, dim=DIM, shards=4, compact=True)
        try:
            db.put_many(
                KEYS,
                [
                    [1 if index == offset else 0.0 for index in range(DIM)]
                    for offset in range(len(KEYS))
                ],
                [{"n": offset} for offset in range(len(KEYS))],
            )
            db.flush()
            python_counts = _counts(db)
            db.export_portable(portable)
        finally:
            db.close()

        node_counts = {
            "all": _node("count", str(portable))["count"],
            "prefix": _node("count", str(portable), "--prefix", "doc-0000")["count"],
            "range": _node(
                "count", str(portable), "--after", "doc-0002", "--before", "doc-0006"
            )["count"],
            "filtered": _node(
                "count", str(portable), "--where", '{"n":{"$gte":7}}'
            )["count"],
            "combined": _node(
                "count",
                str(portable),
                "--after",
                "doc-0003",
                "--before",
                "doc-0008",
                "--where",
                '{"n":{"$gte":4}}',
            )["count"],
        }

        loaded = ShardedDB.load_portable(portable)
        try:
            portable_counts = _counts(loaded)
        finally:
            loaded.close()

    expected = {
        "all": 10,
        "prefix": 1,
        "range": 3,
        "filtered": 3,
        "combined": 4,
    }
    checks = {
        "python": python_counts == expected,
        "node": node_counts == expected,
        "portable": portable_counts == expected,
    }
    if not all(checks.values()):
        raise RuntimeError(f"sharded-count receipt check failed: {checks}")

    report = {
        "schema": "mycelium-sharded-count-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "shards": 4,
        "checks": checks,
        "expected": expected,
        "python": python_counts,
        "node": node_counts,
        "portable": portable_counts,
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
