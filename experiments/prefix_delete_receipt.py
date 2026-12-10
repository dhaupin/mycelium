"""T63 receipt: prefix deletion, clear, WAL replay, and Node parity."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/prefix_delete_receipt.json"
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


def build(output: Path) -> dict:
    from mycelium import MyceliumDB
    from mycelium.store.wal import read_records

    with tempfile.TemporaryDirectory(prefix="mycelium-prefix-delete-") as temporary:
        directory = Path(temporary)
        source = directory / "source.npz"
        portable = directory / "prefix.mycs"
        imported = directory / "imported.npz"
        with MyceliumDB.open(source, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                ["doc-1", "doc-2", "docx", "other"],
                [[index] + [0.0] * (DIM - 1) for index in range(4)],
                [{"v": 1}, {"v": 2}, {"v": 3}, {"v": 4}],
            )
            db.export_portable(portable)
            python_limited = db.delete_prefix("doc-", limit=1)
            python_keys = list(db.keys())
            wal = list(read_records(Path(f"{source}.wal")))
            python_cleared = db.clear()
            python_count = len(db)

        node_limited = _node(
            "delete-prefix", str(portable), "--prefix", "doc-", "--limit", "1"
        )
        node_scan = _node("scan", str(portable))
        node_cleared = _node("clear", str(portable))
        node_empty = _node("scan", str(portable))

        imported_db = MyceliumDB.import_portable(portable, imported)
        try:
            imported_count = len(imported_db)
        finally:
            imported_db.close()

    checks = {
        "python_limited": python_limited == 1,
        "python_order": python_keys == ["doc-2", "docx", "other"],
        "wal_frame": wal[-1]["op"] == "delete_many" and wal[-1]["keys"] == ["doc-1"],
        "python_cleared": python_cleared == 3 and python_count == 0,
        "node_limited": node_limited["deleted"] == 1 and node_limited["count"] == 3,
        "node_scan": [item["key"] for item in node_scan["results"]]
        == ["doc-2", "docx", "other"],
        "node_cleared": node_cleared["deleted"] == 3 and node_cleared["count"] == 0,
        "node_empty": node_empty["results"] == [],
        "python_import_empty": imported_count == 0,
    }
    if not all(checks.values()):
        raise RuntimeError(f"prefix delete receipt check failed: {checks}")

    report = {
        "schema": "mycelium-prefix-delete-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "python": {
            "limited": python_limited,
            "keys": python_keys,
            "cleared": python_cleared,
            "count": python_count,
            "wal_op": wal[-1]["op"],
            "wal_keys": wal[-1]["keys"],
        },
        "node": {
            "limited": node_limited["deleted"],
            "scan_keys": [item["key"] for item in node_scan["results"]],
            "cleared": node_cleared["deleted"],
            "count": node_cleared["count"],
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
