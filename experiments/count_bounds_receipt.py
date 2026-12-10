"""T72 receipt: bounded counts across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/count_bounds_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 8
KEYS = ["a", "b", "c", "d", "e"]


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


def _python_counts(db) -> dict:
    return {
        "all": db.count(),
        "range": db.count(after="b", before="e"),
        "prefix": db.count(prefix="c"),
        "filtered": db.count({"n": {"$gte": 3}}),
        "combined": db.count({"n": {"$gte": 2}}, after="b", before="e"),
    }


def build(output: Path) -> dict:
    from mycelium import MyceliumDB

    with tempfile.TemporaryDirectory(prefix="mycelium-count-bounds-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "db.mycs"
        imported_path = directory / "imported.npz"

        with MyceliumDB.open(path, dim=DIM, compact=True) as db:
            db.put_many(
                KEYS,
                [
                    [1 if index == offset else 0.0 for index in range(DIM)]
                    for offset in range(len(KEYS))
                ],
                [{"n": offset} for offset in range(len(KEYS))],
            )
            python_counts = _python_counts(db)
            db.export_portable(portable)

        node_counts = {
            "all": _node("count", str(portable))["count"],
            "range": _node(
                "count", str(portable), "--after", "b", "--before", "e"
            )["count"],
            "prefix": _node("count", str(portable), "--prefix", "c")["count"],
            "filtered": _node(
                "count", str(portable), "--where", '{"n":{"$gte":3}}'
            )["count"],
            "combined": _node(
                "count",
                str(portable),
                "--after",
                "b",
                "--before",
                "e",
                "--where",
                '{"n":{"$gte":2}}',
            )["count"],
        }

        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_counts = _python_counts(imported)
        finally:
            imported.close()

    expected = {
        "all": 5,
        "range": 2,
        "prefix": 1,
        "filtered": 2,
        "combined": 2,
    }
    checks = {
        "python": python_counts == expected,
        "node": node_counts == expected,
        "import": imported_counts == expected,
    }
    if not all(checks.values()):
        raise RuntimeError(f"count-bounds receipt check failed: {checks}")

    report = {
        "schema": "mycelium-count-bounds-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "expected": expected,
        "python": python_counts,
        "node": node_counts,
        "import": imported_counts,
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
