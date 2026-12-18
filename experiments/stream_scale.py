"""Streaming scale runner for the 10M shard/fanout gate.

``scale_run.py`` materializes the whole corpus and builds one ``MyceliumDB`` in
one process. That is fine at 1M and wrong at 10M. This runner reads or generates
the corpus in fixed blocks, builds one shard at a time, and computes exact
ground truth in chunks. By default, its working set is one shard plus one query
batch; ``--search-workers N`` holds one group of up to N search shards at a time.

The receipt uses the ``mycelium-scale-run@1`` schema, so
``experiments/scale_contract.py validate`` checks it like any other result.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from experiments.scale_run import (
    _code_version,
    _cpu_name,
    _file_sha256,
    _ram_gb,
    _rss_mb,
)
from mycelium.fsutil import sha256_file as _sha256_file
from mycelium.store.kv import MyceliumKV
from mycelium.store.sharding import (
    MANIFEST_SCHEMA,
    ShardSpec,
)

BLOCK = 4096


class MemoryBudgetError(RuntimeError):
    """The configured RSS budget was exceeded."""


def _synthetic_block(seed: int, start: int, stop: int, dim: int) -> np.ndarray:
    rows = []
    for block_start in range(start, stop, BLOCK):
        count = min(BLOCK, stop - block_start)
        rng = np.random.default_rng([seed, block_start])
        rows.append(rng.normal(size=(count, dim)).astype(np.float32))
    if not rows:
        return np.empty((0, dim), dtype=np.float32)
    return np.concatenate(rows)


def _synthetic_chunks(count: int, dim: int, batch: int, seed: int):
    for start in range(0, count, batch):
        stop = min(start + batch, count)
        block_start = (start // BLOCK) * BLOCK
        parts = []
        while block_start < stop:
            block_stop = min(block_start + BLOCK, count)
            block = _synthetic_block(seed, block_start, block_stop, dim)
            low = max(start, block_start) - block_start
            high = min(stop, block_stop) - block_start
            parts.append(block[low:high])
            block_start = block_stop
        yield start, np.concatenate(parts) if parts else np.empty((0, dim), np.float32)


def _hdf5_chunks(path: Path, count: int, batch: int):
    import h5py

    with h5py.File(path, "r") as handle:
        total = min(count, len(handle["train"]))
        for start in range(0, total, batch):
            stop = min(start + batch, total)
            yield start, np.asarray(handle["train"][start:stop], dtype=np.float32)


def _preflight_hdf5(
    path: Path,
    count: int | None,
    queries: int | None = None,
    k: int | None = None,
) -> tuple[int, int, int]:
    import h5py

    with h5py.File(path, "r") as handle:
        for name in ("train", "test"):
            if name not in handle:
                raise SystemExit(f"{path} needs a {name} dataset")
        train = handle["train"]
        test = handle["test"]
        if train.ndim != 2 or test.ndim != 2:
            raise SystemExit("train and test must be 2D datasets")
        full = int(train.shape[0])
        dim = int(train.shape[1])
        if full < 1 or dim < 1:
            raise SystemExit("train must have at least one row and one dimension")
        if int(test.shape[1]) != dim:
            raise SystemExit(
                f"test dim {int(test.shape[1])} does not match train dim {dim}"
            )
        total = int(count or full)
        if total < 1:
            raise SystemExit("--count must be >= 1")
        if total > full:
            raise SystemExit(f"--count {total} exceeds the corpus ({full})")
        if queries is not None:
            if queries < 1:
                raise SystemExit("--queries must be >= 1")
            if queries > int(test.shape[0]):
                raise SystemExit(
                    f"--queries {queries} exceeds test rows ({int(test.shape[0])})"
                )
        if k is not None and k < 1:
            raise SystemExit("--k must be >= 1")
        if (
            queries is not None
            and k is not None
            and total == full
            and "neighbors" in handle
        ):
            neighbors = handle["neighbors"]
            if (
                neighbors.ndim != 2
                or int(neighbors.shape[0]) < queries
                or int(neighbors.shape[1]) < k
            ):
                raise SystemExit(
                    "neighbors shape does not cover --queries and --k"
                )
    return full, dim, total


def _hdf5_query(path: Path, queries: int, k: int, count: int):
    import h5py

    with h5py.File(path, "r") as handle:
        full = len(handle["train"])
        query = np.asarray(handle["test"][:queries], dtype=np.float32)
        neighbors = None
        if count == full and "neighbors" in handle:
            neighbors = np.asarray(handle["neighbors"][:queries, :k], dtype=np.int64)
    return query, neighbors


def exact_top_k_stream(factory, query, k: int, chunk: int = 50000):
    """Exact top-k over a chunked corpus without materializing it."""
    query = np.asarray(query, dtype=np.float32)
    query_norm = np.einsum("ij,ij->i", query, query)
    best_dist = np.full((len(query), k), np.inf, dtype=np.float32)
    best_idx = np.full((len(query), k), -1, dtype=np.int64)
    for start, block in factory():
        block = np.asarray(block, dtype=np.float32)
        if not len(block):
            continue
        block_norm = np.einsum("ij,ij->i", block, block)
        distances = (
            query_norm[:, None]
            + block_norm[None, :]
            - 2.0 * (query @ block.T)
        )
        take = min(k, distances.shape[1])
        local = np.argpartition(distances, take - 1, axis=1)[:, :take]
        local_dist = np.take_along_axis(distances, local, axis=1)
        merged_dist = np.concatenate([best_dist, local_dist], axis=1)
        merged_idx = np.concatenate([best_idx, local + start], axis=1)
        keep = np.argpartition(merged_dist, k - 1, axis=1)[:, :k]
        best_dist = np.take_along_axis(merged_dist, keep, axis=1)
        best_idx = np.take_along_axis(merged_idx, keep, axis=1)
    order = np.argsort(best_dist, axis=1)
    return np.take_along_axis(best_idx, order, axis=1)


def _shard_command(
    args, number: int, worker_max_rss_mb: float | None = None
) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "experiments.stream_scale",
        "--corpus",
        str(args.corpus),
        "--count",
        str(args.count),
        "--dim",
        str(args.dim),
        "--seed",
        str(args.seed),
        "--shards",
        str(args.shards),
        "--index",
        str(args.index),
        "--batch",
        str(args.batch),
        "--root",
        str(args.root),
        "--resume",
        "--shard-worker",
        str(number),
    ]
    if args.corpus != "synthetic":
        command.extend(["--data-dir", str(args.data_dir)])
    if args.nprobe is not None:
        command.extend(["--nprobe", str(args.nprobe)])
    if getattr(args, "nlist", None) is not None:
        command.extend(["--nlist", str(args.nlist)])
    if getattr(args, "candidates", None) is not None:
        command.extend(["--candidates", str(args.candidates)])
    if args.index == "graph":
        command.extend(
            [
                "--graph-m",
                str(getattr(args, "graph_m", 16)),
                "--graph-ef-construction",
                str(getattr(args, "graph_ef_construction", 200)),
                "--graph-ef-search",
                str(getattr(args, "graph_ef_search", 128)),
            ]
        )
    if args.compact:
        command.append("--compact")
    if getattr(args, "warm_index", False):
        command.append("--warm-index")
    max_rss = (
        getattr(args, "max_rss_mb", 0)
        if worker_max_rss_mb is None
        else worker_max_rss_mb
    )
    if max_rss:
        command.extend(["--max-rss-mb", str(max_rss)])
    return command


def build_shards(args, spec: ShardSpec, dim: int, factory, only_shard: int | None = None):
    root = Path(args.root)
    resume = bool(getattr(args, "resume", False))
    if root.exists() and not resume:
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    meta_path = root / "build_meta.json"
    worker_meta_path = (
        root / f"build_meta.{only_shard}.json"
        if only_shard is not None
        else meta_path
    )
    storage = {
        "index": args.index,
        "compact": bool(args.compact),
        "fsync": False,
        "auto_flush": False,
    }
    if args.nprobe is not None:
        storage["nprobe"] = args.nprobe
    if getattr(args, "nlist", None) is not None:
        storage["nlist"] = args.nlist
    if getattr(args, "candidates", None) is not None:
        storage["candidates"] = args.candidates
    if args.index == "graph":
        storage["m"] = int(getattr(args, "graph_m", 16))
        storage["ef_construction"] = int(getattr(args, "graph_ef_construction", 200))
        storage["ef_search"] = int(getattr(args, "graph_ef_search", 128))
    entries = []
    first_meta = None
    if resume and meta_path.is_file():
        first_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    build_started = time.perf_counter()
    index_warm_s = 0.0
    max_rss = float(getattr(args, "max_rss_mb", 0) or 0)
    numbers = [only_shard] if only_shard is not None else list(range(spec.shards))
    isolated = bool(getattr(args, "isolate_shards", False)) and only_shard is None
    workers = max(1, int(getattr(args, "workers", 1)))
    if workers > 1 and not isolated:
        raise SystemExit("--workers > 1 requires --isolate-shards")
    completed: set[int] = set()
    if isolated and workers > 1:
        pending = []
        for number in numbers:
            path = root / f"shard-{number:03d}.myc"
            done_path = root / f"shard-{number:03d}.done"
            if resume and done_path.is_file() and path.is_file():
                continue
            pending.append(number)
        worker_cap = max_rss / workers if max_rss else None
        for start in range(0, len(pending), workers):
            batch = pending[start : start + workers]
            processes = []
            for number in batch:
                print(f"shard {number}: worker", flush=True)
                processes.append(
                    (
                        number,
                        subprocess.Popen(
                            _shard_command(args, number, worker_cap)
                        ),
                    )
                )
            failed = None
            for number, process in processes:
                code = process.wait()
                if code != 0 and failed is None:
                    failed = (number, code)
            if failed is not None:
                for _, process in processes:
                    if process.poll() is None:
                        process.terminate()
                for _, process in processes:
                    process.wait()
                raise MemoryBudgetError(
                    f"shard {failed[0]} worker failed with exit code {failed[1]}"
                )
            for number, _ in processes:
                done_path = root / f"shard-{number:03d}.done"
                entry = json.loads(done_path.read_text(encoding="utf-8"))
                entries.append(entry)
                index_warm_s += float(entry.get("index_warm_s", 0.0))
                completed.add(number)
                print(
                    f"shard {number}: done count={entry['count']} "
                    f"bytes={entry['bytes']} build_s={entry['build_s']}",
                    flush=True,
                )
        for entry in entries:
            worker_meta = root / f"build_meta.{entry['id']}.json"
            if not worker_meta.is_file():
                continue
            first_meta = json.loads(worker_meta.read_text(encoding="utf-8"))
            temporary_meta = root / "build_meta.parent.tmp"
            temporary_meta.write_text(
                json.dumps(first_meta, indent=2) + "\n", encoding="utf-8"
            )
            os.replace(temporary_meta, meta_path)
            break
        for worker_meta in root.glob("build_meta.*.json"):
            worker_meta.unlink(missing_ok=True)
    for number in numbers:
        if number in completed:
            continue
        path = root / f"shard-{number:03d}.myc"
        done_path = root / f"shard-{number:03d}.done"
        if resume and done_path.is_file() and path.is_file():
            entry = json.loads(done_path.read_text(encoding="utf-8"))
            entries.append(entry)
            index_warm_s += float(entry.get("index_warm_s", 0.0))
            print(f"shard {number}: resumed", flush=True)
            continue
        if isolated:
            print(f"shard {number}: worker", flush=True)
            result = subprocess.run(_shard_command(args, number))
            if result.returncode != 0:
                raise MemoryBudgetError(
                    f"shard {number} worker failed with exit code {result.returncode}"
                )
            entry = json.loads(done_path.read_text(encoding="utf-8"))
            entries.append(entry)
            index_warm_s += float(entry.get("index_warm_s", 0.0))
            print(
                f"shard {number}: done count={entry['count']} "
                f"bytes={entry['bytes']} build_s={entry['build_s']}",
                flush=True,
            )
            continue
        for suffix in ("", ".wal", ".lock"):
            Path(str(path) + suffix).unlink(missing_ok=True)
        print(f"shard {number}: building", flush=True)
        store = MyceliumKV(dim, path=path, **storage)
        if first_meta is None:
            first_meta = {"lane_visibility": store.lane_visibility}
            if store.compact:
                first_meta.update(
                    {
                        "compact_codec": store.compact_codec,
                        "compact_bits": store.compact_bits,
                        "residual_bits": store.residual_bits,
                    }
                )
            temporary_meta = root / f"build_meta.{number}.tmp"
            temporary_meta.write_text(
                json.dumps(first_meta, indent=2) + "\n", encoding="utf-8"
            )
            os.replace(temporary_meta, worker_meta_path)
        shard_started = time.perf_counter()
        keys: list[str] = []
        vectors: list = []
        for start, block in factory():
            if max_rss and _rss_mb() > max_rss:
                del store
                gc.collect()
                raise MemoryBudgetError(
                    f"memory budget exceeded during build: {_rss_mb():.0f} MB "
                    f"> {max_rss:.0f} MB"
                )
            block = np.asarray(block, dtype=np.float32)
            mask = np.fromiter(
                (
                    spec.shard_for(str(start + offset)) == number
                    for offset in range(len(block))
                ),
                dtype=bool,
                count=len(block),
            )
            if not mask.any():
                continue
            selected = block[mask]
            keys.extend(str(start + int(offset)) for offset in np.nonzero(mask)[0])
            vectors.extend(selected)
            if len(keys) >= args.batch:
                store.put_many(keys, vectors)
                keys = []
                vectors = []
        if keys:
            store.put_many(keys, vectors)
        store.flush()
        if getattr(args, "warm_index", False):
            warm_started = time.perf_counter()
            store._ensure_index()
            index = getattr(store, "_index", None)
            if index is not None and hasattr(index, "warm"):
                index.warm()
            store.flush()
            index_warm_s += time.perf_counter() - warm_started
        size = path.stat().st_size
        entry = {
            "id": number,
            "file": path.name,
            "count": len(store),
            "bytes": size,
            "build_s": round(time.perf_counter() - shard_started, 3),
            "index_warm_s": round(index_warm_s - sum(
                float(item.get("index_warm_s", 0.0)) for item in entries
            ), 3),
            "sha256": _sha256_file(path),
        }
        done_tmp = root / f"shard-{number:03d}.done.tmp"
        done_tmp.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")
        os.replace(done_tmp, done_path)
        entries.append(entry)
        print(
            f"shard {number}: done count={entry['count']} bytes={size} "
            f"build_s={entry['build_s']}",
            flush=True,
        )
        del store
        gc.collect()
    entries.sort(key=lambda item: int(item["id"]))
    storage_meta = {
        "index": args.index,
        "compact": bool(args.compact),
    }
    if args.nprobe is not None:
        storage_meta["nprobe"] = args.nprobe
    if getattr(args, "nlist", None) is not None:
        storage_meta["nlist"] = args.nlist
    if getattr(args, "candidates", None) is not None:
        storage_meta["candidates"] = args.candidates
    if first_meta:
        storage_meta.update(first_meta)
    if only_shard is not None:
        return {
            "entries": entries,
            "build_s": round(sum(float(entry.get("build_s", 0.0)) for entry in entries), 3),
            "build_wall_s": round(time.perf_counter() - build_started, 3),
            "index_warm_s": round(index_warm_s, 3),
            "snapshot_total": sum(entry["bytes"] for entry in entries),
            "manifest": None,
        }
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "spec": spec.to_dict(),
        "spec_hash": spec.spec_hash(),
        "storage": storage_meta,
        "shards": entries,
    }
    temporary = root / "manifest.tmp"
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, root / "manifest.json")
    return {
        "entries": entries,
        "build_s": round(sum(float(entry.get("build_s", 0.0)) for entry in entries), 3),
        "build_wall_s": round(time.perf_counter() - build_started, 3),
        "index_warm_s": round(index_warm_s, 3),
        "snapshot_total": sum(entry["bytes"] for entry in entries),
        "manifest": root / "manifest.json",
    }


def _search_summary(args, matches_by_query, latencies, truth, k: int, cold_start_ms):
    recalls = []
    for position in range(len(matches_by_query)):
        matches = sorted(
            matches_by_query[position], key=lambda item: (item[0], item[1])
        )
        expected = {str(int(value)) for value in truth[position][:k]}
        actual = {key for _, key, _ in matches[:k]}
        recalls.append(len(expected.intersection(actual)) / max(1, len(expected)))
    ordered = np.sort(np.asarray(latencies, dtype=float))
    elapsed = sum(latencies) / 1000
    if len(ordered):
        p50 = round(float(np.percentile(ordered, 50)), 4)
        p95 = round(float(np.percentile(ordered, 95)), 4)
        p99 = round(float(np.percentile(ordered, 99)), 4)
        max_ms = round(float(ordered[-1]), 4)
    else:
        p50 = p95 = p99 = max_ms = 0.0
    parallel = int(getattr(args, "search_workers", 1)) > 1
    batch = bool(getattr(args, "batch_queries", False))
    if parallel:
        basis = "parallel_sum_shard_batch_ms" if batch else "parallel_sum_shard_ms"
    else:
        basis = "sum_shard_batch_ms" if batch else "sum_shard_ms"
    return {
        "recall_at_10": round(float(np.mean(recalls)), 6) if recalls else 0.0,
        "qps": round(len(matches_by_query) / max(elapsed, 1e-9), 2),
        "p50_ms": p50,
        "p95_ms": p95,
        "p99_ms": p99,
        "max_ms": max_ms,
        "cold_start_ms": round(cold_start_ms, 4),
        "latency_basis": basis,
    }


def _search_kwargs_for(args, store):
    kwargs = {}
    if args.nprobe is not None and store.index_name in ("ivf", "e8ivf"):
        kwargs["nprobe"] = int(args.nprobe)
    if store.index_name == "graph":
        kwargs["ef_search"] = int(getattr(args, "graph_ef_search", 128))
    if (
        getattr(args, "candidates", None) is not None
        and store.index_name in ("ivf", "e8ivf")
    ):
        kwargs["candidates"] = int(args.candidates)
    return kwargs


def _load_store(args, path):
    if getattr(args, "graph_index_only", False):
        return MyceliumKV.load(path, load_vectors=False)
    return MyceliumKV.load(path)


def _parallel_search_shards(args, entries, query, truth, k: int):
    """Search shards in bounded-residency groups.

    ``search_workers`` is both the group size and the thread cap. Only one
    group is resident, so a 10M graph search can fan out without loading every
    shard at once. GC is paused during timed search to avoid multi-shard
    collection pauses.
    """
    root = Path(args.root)
    max_rss = float(getattr(args, "max_rss_mb", 0) or 0)
    workers = max(1, int(getattr(args, "search_workers", 1)))
    matches_by_query = [[] for _ in query]
    latencies = [0.0] * len(query)
    cold_start_ms = 0.0
    for group_start in range(0, len(entries), workers):
        group = entries[group_start : group_start + workers]
        stores = []
        store = None
        gc_was_enabled = gc.isenabled()
        try:
            for offset, entry in enumerate(group):
                store = _load_store(args, root / entry["file"])
                store.auto_flush = False
                if getattr(args, "warmup", False):
                    started = time.perf_counter()
                    store.warm_search()
                    cold_start_ms += (time.perf_counter() - started) * 1000
                stores.append(store)
                if max_rss and _rss_mb() > max_rss:
                    raise MemoryBudgetError(
                        "memory budget exceeded while loading shards: "
                        f"{_rss_mb():.0f} MB > {max_rss:.0f} MB"
                    )
            if getattr(args, "warmup", False) and len(query):
                started = time.perf_counter()
                for store in stores:
                    store.nearest(query[0], k=k, **_search_kwargs_for(args, store))
                cold_start_ms += (time.perf_counter() - started) * 1000
            gc.disable()
            with ThreadPoolExecutor(max_workers=min(workers, len(stores))) as pool:
                if getattr(args, "batch_queries", False):
                    started = time.perf_counter()
                    futures = [
                        pool.submit(
                            store.nearest_batch,
                            query,
                            k=k,
                            **_search_kwargs_for(args, store),
                        )
                        for store in stores
                    ]
                    for offset, future in enumerate(futures):
                        number = group_start + offset
                        for position, matches in enumerate(future.result()):
                            for match in matches:
                                matches_by_query[position].append(
                                    (match.distance, match.key, number)
                                )
                    per_query_ms = (
                        (time.perf_counter() - started) * 1000 / max(1, len(query))
                    )
                    for position in range(len(query)):
                        latencies[position] += per_query_ms
                else:
                    for position, vector in enumerate(query):
                        started = time.perf_counter()
                        futures = [
                            pool.submit(
                                store.nearest,
                                vector,
                                k=k,
                                **_search_kwargs_for(args, store),
                            )
                            for store in stores
                        ]
                        for offset, future in enumerate(futures):
                            number = group_start + offset
                            for match in future.result():
                                matches_by_query[position].append(
                                    (match.distance, match.key, number)
                                )
                        latencies[position] += (time.perf_counter() - started) * 1000
                        if max_rss and _rss_mb() > max_rss:
                            raise MemoryBudgetError(
                                "memory budget exceeded during search: "
                                f"{_rss_mb():.0f} MB > {max_rss:.0f} MB"
                            )
        finally:
            if gc_was_enabled:
                gc.enable()
            del store
            del stores
            gc.collect()
    return _search_summary(args, matches_by_query, latencies, truth, k, cold_start_ms)


def search_shards(args, entries, query, truth, k: int):
    if max(1, int(getattr(args, "search_workers", 1))) > 1:
        return _parallel_search_shards(args, entries, query, truth, k)
    root = Path(args.root)
    matches_by_query = [[] for _ in query]
    latencies = [0.0] * len(query)
    cold_start_ms = 0.0
    max_rss = float(getattr(args, "max_rss_mb", 0) or 0)
    for number, entry in enumerate(entries):
        store = _load_store(args, root / entry["file"])
        store.auto_flush = False
        if getattr(args, "warmup", False):
            warm_started = time.perf_counter()
            store.warm_search()
            cold_start_ms += (time.perf_counter() - warm_started) * 1000
        search_kwargs = {}
        if args.nprobe is not None and store.index_name in ("ivf", "e8ivf"):
            search_kwargs["nprobe"] = int(args.nprobe)
        if store.index_name == "graph":
            search_kwargs["ef_search"] = int(
                getattr(args, "graph_ef_search", 128)
            )
        if (
            getattr(args, "candidates", None) is not None
            and store.index_name in ("ivf", "e8ivf")
        ):
            search_kwargs["candidates"] = int(args.candidates)
        if getattr(args, "batch_queries", False):
            started = time.perf_counter()
            results = store.nearest_batch(query, k=k, **search_kwargs)
            per_query_ms = (time.perf_counter() - started) * 1000 / max(1, len(query))
            for position, matches in enumerate(results):
                for match in matches:
                    matches_by_query[position].append(
                        (match.distance, match.key, number)
                    )
                latencies[position] += per_query_ms
        else:
            for position, vector in enumerate(query):
                started = time.perf_counter()
                for match in store.nearest(vector, k=k, **search_kwargs):
                    matches_by_query[position].append(
                        (match.distance, match.key, number)
                    )
                latencies[position] += (time.perf_counter() - started) * 1000
        del store
        gc.collect()
        if max_rss and _rss_mb() > max_rss:
            raise MemoryBudgetError(
                f"memory budget exceeded during search: {_rss_mb():.0f} MB "
                f"> {max_rss:.0f} MB"
            )
    return _search_summary(args, matches_by_query, latencies, truth, k, cold_start_ms)


def run_shard_worker(args) -> int:
    if args.corpus == "synthetic":
        dim = int(args.dim)
        count = int(args.count)
        factory = lambda: _synthetic_chunks(count, dim, args.batch, args.seed)
    else:
        path = Path(args.data_dir)
        _, dim, count = _preflight_hdf5(path, args.count)
        factory = lambda: _hdf5_chunks(path, count, args.batch)
    spec = ShardSpec(dim, int(args.shards))
    build_shards(args, spec, dim, factory, only_shard=int(args.shard_worker))
    return 0


def run(args) -> dict:
    failures = []
    if args.corpus == "synthetic":
        dim = int(args.dim)
        count = int(args.count)
        query = _synthetic_block(args.seed + 1, 0, args.queries, dim)
        truth = None
        corpus = {
            "name": "synthetic-gaussian",
            "dim": dim,
            "count": count,
            "synthetic": True,
            "seed": int(args.seed),
        }
        factory = lambda: _synthetic_chunks(count, dim, args.batch, args.seed)
    else:
        path = Path(args.data_dir)
        if not path.is_file():
            raise SystemExit(f"streaming loader needs an HDF5 file: {path}")
        full, dim, count = _preflight_hdf5(
            path, args.count, args.queries, args.k
        )
        query, truth = _hdf5_query(path, args.queries, args.k, count)
        corpus = {
            "name": args.corpus if count == full else f"{args.corpus}-subset",
            "dim": dim,
            "count": count,
            "synthetic": False,
            "sha256": _file_sha256(path),
        }
        if count != full:
            corpus["subset"] = True
        factory = lambda: _hdf5_chunks(path, count, args.batch)

    spec = ShardSpec(dim, int(args.shards))
    truth_started = time.perf_counter()
    if truth is None:
        truth = exact_top_k_stream(factory, query, args.k, args.exact_chunk)
    truth_s = round(time.perf_counter() - truth_started, 3)

    metrics = {
        "recall_at_10": 0.0,
        "qps": 0.0,
        "p50_ms": 0.0,
        "p95_ms": 0.0,
        "p99_ms": 0.0,
        "max_ms": 0.0,
        "cold_start_ms": 0.0,
        "rss_mb": _rss_mb(),
        "build_s": 0.0,
        "index_bytes": 0,
        "bytes_per_query": 0.0,
        "bytes_basis": "full_snapshot_key_hash",
        "latency_basis": "sum_shard_ms",
    }
    entries = []
    build = {"build_s": 0.0, "build_wall_s": 0.0, "index_warm_s": 0.0, "snapshot_total": 0}
    try:
        build = build_shards(args, spec, dim, factory)
        entries = build["entries"]
        found = search_shards(args, build["entries"], query, truth, args.k)
        metrics.update(found)
        metrics.update(
            {
                "rss_mb": _rss_mb(),
                "build_s": build["build_s"],
                "build_wall_s": build.get("build_wall_s", build["build_s"]),
                "index_bytes": int(build["snapshot_total"]),
                "bytes_per_query": float(build["snapshot_total"]),
                "index_warm_s": build["index_warm_s"],
                "count": count,
            }
        )
        max_rss = float(getattr(args, "max_rss_mb", 0) or 0)
        if max_rss and _rss_mb() > max_rss:
            raise MemoryBudgetError(
                f"memory budget exceeded after search: {_rss_mb():.0f} MB "
                f"> {max_rss:.0f} MB"
            )
    except MemoryBudgetError as error:
        failures.append(
            {"stage": "run", "code": "memory_budget", "error": str(error)}
        )

    receipt = {
        "schema": "mycelium-scale-run@1",
        "code_version": _code_version(),
        "corpus": corpus,
        "lane": f"{args.index}.{'compact' if args.compact else 'exact'}",
        "index": args.index,
        "hardware": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
            "disk": "unknown",
        },
        "runtime": {
            "python": platform.python_version(),
            "native": os.environ.get("MYCELIUM_NATIVE", "auto"),
            "node": None,
        },
        "metrics": metrics,
        "config": {
            "stream": True,
            "shards": int(args.shards),
            "index": args.index,
            "nprobe": args.nprobe,
            "nlist": getattr(args, "nlist", None),
            "candidates": getattr(args, "candidates", None),
            "k": args.k,
            "queries": len(query),
            "count": count,
            "batch": args.batch,
            "compact": bool(args.compact),
            "warm_index": bool(getattr(args, "warm_index", False)),
            "resume": bool(getattr(args, "resume", False)),
            "isolate_shards": bool(getattr(args, "isolate_shards", False)),
            "workers": int(getattr(args, "workers", 1)),
            "search_workers": int(getattr(args, "search_workers", 1)),
            "warmup": bool(getattr(args, "warmup", False)),
            "batch_queries": bool(getattr(args, "batch_queries", False)),
            "graph_index_only": bool(getattr(args, "graph_index_only", False)),
            "exact_chunk": args.exact_chunk,
        },
        "shards": entries,
        "truth_s": truth_s,
        "failures": failures,
    }
    if args.index == "graph":
        receipt["config"]["graph"] = {
            "m": int(getattr(args, "graph_m", 16)),
            "ef_construction": int(getattr(args, "graph_ef_construction", 200)),
            "ef_search": int(getattr(args, "graph_ef_search", 128)),
        }
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus",
        choices=["synthetic", "sift1m", "sift10m", "deep10m"],
        default="synthetic",
    )
    parser.add_argument("--data-dir", default="/workspace/data/sift-128-euclidean.hdf5")
    parser.add_argument("--count", type=int, default=10_000_000)
    parser.add_argument("--dim", type=int, default=128)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--shards", type=int, default=4)
    parser.add_argument(
        "--index",
        default="e8ivf",
        choices=["auto", "flat", "ivf", "e8ivf", "graph"],
    )
    parser.add_argument("--graph-m", type=int, default=16)
    parser.add_argument("--graph-ef-construction", type=int, default=200)
    parser.add_argument("--graph-ef-search", type=int, default=128)
    parser.add_argument("--nprobe", type=int)
    parser.add_argument("--nlist", type=int)
    parser.add_argument("--candidates", type=int)
    parser.add_argument("--batch", type=int, default=10000)
    parser.add_argument("--exact-chunk", type=int, default=50000)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--warm-index", action="store_true")
    parser.add_argument(
        "--warmup",
        action="store_true",
        help="warm each shard before timing and record cold_start_ms",
    )
    parser.add_argument(
        "--batch-queries",
        action="store_true",
        help="search all queries per shard in one batch call",
    )
    parser.add_argument(
        "--graph-index-only",
        action="store_true",
        help="load graph index blobs without vectors (requires --index graph; search only)",
    )
    parser.add_argument("--max-rss-mb", type=float, default=0.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--isolate-shards", action="store_true")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="parallel isolated shard workers (requires --isolate-shards)",
    )
    parser.add_argument(
        "--search-workers",
        type=int,
        default=1,
        help="parallel fanout workers and resident shard group size (default 1)",
    )
    parser.add_argument("--shard-worker", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--root", default="labs/data/stream-shards")
    parser.add_argument("--out", default="labs/data/stream_scale.json")
    args = parser.parse_args(argv)
    if args.search_workers < 1:
        parser.error("--search-workers must be at least 1")
    if args.graph_index_only and args.index != "graph":
        parser.error("--graph-index-only requires --index graph")
    if args.shard_worker is not None:
        return run_shard_worker(args)
    receipt = run(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    metrics = receipt["metrics"]
    print(
        f"{receipt['corpus']['name']} {receipt['corpus']['count']} vectors "
        f"{receipt['config']['shards']} shards recall@10="
        f"{metrics['recall_at_10']:.4f} p50={metrics['p50_ms']:.2f}ms "
        f"qps={metrics['qps']:.1f} -> {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
