"""T31: Python replays a Node MYCS3 snapshot plus MYCD3 delta.

Run from the repository root:

    python -m experiments.python_delta
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from mycelium.db import MyceliumDB
from mycelium.portable_reader import load_portable
from mycelium.store import MyceliumKV

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "labs/data/python_delta_fixture.json"
REPORT = ROOT / "labs/data/python_delta_report.json"
NODE_DEMO = ROOT / "integrations/vant/demo/delta-python.js"


def main() -> None:
    subprocess.run(["node", str(NODE_DEMO)], cwd=ROOT, check=True, capture_output=True)
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    source = ROOT / fixture["path"]

    snapshot = load_portable(source)
    keys_match = snapshot.keys() == fixture["keys"]
    tombstone_absent = "py-0" not in snapshot
    surviving_present = "py-39" in snapshot
    top = snapshot.nearest(snapshot.get("py-39")[0], 1)[0]

    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "python-compacted.npz"
        start = time.perf_counter()
        snapshot.to_store().save(output)
        save_ms = round((time.perf_counter() - start) * 1000, 1)
        start = time.perf_counter()
        reopened = MyceliumKV.load(output)
        reload_ms = round((time.perf_counter() - start) * 1000, 1)
        saved_keys_match = reopened.keys() == fixture["keys"]
        saved_count = len(reopened)
        saved_mb = round(output.stat().st_size / 1e6, 3)

    database = MyceliumDB.open_portable(source)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "fixture_path": fixture["path"],
        "node_count": fixture["count"],
        "python_count": snapshot.count,
        "keys_match": keys_match,
        "delta_version": snapshot.delta_version,
        "delta_records": snapshot.delta_records,
        "delta_deletes": snapshot.delta_deletes,
        "delta_mb": fixture["delta_mb"],
        "tombstone_absent": tombstone_absent,
        "surviving_present": surviving_present,
        "top_key": top.key,
        "format": snapshot.format,
        "codec": snapshot.codec.codec_id,
        "load_ms": snapshot.load_ms,
        "db_count": len(database),
        "save_ms": save_ms,
        "saved_count": saved_count,
        "saved_keys_match": saved_keys_match,
        "reload_ms": reload_ms,
        "saved_mb": saved_mb,
    }
    REPORT.write_text(f"{json.dumps(report, indent=2)}\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
