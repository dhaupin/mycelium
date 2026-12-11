"""T45: benchmark the installed package surface, not the research tree."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB, __version__

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/package_vslice_report.json"
DIM = 64
COUNT = 512


def ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def main() -> None:
    import_start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-c", "import mycelium"],
        capture_output=True,
        text=True,
        check=True,
    )
    import_ms = ms(import_start)
    optional_loaded = subprocess.run(
        [sys.executable, "-c", "import mycelium, sys; print(any(m == 'experiments' or m.startswith('scipy') for m in sys.modules))"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip() == "True"

    rng = np.random.default_rng(45)
    vectors = rng.normal(size=(COUNT, DIM))
    keys = [f"pkg-{index:03d}" for index in range(COUNT)]
    with tempfile.TemporaryDirectory(prefix="mycelium-pkg-") as temporary:
        work = Path(temporary)
        open_start = time.perf_counter()
        db = MyceliumDB.open(work / "db.npz", dim=DIM, compact=True, auto_flush=False)
        open_ms = ms(open_start)
        put_start = time.perf_counter()
        db.put_many(keys, vectors, [{"i": index} for index in range(COUNT)])
        put_ms = ms(put_start)
        search_start = time.perf_counter()
        hits = [db.search(vectors[index], k=3) for index in range(50)]
        search_ms = round(ms(search_start) / 50, 3)
        flush_start = time.perf_counter()
        db.flush()
        flush_ms = ms(flush_start)
        export_start = time.perf_counter()
        export = db.export_portable(work / "db.mycs")
        export_ms = ms(export_start)
        db.close()
        top_ok = all(hit and hit[0].key == keys[index] for index, hit in enumerate(hits))
        report = {
            "schema": "mycelium-package-vslice@1",
            "version": __version__,
            "import_ms": import_ms,
            "optional_loaded": optional_loaded,
            "dim": DIM,
            "count": COUNT,
            "open_ms": open_ms,
            "put_batch_ms": put_ms,
            "search_ms_avg": search_ms,
            "flush_ms": flush_ms,
            "export_ms": export_ms,
            "portable_mb": export["file_mb"],
            "top3_self_hit": top_ok,
            "public_api": ["MyceliumDB", "MyceliumKV", "LaneSpec", "SearchSpec"],
        }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
