"""T64 receipt: batch reads preserve order and misses across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/get_many_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 8
KEYS = ["b", "missing", "a", "c", "b"]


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


def _summary(items):
    return [
        {"key": item.key, "found": item.found, "payload": item.payload}
        for item in items
    ]


def build(output: Path) -> dict:
    from mycelium import MyceliumDB

    with tempfile.TemporaryDirectory(prefix="mycelium-get-many-") as temporary:
        directory = Path(temporary)
        source = directory / "source.npz"
        portable = directory / "reads.mycs"
        imported = directory / "imported.npz"
        with MyceliumDB.open(source, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                ["a", "b", "c"],
                [[1] + [0.0] * (DIM - 1), [0, 1] + [0.0] * (DIM - 2), [0, 0, 1] + [0.0] * (DIM - 3)],
                [{"v": 1}, {"v": 2}, None],
            )
            db.export_portable(portable)
            python_items = db.get_many(KEYS)
            python_single = db.get("b")

        node_get = _node("get", str(portable), "--key", "b")
        node_many = _node("get-many", str(portable), "--keys", json.dumps(KEYS))
        imported_db = MyceliumDB.import_portable(portable, imported)
        try:
            imported_items = imported_db.get_many(KEYS)
        finally:
            imported_db.close()

    node_by_key = {item["key"]: item for item in node_many["results"]}
    python_by_key = {item.key: item for item in python_items}
    vector_delta = max(
        abs(left - right)
        for key in ("a", "b")
        for left, right in zip(
            python_by_key[key].vector.tolist(), node_by_key[key]["vector"]
        )
    )
    checks = {
        "python_order": [item.key for item in python_items] == KEYS,
        "python_found": [item.found for item in python_items]
        == [True, False, True, True, True],
        "python_missing": python_by_key["missing"].vector is None
        and python_by_key["missing"].payload is None,
        "python_payload": python_by_key["a"].payload == {"v": 1}
        and python_by_key["c"].payload is None,
        "python_single": python_single[0].tolist()[1] == 1.0,
        "node_get": node_get["found"] is True
        and node_get["payload"] == {"v": 2}
        and node_get["vector"][1] == 1.0,
        "node_order": [item["key"] for item in node_many["results"]] == KEYS,
        "node_found": node_many["found"] == 4,
        "node_missing": node_many["results"][1]["vector"] is None
        and node_many["results"][1]["payload"] is None,
        "vector_parity": vector_delta < 1e-7,
        "imported_order": [item.key for item in imported_items] == KEYS,
        "imported_payloads": [
            item.payload for item in imported_items
        ]
        == [{"v": 2}, None, {"v": 1}, None, {"v": 2}],
    }
    if not all(checks.values()):
        raise RuntimeError(f"get-many receipt check failed: {checks}")

    report = {
        "schema": "mycelium-get-many-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "keys": KEYS,
        "checks": checks,
        "python": _summary(python_items),
        "node": {
            "single": {
                "key": node_get["key"],
                "payload": node_get["payload"],
                "vector_length": len(node_get["vector"]),
            },
            "requested": node_many["requested"],
            "found": node_many["found"],
            "results": [
                {"key": item["key"], "found": item["found"], "payload": item["payload"]}
                for item in node_many["results"]
            ],
        },
        "vector_delta": vector_delta,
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
