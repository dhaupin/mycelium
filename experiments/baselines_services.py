"""pgvector and Qdrant baselines under the S2 contract.

Both services run in local containers. The harness loads SIFT1M, builds an
index, tunes on the disjoint query slice, and measures the evaluation slice.

    sudo docker run -d --name mycelium-pg -e POSTGRES_PASSWORD=mycelium \
      -e POSTGRES_DB=mycelium -p 5433:5432 pgvector/pgvector:pg17
    sudo docker run -d --name mycelium-qdrant -p 6333:6333 \
      qdrant/qdrant:latest
    python -m experiments.baselines_services --engines pgvector qdrant
"""

from __future__ import annotations

import argparse
import json
import platform
import struct
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np

from experiments.baselines import (
    _code_version,
    _cpu_name,
    _load,
    _metrics,
    _ram_gb,
    _sha256,
)
from experiments.scale_run import exact_top_k

PG_DSN = "postgresql://postgres:mycelium@localhost:5433/mycelium"
QDRANT = "http://localhost:6333"
PG_CONTAINER = "mycelium-pg"
QDRANT_CONTAINER = "mycelium-qdrant"


def _docker(*args: str) -> str:
    return subprocess.check_output(
        ["sudo", "docker", *args], text=True, stderr=subprocess.STDOUT
    ).strip()


def _parse_mem_usage(usage: str) -> float | None:
    raw = usage.split("/", 1)[0].strip()
    for suffix, scale in (("GiB", 1024.0), ("MiB", 1.0), ("KiB", 1 / 1024.0)):
        if raw.endswith(suffix):
            return round(float(raw[: -len(suffix)]) * scale, 1)
    return None


def _container_mem_mb(name: str) -> float | None:
    try:
        usage = _docker("stats", "--no-stream", "--format", "{{.MemUsage}}", name)
    except (OSError, subprocess.CalledProcessError):
        return None
    return _parse_mem_usage(usage)


def _container_disk_bytes(name: str, path: str) -> int | None:
    try:
        output = _docker("exec", name, "du", "-sb", path)
    except (OSError, subprocess.CalledProcessError):
        return None
    try:
        return int(output.split()[0])
    except (IndexError, ValueError):
        return None


def _http(method: str, path: str, body: dict | None = None, timeout: float = 120.0):
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
    request = urllib.request.Request(
        QDRANT + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def _copy_header() -> bytes:
    return b"PGCOPY\n\xff\r\n\x00" + struct.pack(">II", 0, 0)


def _copy_row(identifier: int, vector: np.ndarray) -> bytes:
    dim = len(vector)
    payload = struct.pack(">HH", dim, 0) + vector.astype(">f4").tobytes()
    return (
        struct.pack(">h", 2)
        + struct.pack(">i", 4)
        + struct.pack(">i", identifier)
        + struct.pack(">i", len(payload))
        + payload
    )


def _pg_load(cur, base: np.ndarray, batch: int = 10000) -> float:
    started = time.perf_counter()
    with cur.copy("COPY items (id, embedding) FROM STDIN WITH (FORMAT binary)") as copy:
        copy.write(_copy_header())
        for start in range(0, len(base), batch):
            stop = min(start + batch, len(base))
            rows = [
                _copy_row(start + offset, vector)
                for offset, vector in enumerate(base[start:stop])
            ]
            copy.write(b"".join(rows))
        copy.write(struct.pack(">h", -1))
    return round(time.perf_counter() - started, 3)


def _pg_latencies(cur, queries: np.ndarray, k: int):
    values = []
    out = np.empty((len(queries), k), dtype=np.int64)
    for position, vector in enumerate(queries):
        started = time.perf_counter()
        cur.execute(
            "SELECT id FROM items ORDER BY embedding <-> %s LIMIT %s",
            (vector, k),
        )
        rows = cur.fetchall()
        values.append((time.perf_counter() - started) * 1000.0)
        ids = [int(row[0]) for row in rows]
        out[position, : len(ids)] = ids
    return np.asarray(values), out


def _pg_tune(cur, kind: str, tune_q, tune_truth, k: int, target: float):
    candidates = (
        [1, 2, 4, 8, 16, 32, 64, 128, 256]
        if kind == "ivfflat"
        else [16, 32, 64, 128, 256, 512]
    )
    best = None
    trials = []
    for value in candidates:
        cur.execute(f"SET {kind}.{'probes' if kind == 'ivfflat' else 'ef_search'} = {value}")
        cur.execute(
            "SELECT id FROM items ORDER BY embedding <-> %s LIMIT %s",
            (tune_q[0], k),
        )
        latencies, actual = _pg_latencies(cur, tune_q, k)
        metrics = _metrics(latencies, actual, tune_truth, k)
        row = {"value": value, **metrics}
        trials.append(row)
        if metrics["recall_at_10"] >= target:
            if best is None or metrics["p50_ms"] < best[0]["p50_ms"]:
                best = (row, value)
    if best is None:
        row = max(trials, key=lambda item: (item["recall_at_10"], -item["p50_ms"]))
        best = (row, row["value"])
    return {"selected": best[0], "trials": trials, "target_recall": target}, best[1]


def run_pgvector(args, base, eval_q, eval_truth, tune_q, tune_truth, corpus, hardware):
    import psycopg
    from pgvector.psycopg import register_vector

    conn = psycopg.connect(PG_DSN, autocommit=True)
    with conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        extension = cur.fetchone()[0]
        cur.execute("DROP TABLE IF EXISTS items")
        cur.execute(
            f"CREATE TABLE items (id integer PRIMARY KEY, embedding vector({base.shape[1]}))"
        )
        load_s = _pg_load(cur, base)
        cur.execute("ANALYZE items")
        cur.execute("SET maintenance_work_mem = '2GB'")
        cur.execute("SET max_parallel_maintenance_workers = 4")

        runs = []
        for kind in args.pg_indexes:
            index_name = f"items_{kind}_idx"
            cur.execute(f"DROP INDEX IF EXISTS {index_name}")
            started = time.perf_counter()
            if kind == "ivfflat":
                cur.execute(
                    f"CREATE INDEX {index_name} ON items USING ivfflat "
                    f"(embedding vector_l2_ops) WITH (lists = {args.pg_lists})"
                )
            elif kind == "hnsw":
                cur.execute(
                    f"CREATE INDEX {index_name} ON items USING hnsw "
                    f"(embedding vector_l2_ops) WITH (m = {args.pg_hnsw_m}, "
                    f"ef_construction = {args.pg_hnsw_ef_construction})"
                )
            else:
                raise ValueError(f"unknown pgvector index: {kind}")
            index_build_s = round(time.perf_counter() - started, 3)
            cur.execute("ANALYZE items")
            tuning, selected = _pg_tune(
                cur, kind, tune_q, tune_truth, args.k, args.target_recall
            )
            cur.execute(
                f"SET {kind}.{'probes' if kind == 'ivfflat' else 'ef_search'} = {selected}"
            )
            cur.execute(
                "SELECT id FROM items ORDER BY embedding <-> %s LIMIT %s",
                (eval_q[0], args.k),
            )
            latencies, actual = _pg_latencies(cur, eval_q, args.k)
            metrics = _metrics(latencies, actual, eval_truth, args.k)
            cur.execute(f"SELECT pg_relation_size('{index_name}')")
            index_bytes = int(cur.fetchone()[0])
            config = {
                "engine": "pgvector",
                "index": kind,
                "params": (
                    {"lists": args.pg_lists}
                    if kind == "ivfflat"
                    else {
                        "m": args.pg_hnsw_m,
                        "ef_construction": args.pg_hnsw_ef_construction,
                    }
                ),
                "selected": {
                    "probes" if kind == "ivfflat" else "ef_search": selected
                },
                "load_s": load_s,
                "index_build_s": index_build_s,
                "tuning": tuning,
            }
            runs.append(
                {
                    "schema": "mycelium-baseline-run@1",
                    "code_version": _code_version(),
                    "engine": "pgvector",
                    "engine_version": extension,
                    "corpus": corpus,
                    "hardware": hardware,
                    "runtime": {
                        "python": platform.python_version(),
                        "service": "docker",
                        "container": PG_CONTAINER,
                    },
                    "config": config,
                    "metrics": {
                        **metrics,
                        "build_s": round(load_s + index_build_s, 3),
                        "index_bytes": index_bytes,
                        "rss_mb": _container_mem_mb(PG_CONTAINER),
                        "total_s": round(load_s + index_build_s, 3),
                    },
                    "failures": [],
                }
            )
            print(
                json.dumps(
                    {
                        "engine": "pgvector",
                        "index": kind,
                        "config": config,
                        "metrics": metrics,
                    },
                    sort_keys=True,
                )
            )
    conn.close()
    return runs


def _qdrant_wait(name: str, expected: int, timeout: float = 1800.0) -> dict:
    started = time.perf_counter()
    while True:
        info = _http("GET", f"/collections/{name}")["result"]
        indexed = int(info.get("indexed_vectors_count") or 0)
        needs_index = expected > 20000
        if (
            info.get("status") == "green"
            and info.get("optimizer_status") == "ok"
            and info.get("points_count") == expected
            and (not needs_index or indexed >= expected)
        ):
            return info
        if time.perf_counter() - started > timeout:
            raise TimeoutError(f"qdrant collection {name} did not settle: {info}")
        time.sleep(2.0)


def _qdrant_upload(name: str, base: np.ndarray, batch: int) -> float:
    started = time.perf_counter()
    for start in range(0, len(base), batch):
        stop = min(start + batch, len(base))
        points = [
            {"id": start + offset, "vector": vector.tolist()}
            for offset, vector in enumerate(base[start:stop])
        ]
        _http(
            "PUT",
            f"/collections/{name}/points?wait=false",
            {"points": points},
            timeout=300.0,
        )
    _qdrant_wait(name, len(base))
    return round(time.perf_counter() - started, 3)


def _qdrant_latencies(name: str, queries: np.ndarray, k: int, ef: int | None):
    values = []
    out = np.empty((len(queries), k), dtype=np.int64)
    params = {} if ef is None else {"hnsw_ef": ef}
    for position, vector in enumerate(queries):
        started = time.perf_counter()
        result = _http(
            "POST",
            f"/collections/{name}/points/search",
            {
                "vector": vector.tolist(),
                "limit": k,
                "params": params,
                "with_payload": False,
            },
        )["result"]
        values.append((time.perf_counter() - started) * 1000.0)
        ids = [int(point["id"]) for point in result]
        out[position, : len(ids)] = ids
    return np.asarray(values), out


def _qdrant_tune(name: str, tune_q, tune_truth, k: int, target: float):
    best = None
    trials = []
    for value in [16, 32, 64, 128, 256, 512]:
        _qdrant_latencies(name, tune_q[:1], k, value)
        latencies, actual = _qdrant_latencies(name, tune_q, k, value)
        metrics = _metrics(latencies, actual, tune_truth, k)
        row = {"hnsw_ef": value, **metrics}
        trials.append(row)
        if metrics["recall_at_10"] >= target:
            if best is None or metrics["p50_ms"] < best[0]["p50_ms"]:
                best = (row, value)
    if best is None:
        row = max(trials, key=lambda item: (item["recall_at_10"], -item["p50_ms"]))
        best = (row, row["hnsw_ef"])
    return {"selected": best[0], "trials": trials, "target_recall": target}, best[1]


def run_qdrant(args, base, eval_q, eval_truth, tune_q, tune_truth, corpus, hardware):
    name = args.qdrant_collection
    try:
        _http("DELETE", f"/collections/{name}")
    except Exception:
        pass
    _http(
        "PUT",
        f"/collections/{name}",
        {
            "vectors": {"size": int(base.shape[1]), "distance": "Euclid"},
            "hnsw_config": {
                "m": args.qdrant_hnsw_m,
                "ef_construct": args.qdrant_hnsw_ef_construct,
            },
        },
    )
    build_s = _qdrant_upload(name, base, args.qdrant_batch)
    tuning, selected = _qdrant_tune(
        name, tune_q, tune_truth, args.k, args.target_recall
    )
    _qdrant_latencies(name, eval_q[:1], args.k, selected)
    latencies, actual = _qdrant_latencies(name, eval_q, args.k, selected)
    metrics = _metrics(latencies, actual, eval_truth, args.k)
    info = _http("GET", f"/collections/{name}")["result"]
    service_version = _http("GET", "/").get("version", "unknown")
    index_bytes = _container_disk_bytes(QDRANT_CONTAINER, "/qdrant/storage")
    return [
        {
            "schema": "mycelium-baseline-run@1",
            "code_version": _code_version(),
            "engine": "qdrant",
            "engine_version": str(service_version),
            "corpus": corpus,
            "hardware": hardware,
            "runtime": {
                "python": platform.python_version(),
                "service": "docker",
                "container": QDRANT_CONTAINER,
            },
            "config": {
                "engine": "qdrant",
                "index": "hnsw",
                "params": {
                    "m": args.qdrant_hnsw_m,
                    "ef_construct": args.qdrant_hnsw_ef_construct,
                },
                "selected": {"hnsw_ef": selected},
                "segments": info.get("segments_count"),
                "indexed_vectors": info.get("indexed_vectors_count"),
                "tuning": tuning,
            },
            "metrics": {
                **metrics,
                "build_s": build_s,
                "index_bytes": index_bytes,
                "rss_mb": _container_mem_mb(QDRANT_CONTAINER),
                "total_s": build_s,
            },
            "failures": [],
        }
    ]


def run(args) -> dict:
    path = Path(args.data)
    base, eval_q, eval_truth, tune_q, tune_truth = _load(
        path, args.eval_queries, args.tune_queries, args.k
    )
    truncated = bool(args.limit and args.limit < len(base))
    if truncated:
        base = base[: args.limit]
        eval_truth = exact_top_k(base, eval_q, args.k)
        tune_truth = exact_top_k(base, tune_q, args.k)
    corpus = {
        "name": "sift1m",
        "dim": int(base.shape[1]),
        "count": int(len(base)),
        "sha256": args.sha256 or _sha256(path),
        "queries_eval": int(len(eval_q)),
        "queries_tune": int(len(tune_q)),
        "ground_truth": (
            "ann-benchmarks neighbors; exact squared L2"
            if not truncated
            else "exact squared L2 on the truncated base"
        ),
    }
    hardware = {
        "cpu": _cpu_name(),
        "cores": args.threads,
        "ram_gb": _ram_gb(),
        "disk": "nvme",
    }
    runs = []
    if "pgvector" in args.engines:
        runs.extend(
            run_pgvector(
                args, base, eval_q, eval_truth, tune_q, tune_truth, corpus, hardware
            )
        )
    if "qdrant" in args.engines:
        runs.extend(
            run_qdrant(
                args, base, eval_q, eval_truth, tune_q, tune_truth, corpus, hardware
            )
        )
    return {
        "schema": "mycelium-baselines@1",
        "corpus": corpus,
        "hardware": hardware,
        "runs": runs,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="/workspace/data/sift-128-euclidean.hdf5")
    parser.add_argument("--eval-queries", type=int, default=1000)
    parser.add_argument("--tune-queries", type=int, default=200)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--engines", nargs="+", default=["pgvector", "qdrant"])
    parser.add_argument("--pg-indexes", nargs="+", default=["ivfflat", "hnsw"])
    parser.add_argument("--pg-lists", type=int, default=1024)
    parser.add_argument("--pg-hnsw-m", type=int, default=16)
    parser.add_argument("--pg-hnsw-ef-construction", type=int, default=200)
    parser.add_argument("--qdrant-collection", default="sift1m")
    parser.add_argument("--qdrant-hnsw-m", type=int, default=16)
    parser.add_argument("--qdrant-hnsw-ef-construct", type=int, default=200)
    parser.add_argument("--qdrant-batch", type=int, default=5000)
    parser.add_argument("--target-recall", type=float, default=0.95)
    parser.add_argument("--sha256", default="")
    parser.add_argument("--out", default="labs/data/s2_services.json")
    args = parser.parse_args(argv)
    result = run(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
