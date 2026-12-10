"""T70 receipt: key-range scans and deletes across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/range_receipt.json"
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

    with tempfile.TemporaryDirectory(prefix="mycelium-range-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "db.mycs"
        imported_path = directory / "imported.npz"

        with MyceliumDB.open(path, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                ["a", "b", "c", "d", "e"],
                [
                    [1 if index == offset else 0.0 for index in range(DIM)]
                    for offset in range(5)
                ],
                [{"n": offset} for offset in range(5)],
            )
            deleted = db.delete_range("b", "d")
            python_keys = sorted(db.keys())
            python_scan = [item.key for item in db.scan(before="d").items]
            records = list(read_records(Path(f"{path}.wal")))
            frames = [record for record in records if record["op"] == "delete_many"]
            db.export_portable(portable)

        node_scan = _node("scan", str(portable), "--after", "a", "--before", "e")
        node_delete = _node("delete-range", str(portable), "--start", "d")
        node_keys = [item["key"] for item in _node("scan", str(portable))["results"]]

        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_keys = sorted(imported.keys())
        finally:
            imported.close()

    checks = {
        "python_delete": deleted == 2 and python_keys == ["a", "d", "e"],
        "python_scan": python_scan == ["a"],
        "wal": len(frames) == 1 and frames[-1]["keys"] == ["b", "c"],
        "node_scan": [item["key"] for item in node_scan["results"]] == ["d"],
        "node_delete": node_delete["deleted"] == 2 and node_delete["count"] == 1,
        "node_keys": node_keys == ["a"],
        "import": imported_keys == ["a"],
    }
    if not all(checks.values()):
        raise RuntimeError(f"range receipt check failed: {checks}")

    report = {
        "schema": "mycelium-range-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "python": {
            "deleted": deleted,
            "keys": python_keys,
            "scan_before_d": python_scan,
            "wal_keys": frames[-1]["keys"],
        },
        "node": {
            "scan": [item["key"] for item in node_scan["results"]],
            "deleted": node_delete["deleted"],
            "keys": node_keys,
        },
        "import": {"keys": imported_keys},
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
