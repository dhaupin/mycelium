"""T68 receipt: Node-created snapshots read by Python."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/node_init_receipt.json"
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

    with tempfile.TemporaryDirectory(prefix="mycelium-node-init-") as temporary:
        directory = Path(temporary)
        seeded = directory / "seeded.mycs"
        empty = directory / "empty.mycs"
        batch = directory / "seed.json"
        batch.write_text(
            json.dumps(
                [
                    {"key": "a", "vector": [1] + [0.0] * (DIM - 1), "payload": {"k": "a"}},
                    # b is deliberately closer than c/d: the one-hot vectors
                    # tie at distance 2, and a tie cannot be ranked exactly.
                    {"key": "b", "vector": [0.5, 0.5] + [0.0] * (DIM - 2), "payload": {"k": "b"}},
                    {"key": "c", "vector": [0, 0, 1] + [0.0] * (DIM - 3), "payload": {"k": "c"}},
                    {"key": "d", "vector": [0, 0, 0, 1] + [0.0] * (DIM - 4), "payload": {"k": "d"}},
                ]
            ),
            encoding="utf-8",
        )
        created = _node("init", str(seeded), "--dim", str(DIM), "--file", str(batch))
        top = _node(
            "search",
            str(seeded),
            "--vector",
            json.dumps([1] + [0.0] * (DIM - 1)),
            "--k",
            "2",
        )
        empty_created = _node("init", str(empty), "--dim", str(DIM))
        _node(
            "put",
            str(empty),
            "--key",
            "solo",
            "--vector",
            json.dumps([0.5] + [0.0] * (DIM - 1)),
            "--payload",
            '{"source":"node"}',
        )

        imported = MyceliumDB.import_portable(seeded, directory / "seeded.npz")
        try:
            seeded_count = len(imported)
            seeded_hits = imported.search([1] + [0.0] * (DIM - 1), k=2)
            seeded_payload = imported.get("c")[1]
        finally:
            imported.close()
        imported_empty = MyceliumDB.import_portable(empty, directory / "empty.npz")
        try:
            empty_count = len(imported_empty)
            empty_payload = imported_empty.get("solo")[1]
        finally:
            imported_empty.close()

    checks = {
        "seeded": created["count"] == 4 and created["dim"] == DIM,
        "search": [hit["key"] for hit in top["results"]] == ["a", "b"],
        "empty": empty_created["count"] == 0,
        "python_seeded": seeded_count == 4
        and [hit.key for hit in seeded_hits] == ["a", "b"]
        and seeded_payload == {"k": "c"},
        "python_empty": empty_count == 1 and empty_payload == {"source": "node"},
    }
    if not all(checks.values()):
        raise RuntimeError(f"node init receipt check failed: {checks}")

    report = {
        "schema": "mycelium-node-init-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "created": {"count": created["count"], "codec": created["codec"]},
        "search": [hit["key"] for hit in top["results"]],
        "python": {
            "seeded_count": seeded_count,
            "seeded_keys": [hit.key for hit in seeded_hits],
            "empty_count": empty_count,
            "empty_payload": empty_payload,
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
