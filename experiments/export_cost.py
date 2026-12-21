"""Measure what a portable export pays to reload its snapshot.

``export_portable`` flushes and then loads the snapshot from disk before writing
the artifact. Writing the handle's own store instead is 1.9x faster on 1M rows,
but it is not wired: the two paths disagree on the codec fit parameters they
declare, so the artifact bytes differ. This harness measures the cost and pins
that difference for the follow-up task.

    python -m experiments.export_cost --count 200000 --dim 64
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import resource
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB
from mycelium.portable import export_snapshot, export_store
from mycelium.portable4 import parse_snapshot
from mycelium.store.kv import MyceliumKV


def _peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build(path: Path, count: int, dim: int, seed: int) -> MyceliumDB:
    rng = np.random.default_rng(seed)
    db = MyceliumDB.open(
        path, dim=dim, index="flat", compact=True, log=False, fsync=False
    )
    step = 10_000
    for start in range(0, count, step):
        stop = min(start + step, count)
        keys = [f"k{number:08d}" for number in range(start, stop)]
        vectors = rng.standard_normal((stop - start, dim))
        payloads = [{"n": number, "bucket": number % 97} for number in range(start, stop)]
        db.put_many(keys, vectors, payloads)
    db.flush()
    return db


def measure(count: int, dim: int, seed: int, root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    source = root / "export-cost.npz"
    created = "2026-12-21T00:00:00+00:00"
    reloaded = root / "reload.mycs4"
    direct = root / "direct.mycs4"

    started = time.perf_counter()
    db = build(source, count, dim, seed)
    build_s = time.perf_counter() - started
    try:
        # The candidate path: the handle that wrote the data exports its own
        # store, so nothing is loaded from disk again.
        started = time.perf_counter()
        detail = export_store(db.store, direct, fsync=False, created=created, format="mycs4")
        direct_s = time.perf_counter() - started
    finally:
        db.close()
    peak_direct = _peak_rss_mb()

    # The shipped path: reload the snapshot, then export.
    started = time.perf_counter()
    export_snapshot(source, reloaded, fsync=False, created=created, format="mycs4")
    reload_s = time.perf_counter() - started
    peak_reload = _peak_rss_mb()

    load_started = time.perf_counter()
    MyceliumKV.load(source, fsync=False)
    reload_load_only_s = time.perf_counter() - load_started

    reloaded_manifest, reloaded_codes = parse_snapshot(reloaded)
    direct_manifest, direct_codes = parse_snapshot(direct)
    return {
        "count": count,
        "dim": dim,
        "source_bytes": source.stat().st_size,
        "artifact_bytes": direct.stat().st_size,
        "build_seconds": round(build_s, 3),
        "reload_path_seconds": round(reload_s, 3),
        "reload_path_load_only_seconds": round(reload_load_only_s, 3),
        "direct_path_seconds": round(direct_s, 3),
        "speedup": round(reload_s / direct_s, 2) if direct_s else None,
        "peak_rss_direct_mb": round(peak_direct, 1),
        "peak_rss_reload_mb": round(peak_reload, 1),
        "same_bytes": _digest(reloaded) == _digest(direct),
        "same_codes": reloaded_codes == direct_codes,
        "same_fit": reloaded_manifest["base_center"] == direct_manifest["base_center"]
        and reloaded_manifest["base_scale"] == direct_manifest["base_scale"],
        "records": detail["count"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--root", default=None, help="working directory")
    parser.add_argument("--out", default="labs/data/export_cost.json")
    args = parser.parse_args(argv)

    root = Path(args.root) if args.root else Path(".agent_tmp/export-cost")
    result = measure(args.count, args.dim, args.seed, root)
    receipt = {
        "tool": "mycelium-export-cost@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "host": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": None,
        },
        "result": result,
    }
    try:
        import os

        receipt["host"]["cpu_count"] = os.cpu_count()
    except Exception:  # pragma: no cover - host detail only
        pass

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")

    print(
        f"{result['count']} x {result['dim']}: reload {result['reload_path_seconds']}s "
        f"-> direct {result['direct_path_seconds']}s ({result['speedup']}x); "
        f"same bytes={result['same_bytes']}, same codes={result['same_codes']}, "
        f"same fit={result['same_fit']}"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
