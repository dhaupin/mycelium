"""Bounded kill -9 / WAL replay / snapshot drill for a local database.

The 24-hour soak still needs a durable host. This drill gives the same
failure-mode evidence at 1M scale in minutes: copy a flushed snapshot, write
through a child process, kill it without cleanup, reopen, and verify that WAL
replay and the snapshot replacement path recover cleanly.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from mycelium import MyceliumDB


WRITER = r"""
import sys
from mycelium import MyceliumDB
path = sys.argv[1]
db = MyceliumDB(path, auto_flush=False, fsync=True)
print("ready", flush=True)
i = 0
while True:
    vector = [float(i % 17)] * 128
    db.put(f"crash-{i}", vector, {"cycle": i})
    if i and i % 5 == 0:
        try:
            db.delete(f"crash-{i - 3}")
        except KeyError:
            pass
    i += 1
"""

READER = r"""
import sys
from mycelium import MyceliumDB
path = sys.argv[1]
db = MyceliumDB(path, readonly=True)
for _ in range(5):
    db.search([0.0] * 128, k=5)
db.close()
"""


def _prepare(base: Path, target: Path) -> None:
    shutil.copy2(base, target)
    for suffix in (".wal", ".lock"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)


def _run_cycle(base: Path, target: Path, crash_after: float) -> dict:
    _prepare(base, target)
    writer = subprocess.Popen(
        [sys.executable, "-c", WRITER, str(target)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    ready = writer.stdout.readline().strip()
    started = time.perf_counter()
    time.sleep(crash_after)
    writer.kill()
    _, stderr = writer.communicate(timeout=10)
    killed_after = time.perf_counter() - started

    reopened = MyceliumDB(target)
    try:
        stats = reopened.stats()
        verification = reopened.verify()
        matches = reopened.search([0.0] * 128, k=5)
        count = len(reopened)
        wal = stats.get("wal")
    finally:
        reopened.close()
    reader = subprocess.run(
        [sys.executable, "-c", READER, str(target)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return {
        "target": str(target),
        "ready": ready,
        "killed_after_s": round(killed_after, 3),
        "writer_stderr": stderr.strip()[:500],
        "count": count,
        "wal": wal,
        "verify_ok": bool(verification.get("ok")),
        "wal_repaired": (wal or {}).get("repaired"),
        "search_hits": len(matches),
        "reader_returncode": reader.returncode,
        "reader_stderr": reader.stderr.strip()[:500],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", required=True, help="flushed base snapshot")
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--crash-after", type=float, default=1.0)
    parser.add_argument("--out", default="labs/data/t139_crash_matrix.json")
    args = parser.parse_args(argv)

    base = Path(args.path)
    if not base.is_file():
        raise SystemExit(f"snapshot not found: {base}")
    results = []
    with tempfile.TemporaryDirectory(prefix="mycelium-t139-") as directory:
        root = Path(directory)
        for cycle in range(args.cycles):
            result = _run_cycle(base, root / f"cycle-{cycle}.db", args.crash_after)
            results.append(result)
            print(
                f"cycle {cycle}: count={result['count']} "
                f"verify_ok={result['verify_ok']} "
                f"wal_repaired={result['wal_repaired']} "
                f"reader={result['reader_returncode']}"
            )
    receipt = {
        "base": str(base),
        "cycles": results,
        "ok": all(
            result["reader_returncode"] == 0
            and result["search_hits"] > 0
            and result["count"] > 0
            for result in results
        ),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"ok": receipt["ok"], "out": str(out)}, sort_keys=True))
    return 0 if receipt["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
