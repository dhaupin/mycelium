"""Node write parity receipt: MYCS3 writes match Python imports."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/node_write_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 8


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


def _vector(value: float) -> str:
    return json.dumps([value] * DIM)


def build(output: Path) -> dict:
    from mycelium import MyceliumDB

    with tempfile.TemporaryDirectory(prefix="mycelium-node-write-") as temporary:
        directory = Path(temporary)
        source = directory / "source.npz"
        portable = directory / "writes.mycs"
        imported = directory / "imported.npz"
        with MyceliumDB.open(source, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                ["a", "b", "c", "d"],
                [[index] + [0.0] * (DIM - 1) for index in range(4)],
                [
                    {"state": "draft"},
                    {"state": "draft"},
                    {"state": "draft"},
                    {"state": "draft"},
                ],
            )
            db.export_portable(portable)

        created = _node(
            "put",
            str(portable),
            "--key",
            "e",
            "--vector",
            _vector(4),
            "--payload",
            '{"state":"draft"}',
        )
        replaced = _node(
            "put",
            str(portable),
            "--key",
            "a",
            "--vector",
            _vector(0),
            "--payload",
            '{"state":"ready"}',
        )
        deleted_many = _node(
            "delete-many", str(portable), "--keys", '["b","c","missing"]'
        )
        deleted_if = _node(
            "delete-if",
            str(portable),
            "--key",
            "d",
            "--expected-payload",
            '{"state":"draft"}',
        )
        cas_create = _node(
            "compare-and-set",
            str(portable),
            "--key",
            "f",
            "--vector",
            _vector(5),
            "--payload",
            '{"state":"draft"}',
            "--create",
        )
        cas_mismatch = _node(
            "compare-and-set",
            str(portable),
            "--key",
            "f",
            "--vector",
            _vector(5),
            "--payload",
            '{"state":"ready"}',
            "--expected-payload",
            '{"state":"wrong"}',
        )
        cas_update = _node(
            "compare-and-set",
            str(portable),
            "--key",
            "f",
            "--vector",
            _vector(5),
            "--payload",
            '{"state":"ready"}',
            "--expected-payload",
            '{"state":"draft"}',
        )
        deleted_cas = _node(
            "delete-if",
            str(portable),
            "--key",
            "f",
            "--expected-payload",
            '{"state":"ready"}',
        )
        node_scan = _node("scan", str(portable))

        db = MyceliumDB.import_portable(portable, imported)
        try:
            imported_scan = db.scan()
        finally:
            db.close()

    node_items = {item["key"]: item["payload"] for item in node_scan["results"]}
    imported_items = {item.key: item.payload for item in imported_scan.items}
    checks = {
        "created": created["created"] is True and created["count"] == 5,
        "replaced": replaced["created"] is False and replaced["count"] == 5,
        "delete_many": deleted_many["deleted"] == 2 and deleted_many["count"] == 3,
        "delete_if": deleted_if["deleted"] is True and deleted_if["count"] == 2,
        "cas_create": cas_create["updated"] is True,
        "cas_mismatch": cas_mismatch["updated"] is False,
        "cas_update": cas_update["updated"] is True,
        "cas_delete": deleted_cas["deleted"] is True,
        "node_keys": sorted(node_items) == ["a", "e"],
        "python_import_keys": sorted(imported_items) == ["a", "e"],
        "payload_parity": imported_items == node_items,
        "payload_values": imported_items == {
            "a": {"state": "ready"},
            "e": {"state": "draft"},
        },
    }
    if not all(checks.values()):
        raise RuntimeError(f"node write receipt check failed: {checks}")

    report = {
        "schema": "mycelium-node-write-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "node_scan": {
            "keys": [item["key"] for item in node_scan["results"]],
            "payloads": node_items,
            "count": node_scan["count"],
        },
        "python_import": {
            "keys": [item.key for item in imported_scan.items],
            "payloads": imported_items,
        },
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
