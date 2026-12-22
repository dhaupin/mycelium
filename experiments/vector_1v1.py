"""One vector workload against real vector engines.

The same SIFT1M slice is loaded into Mycelium, pgvector, and Qdrant, then
queried for the same top-10. Each engine reports build time, on-disk bytes,
recall against exact squared-L2 truth, and the p50/p95/p99 latency and QPS of
a sequential query loop, so a latency win cannot hide a wrong neighbour set.

    python -m experiments.vector_1v1 --vectors 200000 --queries 200

The server legs need `pgvector-real` (port 5433) and `qdrant-real`
(port 6333); `--engines` selects a subset.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np

DIM = 128
K = 10
PG_DSN = "host=127.0.0.1 port=5433 user=postgres password=mycelium dbname=bench"
QDRANT_URL = "http://127.0.0.1:6333"
COLLECTION = "sift_1v1"


def load_corpus(path: str, vectors: int, queries: int):
    import h5py

    with h5py.File(path, "r") as handle:
        base = np.asarray(handle["train"][:vectors], dtype=np.float32)
        probes = np.asarray(handle["test"][:queries], dtype=np.float32)
    return base, probes


def exact_truth(base: np.ndarray, probes: np.ndarray, k: int = K, chunk: int = 20000):
    """Squared-L2 top-k over the base set, in bounded chunks."""
    out = np.empty((len(probes), k), dtype=np.int64)
    base_norm = (base.astype(np.float64) ** 2).sum(axis=1)
    for start in range(0, len(probes), 256):
        block = probes[start : start + 256].astype(np.float64)
        block_norm = (block**2).sum(axis=1)
        best = np.full((len(block), k), np.inf)
        best_ids = np.zeros((len(block), k), dtype=np.int64)
        for offset in range(0, len(base), chunk):
            part = base[offset : offset + chunk].astype(np.float64)
            distances = block_norm[:, None] + base_norm[None, offset : offset + chunk] - 2 * block @ part.T
            take = min(k, distances.shape[1])
            local = np.argpartition(distances, take - 1, axis=1)[:, :take]
            local.sort(axis=1)
            merged = np.concatenate([best, np.take_along_axis(distances, local, axis=1)], axis=1)
            merged_ids = np.concatenate([best_ids, local + offset], axis=1)
            order = np.argsort(merged, axis=1)[:, :k]
            best = np.take_along_axis(merged, order, axis=1)
            best_ids = np.take_along_axis(merged_ids, order, axis=1)
        out[start : start + len(block)] = best_ids
    return out


def timed_queries(probes, search, warmup: int = 5):
    """Run a few warm-up queries, then time the rest one at a time."""
    found = []
    seconds = []
    for position, probe in enumerate(probes):
        mark = time.perf_counter()
        hits = search(probe)
        elapsed = time.perf_counter() - mark
        if position < warmup:
            continue
        found.append(hits)
        seconds.append(elapsed)
    return found, seconds, min(warmup, len(probes))


def recall(found: np.ndarray, truth: np.ndarray) -> float:
    hits = 0
    total = 0
    for row, expected in zip(found, truth):
        hits += len(set(int(value) for value in row) & set(int(value) for value in expected))
        total += len(expected)
    return hits / total if total else 0.0


def latency(seconds: list[float]) -> dict:
    ordered = sorted(seconds)
    def at(fraction: float) -> float:
        index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
        return ordered[index] * 1000.0
    return {
        "p50_ms": round(at(0.50), 3),
        "p95_ms": round(at(0.95), 3),
        "p99_ms": round(at(0.99), 3),
        "mean_ms": round(statistics.fmean(seconds) * 1000.0, 3),
        "qps": round(len(seconds) / sum(seconds), 2) if sum(seconds) else 0.0,
    }


# --- mycelium -------------------------------------------------------------


def run_mycelium(base, probes, truth, index: str, nprobe: int, workdir: Path) -> dict:
    from mycelium import MyceliumDB

    path = workdir / f"mycelium-{index}-{nprobe}.npz"
    keys = [f"v{number:08d}" for number in range(len(base))]
    started = time.perf_counter()
    db = MyceliumDB.open(
        path,
        dim=DIM,
        index=index,
        nprobe=nprobe,
        compact=True,
        auto_flush=False,
    )
    try:
        for start in range(0, len(base), 20000):
            block = base[start : start + 20000]
            db.put_many(
                keys[start : start + 20000],
                block,
                [{"id": start + offset} for offset in range(len(block))],
            )
        db.flush()
        build_seconds = time.perf_counter() - started
        bytes_on_disk = path.stat().st_size
        found, seconds, skipped = timed_queries(
            probes,
            lambda probe: [int(match.payload["id"]) for match in db.search(probe, k=K)],
        )
        stats = db.stats()
    finally:
        db.close()
    return {
        "engine": f"mycelium:{index}:nprobe={nprobe}",
        "build_seconds": round(build_seconds, 2),
        "bytes": bytes_on_disk,
        "recall_at_10": round(recall(np.asarray(found), truth[skipped:]), 4),
        **latency(seconds),
        "index": index,
        "nprobe": nprobe,
        "rows": len(base),
        "detail": {"index_ready": stats.get("index_ready"), "scanned": stats.get("scanned")},
    }


# --- pgvector -------------------------------------------------------------


def run_pgvector(base, probes, truth, ef_search: int, m: int, workdir: Path) -> dict:
    import psycopg

    with psycopg.connect(PG_DSN, autocommit=True) as conn:
        cur = conn.cursor()
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute("DROP TABLE IF EXISTS sift")
        cur.execute("CREATE TABLE sift (id integer PRIMARY KEY, embedding vector(128))")
        started = time.perf_counter()
        with cur.copy("COPY sift (id, embedding) FROM STDIN") as copy:
            for start in range(0, len(base), 5000):
                block = base[start : start + 5000]
                for offset, row in enumerate(block):
                    copy.write_row((start + offset, "[" + ",".join(f"{value:.6f}" for value in row) + "]"))
        load_seconds = time.perf_counter() - started
        started = time.perf_counter()
        cur.execute(
            f"CREATE INDEX sift_hnsw ON sift USING hnsw (embedding vector_l2_ops) WITH (m = {m}, ef_construction = 200)"
        )
        index_seconds = time.perf_counter() - started
        cur.execute("SELECT pg_total_relation_size('sift'), pg_relation_size('sift_hnsw')")
        total_bytes, index_bytes = cur.fetchone()
        cur.execute(f"SET hnsw.ef_search = {ef_search}")
        def search(probe):
            literal = "[" + ",".join(f"{value:.6f}" for value in probe) + "]"
            cur.execute(
                "SELECT id FROM sift ORDER BY embedding <-> %s::vector LIMIT %s",
                (literal, K),
            )
            return [int(row[0]) for row in cur.fetchall()]

        found, seconds, skipped = timed_queries(probes, search)
    return {
        "engine": f"pgvector:hnsw:m={m}:ef_search={ef_search}",
        "build_seconds": round(load_seconds + index_seconds, 2),
        "load_seconds": round(load_seconds, 2),
        "index_seconds": round(index_seconds, 2),
        "bytes": int(total_bytes),
        "index_bytes": int(index_bytes),
        "recall_at_10": round(recall(np.asarray(found), truth[skipped:]), 4),
        **latency(seconds),
        "rows": len(base),
    }


# --- qdrant ---------------------------------------------------------------


def run_qdrant(base, probes, truth, hnsw_ef: int, m: int, workdir: Path) -> dict:
    from qdrant_client import QdrantClient, models

    client = QdrantClient(url=QDRANT_URL, timeout=1800)
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config=models.VectorParams(size=DIM, distance=models.Distance.EUCLID),
        hnsw_config=models.HnswConfigDiff(m=m, ef_construct=200),
        # One segment, indexed as soon as it holds a vector. The default
        # threshold leaves an appendable segment unindexed, and an unindexed
        # search is a brute-force scan that would flatter the latency number.
        optimizers_config=models.OptimizersConfigDiff(
            indexing_threshold=1, default_segment_number=1, max_optimization_threads=1
        ),
    )
    started = time.perf_counter()
    for offset in range(0, len(base), 10000):
        block = base[offset : offset + 10000]
        client.upsert(
            COLLECTION,
            points=models.Batch(
                ids=list(range(offset, offset + len(block))),
                vectors=block.tolist(),
                payloads=[{"id": offset + position} for position in range(len(block))],
            ),
            wait=True,
        )
    upload_seconds = time.perf_counter() - started
    deadline = time.time() + 3600
    info = client.get_collection(COLLECTION)
    while time.time() < deadline:
        info = client.get_collection(COLLECTION)
        indexed = info.indexed_vectors_count or 0
        if indexed >= (info.points_count or 0) and info.status == "green":
            break
        time.sleep(5)
    index_seconds = time.perf_counter() - started - upload_seconds

    def search(probe):
        hits = client.query_points(
            COLLECTION,
            query=probe.tolist(),
            limit=K,
            search_params=models.SearchParams(hnsw_ef=hnsw_ef),
            with_payload=True,
        ).points
        return [int(hit.payload["id"]) for hit in hits]

    found, seconds, skipped = timed_queries(probes, search)
    client.close()
    return {
        "engine": f"qdrant:hnsw:m={m}:hnsw_ef={hnsw_ef}",
        "build_seconds": round(upload_seconds + index_seconds, 2),
        "upload_seconds": round(upload_seconds, 2),
        "index_seconds": round(index_seconds, 2),
        "recall_at_10": round(recall(np.asarray(found), truth[skipped:]), 4),
        **latency(seconds),
        "rows": len(base),
        "detail": {
            "indexed_vectors": int(info.indexed_vectors_count or 0),
            "points": int(info.points_count or 0),
            "segments": int(info.segments_count or 0),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="/tmp/sift-128-euclidean.hdf5")
    parser.add_argument("--vectors", type=int, default=200000)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument(
        "--engines",
        nargs="+",
        default=["mycelium", "pgvector", "qdrant"],
        choices=["mycelium", "pgvector", "qdrant"],
    )
    parser.add_argument("--mycelium-index", default="e8ivf")
    parser.add_argument("--mycelium-nprobe", type=int, nargs="+", default=[8])
    parser.add_argument("--ef-search", type=int, nargs="+", default=[40])
    parser.add_argument("--hnsw-m", type=int, default=16)
    parser.add_argument("--hnsw-ef", type=int, nargs="+", default=[64])
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    if not os.path.exists(args.data):
        print(f"missing corpus: {args.data}")
        return 2
    base, probes = load_corpus(args.data, args.vectors, args.queries)
    print(f"corpus: {len(base)} x {DIM}, {len(probes)} queries", flush=True)
    truth = exact_truth(base, probes)
    workdir = Path(tempfile.mkdtemp(prefix="vector-1v1-"))
    runs = []
    try:
        if "mycelium" in args.engines:
            for nprobe in args.mycelium_nprobe:
                print(f"[mycelium] index={args.mycelium_index} nprobe={nprobe}", flush=True)
                runs.append(run_mycelium(base, probes, truth, args.mycelium_index, nprobe, workdir))
                print(f"  {runs[-1]}", flush=True)
        if "pgvector" in args.engines:
            for ef in args.ef_search:
                print(f"[pgvector] m={args.hnsw_m} ef_search={ef}", flush=True)
                runs.append(run_pgvector(base, probes, truth, ef, args.hnsw_m, workdir))
                print(f"  {runs[-1]}", flush=True)
        if "qdrant" in args.engines:
            for ef in args.hnsw_ef:
                print(f"[qdrant] m={args.hnsw_m} hnsw_ef={ef}", flush=True)
                runs.append(run_qdrant(base, probes, truth, ef, args.hnsw_m, workdir))
                print(f"  {runs[-1]}", flush=True)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    receipt = {
        "format": "mycelium-vector-1v1@1",
        "corpus": {"path": args.data, "vectors": len(base), "dim": DIM, "queries": len(probes), "k": K},
        "runs": runs,
    }
    if args.out:
        Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
