"""T66 receipt: filtered counts and payload-filtered deletion."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/count_delete_where_receipt.json"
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

    with tempfile.TemporaryDirectory(prefix="mycelium-count-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "count.mycs"
        imported_path = directory / "imported.npz"

        with MyceliumDB.open(path, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                ["a", "b", "c", "d"],
                [
                    [1] + [0.0] * (DIM - 1),
                    [0, 1] + [0.0] * (DIM - 2),
                    [0, 0, 1] + [0.0] * (DIM - 3),
                    [0, 0, 0, 1] + [0.0] * (DIM - 4),
                ],
                [
                    {"kind": "keep", "score": 1},
                    {"kind": "drop", "score": 2},
                    {"kind": "drop", "score": 3},
                    {"kind": "keep", "score": 4},
                ],
            )
            total = db.count()
            dropped = db.count({"kind": "drop"})
            high = db.count({"score": {"$gte": 3}})
            deleted = db.delete_where({"kind": "drop"})
            live_payloads = {key: db.get(key)[1] for key in db.keys()}
            records = list(read_records(Path(f"{path}.wal")))
            wal = records[-1]
            db.export_portable(portable)

        with MyceliumDB.open(path, dim=DIM) as db:
            reopened = {key: db.get(key)[1] for key in db.keys()}

        node_count = _node("count", str(portable), "--where", '{"kind":"keep"}')
        node_delete = _node(
            "delete-where", str(portable), "--where", '{"score":{"$lte":1}}'
        )
        node_count_after = _node("count", str(portable))
        node_payload = _node("get", str(portable), "--key", "d")["payload"]

        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_payloads = {key: imported.get(key)[1] for key in imported.keys()}
        finally:
            imported.close()

    checks = {
        "counts": total == 4 and dropped == 2 and high == 2,
        "deleted": deleted == 2,
        "live": live_payloads == {"a": {"kind": "keep", "score": 1}, "d": {"kind": "keep", "score": 4}},
        "wal": wal["op"] == "delete_many" and wal["keys"] == ["b", "c"],
        "reopen": reopened == live_payloads,
        "node_count": node_count["count"] == 2,
        "node_delete": node_delete["deleted"] == 1 and node_delete["count"] == 1,
        "node_count_after": node_count_after["count"] == 1,
        "node_payload": node_payload == {"kind": "keep", "score": 4},
        "import": imported_payloads == {"d": {"kind": "keep", "score": 4}},
    }
    if not all(checks.values()):
        raise RuntimeError(f"count/delete receipt check failed: {checks}")

    report = {
        "schema": "mycelium-count-delete-where-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "counts": {"total": total, "dropped": dropped, "high": high},
        "deleted": deleted,
        "payloads": live_payloads,
        "wal": {"op": wal["op"], "keys": wal["keys"]},
        "node": {
            "count": node_count["count"],
            "deleted": node_delete["deleted"],
            "count_after": node_count_after["count"],
            "payload": node_payload,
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
