---
permalink: service
layout: default
title: "Query-service SLO and admission control"
description: "S4 service SLOs and admission control for the JSON HTTP API: request caps, read replicas, metrics, and local 100k/1M gates."
---

# Query-service SLO and admission control

This is the S4 service evidence for the JSON HTTP API: a bounded in-flight
request cap, a concurrent service harness, and local 100k and 1M receipts. It is
a local service measurement, not a 10M production SLO claim.

## Admission control

`HttpApiServer(max_concurrent=N)` or `mycelium serve-http --max-concurrent N`
caps in-flight request handling. The default is no cap. `HttpApiServer` and
`HttpReplicaCluster` live in the optional `mycelium_ext` package; the core CLI
imports them only when `serve-http` runs.

When every slot is busy, the server answers:

```http
HTTP/1.1 503 Service Unavailable
Retry-After: 1
Content-Type: application/json
```

```json
{"error":{"message":"server busy","code":"53300"}}
```

`/health` reports the configured cap as `max_concurrent`. Authentication still
runs first: an unauthorized request gets `401` even when the server is full.

The cap limits active request handling, not the number of OS threads created by
`ThreadingHTTPServer`. A client should retry a `503` after the `Retry-After`
delay. `--request-timeout SECONDS` bounds socket reads; a timed-out body returns
`408`/`57014`, while an idle keep-alive or header timeout closes the connection.

## Read-only replicas

`mycelium serve-http DB --read-only --workers 4 --warm-index --port 8080`
starts four processes over one flushed snapshot on one `SO_REUSEPORT` port.
`HttpReplicaCluster` is the programmatic form. On POSIX, the parent opens the
snapshot (and warms the index when `--warm-index` is set) before forking, so
workers share the read-only arrays copy-on-write. `--no-preload` opens a
separate database in each worker instead.
Each worker has a `worker_id`, its own connection/request metrics, and no write
path. Replicas require a POSIX host with `SO_REUSEPORT` and a flushed snapshot with
an empty WAL file (`<snapshot>.wal`); the parent stops all workers on shutdown. On a local 100k
synthetic slice, four workers reach 402 QPS at concurrency 8 versus 102 QPS for
one read-only server, with zero errors; see
[S4_REPLICAS.md](https://github.com/dhaupin/mycelium/blob/main/labs/reports/S4_REPLICAS.md).

## Native scan threads

One native scan parallelizes across every core by default. A threaded HTTP
server that runs one query per thread then oversubscribes the host: four
concurrent requests each start four Rayon workers. Set the pool to one worker
per request instead:

```bash
mycelium serve-http ./corpus.npz --read-only --warm-index \
  --max-concurrent 4 --native-threads 1 --nprobe 12 --candidates 150 \
  --port 8080
```

Measured on 1M SIFT, E8-IVF, 200 queries, concurrency 4, read-only, 4 vCPU:

| nlist | nprobe | candidates | Native threads | Recall@10 | p50 ms | p95 ms | p99 ms | QPS |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 4 | 300 | 4 (default) | 0.9695 | 11.72 | 15.87 | 17.39 | 340 |
| 32 | 4 | 300 | 1 | 0.9695 | 9.57 | 11.76 | 14.15 | 401 |
| 244 | 12 | 150 | 1 | 0.9695 | 7.59 | 10.86 | 13.42 | 504 |
| 244 | 16 | 150 | 1 | 0.9775 | 8.10 | 11.47 | 13.84 | 467 |
| 244 | 23 | 300 | 1 | 0.9890 | 9.01 | 12.79 | 15.04 | 413 |

The setting is per process and applies before the first native scan. It does
not change recall. The default auto index now chooses a finer coarse quantizer
for new large collections: 1M SIFT at `nlist=244`, `nprobe=23` measured recall
0.9890. For a latency-first service, `--nprobe 12 --candidates 150` keeps recall
at 0.9695 and moves p99 to 13.42 ms at 504 QPS. Build time and peak RSS were
unchanged within noise; the snapshot grew about 1%. Repeat runs vary by a few
milliseconds; the receipts are in `labs/data/t166_service_*.json`.

## Metrics

`GET /v1/metrics` adds per-process Prometheus counters and gauges:
`mycelium_http_worker_id` (`-1` for a single server),
`mycelium_http_connections_total`, `mycelium_http_connections_active`,
`mycelium_http_requests_total`, `mycelium_http_requests_in_flight`,
`mycelium_http_admission_queue_depth`,
`mycelium_http_admission_rejections_total`, `mycelium_http_errors_total`,
`mycelium_http_request_duration_seconds_sum/count`,
`mycelium_http_concurrency_limit`, and
`mycelium_http_responses_total{status=...}`. Admission is fail-fast, so the
queue depth is always zero; rejections are counted separately. In a replica
set, scrape the process you are interested in or aggregate by `worker_id`.

## Harness

```bash
python -m experiments.service_slo \
  --count 100000 --dim 64 --queries 100 --k 10 \
  --concurrency 1,2,4,8 --max-concurrent 8 --warmup 3 \
  --out labs/data/s4_service_slo.json
```

The harness builds a deterministic synthetic collection, starts
`HttpApiServer` in-process, sends one fixed query set at each concurrency level,
and writes a `mycelium-service-slo@1` receipt. Each request opens a new HTTP
connection; warmup requests are excluded.

Replica memory harness:

```bash
python -m experiments.replica_memory --count 100000 --dim 64 --workers 4
```

It records total PSS for preloaded and per-worker snapshots. The local 100k
slice measured 286.4 MB preloaded versus 916.6 MB per-worker (630.2 MB, 68.8%
saved) with four workers and a warmed index. This is Linux-local evidence, not
a 1M RSS claim. Receipt: `labs/data/s4_replica_memory.json`.

Receipt metrics per level:

- `p50_ms`, `p95_ms`, `p99_ms`, `max_ms`;
- `qps` for all responses;
- `success_qps` for `200` responses only;
- `error_rate` and `status_counts`;
- `recall_at_k` against exact top-k truth;
- `bytes_per_query`;
- `wall_s`.

`qps` is not goodput when the server is rejecting work. Use `success_qps` for
completed-query throughput and read `error_rate` with it.

Validate a receipt:

```bash
python -m experiments.service_contract validate labs/data/s4_service_slo.json
```

## Measured 100k slice

Synthetic Gaussian, 100k x 64D, flat exact search, 100 queries, k=10. Report:
[S4_SERVICE_SLO.md](https://github.com/dhaupin/mycelium/blob/main/labs/reports/S4_SERVICE_SLO.md).

| Concurrency | Cap | Recall@10 | p50 ms | p95 ms | p99 ms | QPS | Success QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 1.0000 | 22.37 | 24.09 | 24.99 | 44.1 | 44.1 | 0 |
| 2 | 8 | 1.0000 | 42.65 | 43.84 | 44.95 | 46.6 | 46.6 | 0 |
| 4 | 8 | 1.0000 | 85.99 | 92.21 | 95.04 | 46.0 | 46.0 | 0 |
| 8 | 8 | 1.0000 | 171.36 | 178.51 | 191.43 | 46.0 | 46.0 | 0 |

This 100k harness uses a writable database, so reads and writes share one
process lock. Throughput stays near 46 QPS and latency grows roughly linearly
with concurrency; adding clients does not add parallel search capacity in this
configuration. A read-only server skips that lock for reads.

## Overload drill

The same data with a cap of 2 and concurrency 4/8:

| Concurrency | Cap | Recall@10 | p50 ms | p99 ms | Success QPS | Error rate | 503s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 2 | 0.0500 | 1.64 | 107.84 | 24.3 | 0.95 | 95/100 |
| 8 | 2 | 0.0500 | 5.52 | 57.61 | 38.5 | 0.95 | 95/100 |

The rejected requests fail fast, so raw `qps` rises while goodput falls. This is
the intended fail-closed behavior: the service refuses excess work instead of
queueing without bound.

## Limits

- The 100k harness is a local slice. The 1M read-only service path now meets
  the local 20 ms p99 target in T166: 13.42 ms p99 and 504 QPS at
  `nprobe=12`, `candidates=150`, one native thread, concurrency 4. Earlier
  runs in
  [S4_QUERY_SLO.md](https://github.com/dhaupin/mycelium/blob/main/labs/reports/S4_QUERY_SLO.md)
  missed it. Report: `labs/reports/T166_SERVICE_THREADS.md`.
- One database per worker. The `/v1/collections/{name}` routes check the name
  against the SQL catalog and then use the served database; SQLite schemas can
  hold multiple tables for SQL queries. Read-only searches are concurrent;
  writable traffic still uses the process lock. `--workers` adds read-only process replicas. The default preload path
  shares the warmed snapshot copy-on-write; `--no-preload` uses one snapshot per
  worker.
- No TLS, connection cap, streaming, or compression. Request timeouts are
  socket-read timeouts, not server-side query cancellation.
- The cap protects in-flight work, not every socket or thread.
- S4 is complete: the local 100k and 1M slices record recall, p99, QPS, and
  error behavior. T228 completed the 24-hour soak gate (run `49800274737`, 0
  errors, `verify_ok` true; `labs/reports/T228_SOAK_24H.md`).
