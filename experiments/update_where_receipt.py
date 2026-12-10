"""T67 receipt: bulk payload updates across Python and Node."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/update_where_receipt.json"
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

    with tempfile.TemporaryDirectory(prefix="mycelium-update-where-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        portable = directory / "update.mycs"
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
            merged = db.update_where({"kind": "drop"}, merge_payload={"seen": True})
            replaced = db.update_where({"score": {"$gte": 4}}, payload={"kind": "top"})
            live_payloads = {key: db.get(key)[1] for key in db.keys()}
            records = list(read_records(Path(f"{path}.wal")))
            frames = [record for record in records if record["op"] == "batch"]
            db.export_portable(portable)

        with MyceliumDB.open(path, dim=DIM) as db:
            reopened = {key: db.get(key)[1] for key in db.keys()}

        node_merge = _node(
            "update-where",
            str(portable),
            "--where",
            '{"kind":"drop"}',
            "--merge-payload",
            '{"node":true}',
        )
        node_replace = _node(
            "update-where",
            str(portable),
            "--where",
            '{"kind":"top"}',
            "--payload",
            '{"final":true}',
        )
        node_payloads = {
            key: _node("get", str(portable), "--key", key)["payload"]
            for key in ("b", "d")
        }

        imported = MyceliumDB.import_portable(portable, imported_path)
        try:
            imported_payloads = {key: imported.get(key)[1] for key in imported.keys()}
        finally:
            imported.close()

    expected_python = {
        "a": {"kind": "keep", "score": 1},
        "b": {"kind": "drop", "score": 2, "seen": True},
        "c": {"kind": "drop", "score": 3, "seen": True},
        "d": {"kind": "top"},
    }
    expected_node = {
        "a": {"kind": "keep", "score": 1},
        "b": {"kind": "drop", "score": 2, "seen": True, "node": True},
        "c": {"kind": "drop", "score": 3, "seen": True, "node": True},
        "d": {"final": True},
    }
    checks = {
        "merged": merged == 2 and replaced == 1,
        "python": live_payloads == expected_python,
        "frames": [frame["items"][0]["key"] for frame in frames] == ["b", "d"]
        and [len(frame["items"]) for frame in frames] == [2, 1],
        "reopen": reopened == expected_python,
        "node_merge": node_merge["updated"] == 2 and node_merge["count"] == 4,
        "node_replace": node_replace["updated"] == 1 and node_replace["count"] == 4,
        "node": node_payloads
        == {"b": expected_node["b"], "d": expected_node["d"]},
        "import": imported_payloads == expected_node,
    }
    if not all(checks.values()):
        raise RuntimeError(f"update_where receipt check failed: {checks}")

    report = {
        "schema": "mycelium-update-where-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "updated": {"merged": merged, "replaced": replaced},
        "payloads": live_payloads,
        "wal": {
            "frames": [
                {"keys": [item["key"] for item in frame["items"]]} for frame in frames
            ]
        },
        "node": {
            "updated": {"merged": node_merge["updated"], "replaced": node_replace["updated"]},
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
