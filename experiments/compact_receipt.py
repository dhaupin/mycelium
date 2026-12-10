"""T69 receipt: explicit compaction across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/compact_receipt.json"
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

    with tempfile.TemporaryDirectory(prefix="mycelium-compact-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "db.mycs"
        imported_path = directory / "imported.npz"

        with MyceliumDB.open(path, dim=DIM, compact=True, auto_flush=False) as db:
            db.put_many(
                ["a", "b", "c"],
                [
                    [1] + [0.0] * (DIM - 1),
                    [0, 1] + [0.0] * (DIM - 2),
                    [0, 0, 1] + [0.0] * (DIM - 3),
                ],
                [{"k": "a"}, {"k": "b"}, {"k": "c"}],
            )
            wal = Path(f"{path}.wal")
            wal_before = wal.stat().st_size
            info = db.compact()
            wal_after = wal.stat().st_size if wal.exists() else 0
            count = len(db)
            payload = db.get("b")[1]
            db.export_portable(portable)

        node_compacted = _node("compact", str(portable))
        node_inspect = _node("inspect", str(portable))
        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_count = len(imported)
            imported_payload = imported.get("c")[1]
        finally:
            imported.close()

    checks = {
        "wal": wal_before > 0 and wal_after == 0,
        "python": info["compacted"] is True
        and info["wal_bytes"] == wal_before
        and info["count"] == 3
        and count == 3
        and payload == {"k": "b"},
        "node": node_compacted["mode"] == "full"
        and node_compacted["count"] == 3
        and node_compacted["dim"] == DIM
        and node_inspect["count"] == 3,
        "import": imported_count == 3 and imported_payload == {"k": "c"},
    }
    if not all(checks.values()):
        raise RuntimeError(f"compact receipt check failed: {checks}")

    report = {
        "schema": "mycelium-compact-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "python": {
            "wal_bytes_before": wal_before,
            "wal_bytes_after": wal_after,
            "compacted": info["compacted"],
            "snapshot_bytes": info["snapshot_bytes"],
            "count": info["count"],
        },
        "node": {
            "mode": node_compacted["mode"],
            "count": node_compacted["count"],
            "bytes": node_compacted["bytes"],
        },
        "import": {"count": imported_count, "payload": imported_payload},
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
