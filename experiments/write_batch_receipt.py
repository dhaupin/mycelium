"""T65 receipt: atomic mixed put/delete batches across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/write_batch_receipt.json"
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

    with tempfile.TemporaryDirectory(prefix="mycelium-batch-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "batch.mycs"
        imported_path = directory / "imported.npz"
        node_ops = directory / "node-ops.json"

        with MyceliumDB.open(path, dim=DIM, auto_flush=False) as db:
            db.put_many(
                ["a", "b"],
                [[1] + [0.0] * (DIM - 1), [0, 1] + [0.0] * (DIM - 2)],
                [{"v": 1}, {"v": 2}],
            )
            result = db.write_batch(
                [
                    {
                        "op": "put",
                        "key": "c",
                        "vector": [0, 0, 1] + [0.0] * (DIM - 3),
                        "payload": {"v": 3},
                    },
                    {"op": "delete", "key": "b"},
                    {"op": "delete", "key": "missing"},
                    {
                        "op": "put",
                        "key": "a",
                        "vector": [0, 0, 0, 1] + [0.0] * (DIM - 4),
                        "payload": {"v": 9},
                    },
                ]
            )
            live_payloads = {key: db.get(key)[1] for key in db.keys()}
            records = list(read_records(Path(f"{path}.wal")))
            wal = records[-1]
            db.export_portable(portable)

        with MyceliumDB.open(path, dim=DIM) as db:
            reopened = {key: db.get(key)[1] for key in db.keys()}

        node_ops.write_text(
            json.dumps(
                [
                    {
                        "op": "put",
                        "key": "d",
                        "vector": [0, 0, 0, 0, 1] + [0.0] * (DIM - 5),
                        "payload": {"node": True},
                    },
                    {"op": "delete", "key": "c"},
                    {"op": "delete", "key": "missing"},
                ]
            ),
            encoding="utf-8",
        )
        node_result = _node("batch", str(portable), "--file", str(node_ops))
        node_payloads = {
            key: _node("get", str(portable), "--key", key)["payload"]
            for key in ("a", "d")
        }

        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_payloads = {key: imported.get(key)[1] for key in imported.keys()}
        finally:
            imported.close()

    checks = {
        "result": result.written == 2
        and result.deleted == 1
        and result.count == 2,
        "live": live_payloads == {"a": {"v": 9}, "c": {"v": 3}},
        "wal_one_frame": wal["op"] == "batch",
        "wal_order": [item["op"] for item in wal["items"]]
        == ["put", "delete", "delete", "put"],
        "reopen": reopened == {"a": {"v": 9}, "c": {"v": 3}},
        "node_result": node_result["written"] == 1
        and node_result["deleted"] == 1
        and node_result["count"] == 2,
        "node_payloads": node_payloads
        == {"a": {"v": 9}, "d": {"node": True}},
        "import": imported_payloads
        == {"a": {"v": 9}, "d": {"node": True}},
    }
    if not all(checks.values()):
        raise RuntimeError(f"batch receipt check failed: {checks}")

    report = {
        "schema": "mycelium-write-batch-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "count": result.count,
        "payloads": live_payloads,
        "wal": {
            "op": wal["op"],
            "items": [item["op"] for item in wal["items"]],
        },
        "node": {
            "written": node_result["written"],
            "deleted": node_result["deleted"],
            "count": node_result["count"],
            "payloads": node_payloads,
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
