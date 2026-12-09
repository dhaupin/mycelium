"""T60 receipt: compare-and-set, conditional delete, and batch delete."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/conditional_write_receipt.json"
DIM = 4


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


def build(output: Path) -> dict:
    from mycelium import MyceliumDB
    from mycelium.store.wal import read_records

    with tempfile.TemporaryDirectory(prefix="mycelium-conditional-") as temporary:
        directory = Path(temporary)
        path = directory / "db.npz"
        with MyceliumDB.open(path, dim=DIM, auto_flush=False) as db:
            created = db.compare_and_set("a", [1, 0, 0, 0], {"state": "draft"}, create=True)
            create_miss = db.compare_and_set(
                "a", [2, 0, 0, 0], {"state": "ready"}, create=True
            )
            mismatch = db.compare_and_set(
                "a", [2, 0, 0, 0], {"state": "ready"}, expected_payload={"state": "wrong"}
            )
            updated = db.compare_and_set(
                "a", [2, 0, 0, 0], {"state": "ready"}, expected_payload={"state": "draft"}
            )
            db.put_many(
                ["b", "c", "d"],
                [[3, 0, 0, 0], [4, 0, 0, 0], [5, 0, 0, 0]],
                [{"state": "ready"}, {"state": "ready"}, {"state": "ready"}],
            )
            deleted_if = db.delete_if("a", expected_payload={"state": "ready"})
            delete_if_miss = db.delete_if("b", expected_payload={"state": "draft"})
            deleted_many = db.delete_many(["b", "c", "missing", "b"])
            wal_records = [record["op"] for record in read_records(Path(f"{path}.wal"))]
            before_close = list(db.keys())
        with MyceliumDB.open(path, dim=DIM) as db:
            after_reopen = list(db.keys())

        cli_created = _cli(
            path,
            "compare-and-set",
            str(path),
            "--key",
            "e",
            "--vector",
            "[6,0,0,0]",
            "--payload",
            '{"state":"new"}',
            "--create",
        )
        cli_miss = _cli(
            path,
            "compare-and-set",
            str(path),
            "--key",
            "e",
            "--vector",
            "[7,0,0,0]",
            "--expected-payload",
            '{"state":"wrong"}',
        )
        cli_delete = _cli(
            path,
            "delete-if",
            str(path),
            "--key",
            "e",
            "--expected-payload",
            '{"state":"new"}',
        )

    checks = {
        "create": created is True,
        "create_miss": create_miss is False,
        "mismatch": mismatch is False,
        "update": updated is True,
        "delete_if": deleted_if is True,
        "delete_if_miss": delete_if_miss is False,
        "delete_many": deleted_many == 2,
        "wal_frame": wal_records[-1] == "delete_many",
        "before_close": before_close == ["d"],
        "reopen": after_reopen == ["d"],
        "cli_create": cli_created["updated"] is True,
        "cli_miss": cli_miss["updated"] is False,
        "cli_delete": cli_delete["deleted"] is True,
    }
    if not all(checks.values()):
        raise RuntimeError(f"conditional write receipt check failed: {checks}")

    report = {
        "schema": "mycelium-conditional-write-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "checks": checks,
        "wal_records": wal_records,
        "before_close": before_close,
        "after_reopen": after_reopen,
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
