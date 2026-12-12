# Query-service SLO and admission control

This is the S4 service slice for the JSON HTTP API. It adds a bounded in-flight
request cap, a concurrent service harness, and an opt-in forked read-only worker
mode. It is a local service measurement, not a 1M or 10M production SLO claim.

## Admission control

`HttpApiServer(max_concurrent=N)` or `mycelium serve-http --max-concurrent N`
caps in-flight request handling. The default is no cap.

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
`ThreadingHTTPServer`, and there is still no request timeout. A client should
retry a `503` after the `Retry-After` delay.

## Forked read-only workers

One HTTP process serializes searches under one lock. To use more cores, start
several read-only workers on the same port:

```bash
mycelium serve-http /path/to/db.npz \
  --read-only \
  --workers 4 \
  --warm-index \
  --host 127.0.0.1 \
  --port 8080 \
  --max-concurrent 8
```

Requirements and behavior:

- POSIX with `SO_REUSEPORT`; Windows is rejected.
- `--read-only` is required. Multiple writers would violate the one-writer
  contract.
- The parent opens the database and warms the index, then forks. Workers share
  the read-only arrays copy-on-write, so the collection is not copied per worker.
- Each worker binds the same port with `SO_REUSEPORT`. The kernel distributes
  connections across workers.
- Each worker gets `RAYON_NUM_THREADS=max(1, cores/workers)` to avoid
  oversubscribing the CPU with one Rayon pool per worker.
- `--max-concurrent` applies per worker, not to the cluster. A four-worker
  cluster with `--max-concurrent 8` can hold up to 32 in-flight requests. Size
  the per-worker cap for the expected connection distribution.
- `--warm-index` builds the index before serving. Worker mode always warms the
  parent index, even without the flag, because otherwise each worker would build
  its own copy.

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

For forked workers, run the cluster harness:

```bash
python -m experiments.service_cluster \
  --count 100000 --dim 64 --queries 100 --k 10 \
  --concurrency 1,2,4,8 --workers 4 --max-concurrent 8 --warmup 3 \
  --out labs/data/s4_service_cluster_4.json
```

It builds the collection, closes it, starts `mycelium serve-http --read-only
--workers N` as a subprocess, and records the same metrics plus
`server.workers` and `server.mode`.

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
[S4_SERVICE_SLO.md](../labs/reports/S4_SERVICE_SLO.md).

| Concurrency | Cap | Recall@10 | p50 ms | p95 ms | p99 ms | QPS | Success QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 1.0000 | 22.21 | 23.76 | 23.89 | 44.3 | 44.3 | 0 |
| 2 | 8 | 1.0000 | 42.60 | 46.94 | 49.28 | 46.1 | 46.1 | 0 |
| 4 | 8 | 1.0000 | 86.30 | 89.37 | 91.83 | 46.1 | 46.1 | 0 |
| 8 | 8 | 1.0000 | 173.44 | 176.59 | 181.14 | 45.9 | 45.9 | 0 |

The single HTTP process serializes database access under one lock. Throughput
stays near 46 QPS and latency grows roughly linearly with concurrency; adding
clients does not add parallel search capacity in this process.

### Forked-worker scaling

Same data, same 100 queries, `--max-concurrent 8` per worker. Report:
[S4_SERVICE_CLUSTER.md](../labs/reports/S4_SERVICE_CLUSTER.md).

| Workers | Concurrency | p50 ms | p99 ms | QPS | Success QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 166.79 | 175.91 | 47.4 | 47.4 | 0 |
| 2 | 8 | 125.51 | 218.65 | 59.9 | 59.9 | 0 |
| 4 | 8 | 84.10 | 234.68 | 81.9 | 81.9 | 0 |

Four workers raise completed-query throughput by about 1.7x and halve p50 at
concurrency 8. The gain is not linear because the host has two physical cores
with SMT. Tail latency gets worse at high concurrency, so the 1M p99 gate is not
closed by adding workers alone.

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

- This is a 100k local slice. It does not close the 1M p99 20 ms gate. A 1M
  E8-IVF service run is recorded in
  [S4_QUERY_SLO.md](../labs/reports/S4_QUERY_SLO.md): p99 is 23.71 ms at
  concurrency 1 and QPS stays near 61 as clients queue on the same lock.
- One database and one collection per cluster. Each worker still serializes
  searches under its own process lock; workers add parallel capacity, not a
  lock-free store.
- No TLS, request timeout, connection cap, streaming, or compression.
- The cap protects in-flight work per process, not every socket or thread. It
  is not a cluster-wide admission limit.
- A per-worker cap that is too small can reject requests when `SO_REUSEPORT`
  distributes unevenly. The four-worker cap-2 drill produced 503s at
  concurrency 4 and 8; use a cap sized for the expected distribution or add a
  cluster-level queue.
- S4 remains open until a durable-host 1M service run records recall, p99, QPS,
  and error behavior; the local 1M slice is evidence, not that gate. The forked
  path is the next measurement target, not a production SLO claim.
