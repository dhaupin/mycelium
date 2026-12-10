"""T71 receipt: key-range payload updates across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/update_range_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 8
KEYS = ["a", "b", "c", "d"]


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

    with tempfile.TemporaryDirectory(prefix="mycelium-update-range-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "db.mycs"
        imported_path = directory / "imported.npz"

        with MyceliumDB.open(path, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                KEYS,
                [
                    [1 if index == offset else 0.0 for index in range(DIM)]
                    for offset in range(len(KEYS))
                ],
                [{"n": offset} for offset in range(len(KEYS))],
            )
            original_vector = db.get("b")[0]
            updated = db.update_range("b", "d", merge_payload={"r": 1})
            python_payloads = {key: db.get(key)[1] for key in KEYS}
            records = list(read_records(Path(f"{path}.wal")))
            frames = [record for record in records if record["op"] == "batch"]
            db.export_portable(portable)

        node_update = _node(
            "update-range",
            str(portable),
            "--start",
            "d",
            "--payload",
            '{"r":2}',
        )
        node_payloads = {
            key: _node("get", str(portable), "--key", key)["payload"] for key in KEYS
        }

        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_payloads = {key: imported.get(key)[1] for key in KEYS}
            drift = float(
                max(
                    abs(left - right)
                    for left, right in zip(imported.get("b")[0], original_vector)
                )
            )
        finally:
            imported.close()

    checks = {
        "python_update": updated == 2
        and python_payloads["b"] == {"n": 1, "r": 1}
        and python_payloads["c"] == {"n": 2, "r": 1}
        and python_payloads["d"] == {"n": 3},
        "wal": len(frames) == 1
        and [item["key"] for item in frames[-1]["items"]] == ["b", "c"],
        "node_update": node_update["updated"] == 1
        and node_update["count"] == 4
        and node_payloads["d"] == {"r": 2}
        and node_payloads["b"] == {"n": 1, "r": 1},
        "import": imported_payloads == node_payloads and bool(drift < 1e-2),
    }
    if not all(bool(value) for value in checks.values()):
        raise RuntimeError(f"update-range receipt check failed: {checks}")

    report = {
        "schema": "mycelium-update-range-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "python": {
            "updated": updated,
            "keys": [item["key"] for item in frames[-1]["items"]],
            "payloads": python_payloads,
        },
        "node": {
            "updated": node_update["updated"],
            "count": node_update["count"],
            "payloads": node_payloads,
        },
        "import": {"payloads": imported_payloads, "vector_drift": drift},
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
