"""T32: Python writes MYCD3 and Node reads/compacts it."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "integrations/vant/demo/data/vant-demo-durable.mycs"
TARGET = ROOT / "integrations/vant/demo/data/vant-demo-python-write.mycs"
DELTA = Path(f"{TARGET}.delta")
NODE_READ = ROOT / "integrations/vant/demo/delta-python-read.js"
REPORT = ROOT / "labs/data/python_delta_write_report.json"


def node_read(compact: bool = False) -> dict:
    command = ["node", str(NODE_READ), str(TARGET)]
    if compact:
        command.append("--compact")
    output = subprocess.run(
        command, cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return json.loads(output)


def main() -> None:
    if not SOURCE.exists():
        subprocess.run(
            ["node", str(ROOT / "integrations/vant/demo/durable-save.js")],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SOURCE, TARGET)
    DELTA.unlink(missing_ok=True)

    snapshot = load_portable(TARGET)
    base_keys = snapshot.keys()
    rng = np.random.default_rng(32)
    items = [
        {
            "key": f"pyw-{index}",
            "vector": rng.normal(size=snapshot.dim),
            "payload": {"text": f"python write {index}", "metadata": {"index": index}},
        }
        for index in range(20)
    ]
    start = time.perf_counter()
    appended = snapshot.append(items)
    append_ms = round((time.perf_counter() - start) * 1000, 1)
    delete_keys = base_keys[:10] + [f"pyw-{index}" for index in range(10)]
    start = time.perf_counter()
    deleted = snapshot.delete_bulk(delete_keys)
    delete_ms = round((time.perf_counter() - start) * 1000, 1)

    node = node_read()
    keys_match = node["keys"] == snapshot.keys()
    deleted_absent = all(key not in node["keys"] for key in delete_keys)
    survivor_present = all(f"pyw-{index}" in node["keys"] for index in range(10, 20))
    delta_mb = round(DELTA.stat().st_size / 1e6, 3)

    compacted = node_read(compact=True)
    reloaded = load_portable(TARGET)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_count": len(base_keys),
        "appended": appended["appended"],
        "deleted": deleted["deleted"],
        "append_ms": append_ms,
        "delete_ms": delete_ms,
        "python_count": len(snapshot),
        "node_count": node["count"],
        "keys_match": keys_match,
        "deleted_absent": deleted_absent,
        "survivor_present": survivor_present,
        "delta_version": node["delta_version"],
        "delta_records": node["delta_records"],
        "delta_deletes": node["delta_deletes"],
        "delta_mb": delta_mb,
        "node_read_ms": node["read_ms"],
        "compacted": compacted["compacted"],
        "node_delta_removed": compacted["delta_removed"],
        "node_save_ms": compacted["save_ms"],
        "final_count": compacted["final_count"],
        "delta_exists_after": compacted["delta_exists"],
        "python_reload_count": reloaded.count,
        "python_reload_delta_records": reloaded.delta_records,
    }
    REPORT.write_text(f"{json.dumps(report, indent=2)}\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
