"""T62 receipt: partial updates, payload merges, and replay."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/update_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 8


def _cli(path: Path, *args: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-m", "mycelium", *args, "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"CLI failed: {args}\n{proc.stdout}\n{proc.stderr}")
    return json.loads(proc.stdout)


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

    with tempfile.TemporaryDirectory(prefix="mycelium-update-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "updates.mycs"
        imported = directory / "imported.npz"
        with MyceliumDB.open(path, dim=DIM, auto_flush=False) as db:
            db.put("a", [1] + [0.0] * (DIM - 1), {"keep": 1, "nested": {"a": 1}})
            db.put("b", [0, 1] + [0.0] * (DIM - 2), {"x": 1})
            merged = db.update("a", merge_payload={"nested": {"b": 2}, "new": 3})
            vector_only = db.update("b", vector=[0, 0, 1] + [0.0] * (DIM - 3))
            missing = db.update("missing", payload={"x": 1})
            created = db.update(
                "c",
                vector=[0, 0, 0, 1] + [0.0] * (DIM - 4),
                merge_payload={"created": True},
                create=True,
            )
            a_vector, a_payload = db.get("a")
            b_vector, b_payload = db.get("b")
            db.export_portable(portable)
        with MyceliumDB.open(path, dim=DIM) as db:
            reopened = db.get("a")[1]
            count = len(db)

        node_merge = _node(
            "update", str(portable), "--key", "a", "--merge-payload", '{"node":true}'
        )
        node_missing = _node(
            "update", str(portable), "--key", "missing", "--payload", '{"x":1}'
        )
        node_vector = _node(
            "update",
            str(portable),
            "--key",
            "b",
            "--vector",
            json.dumps([0, 0, 0, 1] + [0.0] * (DIM - 4)),
            "--payload",
            '{"node":2}',
        )
        node_a = _node("get", str(portable), "--key", "a")
        node_b = _node("get", str(portable), "--key", "b")
        imported_db = MyceliumDB.import_portable(portable, imported)
        try:
            imported_payloads = {
                key: imported_db.get(key)[1] for key in ("a", "b", "c")
            }
        finally:
            imported_db.close()

        cli = _cli(
            path,
            "update",
            str(path),
            "--key",
            "a",
            "--merge-payload",
            '{"cli":true}',
        )

    checks = {
        "merged": merged is True,
        "merge_shallow": a_payload == {"keep": 1, "nested": {"b": 2}, "new": 3},
        "vector_kept": a_vector.tolist() == [1] + [0.0] * (DIM - 1),
        "vector_only": vector_only is True
        and b_vector.tolist() == [0, 0, 1] + [0.0] * (DIM - 3),
        "payload_kept": b_payload == {"x": 1},
        "missing": missing is False,
        "created": created is True and count == 3,
        "reopen": reopened == {"keep": 1, "nested": {"b": 2}, "new": 3},
        "cli": cli["updated"] is True and cli["count"] == 3,
        "node_merge": node_merge["updated"] is True
        and node_merge["created"] is False,
        "node_missing": node_missing["updated"] is False,
        "node_vector": node_vector["updated"] is True,
        "node_payloads": node_a["payload"]
        == {"keep": 1, "nested": {"b": 2}, "new": 3, "node": True}
        and node_b["payload"] == {"node": 2},
        "imported": imported_payloads
        == {
            "a": {"keep": 1, "nested": {"b": 2}, "new": 3, "node": True},
            "b": {"node": 2},
            "c": {"created": True},
        },
    }
    if not all(checks.values()):
        raise RuntimeError(f"update receipt check failed: {checks}")

    report = {
        "schema": "mycelium-update-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "payloads": {"a": a_payload, "b": b_payload, "reopened": reopened},
        "count": count,
        "node": {
            "merged": node_merge["updated"],
            "missing": node_missing["updated"],
            "replaced": node_vector["updated"],
            "payloads": {"a": node_a["payload"], "b": node_b["payload"]},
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
