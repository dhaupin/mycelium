# S4b: 1M query-service concurrency and p99 budget

Date: 2026-12-12. Scope: one local HTTP process, one read-only 1M SIFT1M
collection, `e8ivf`, nprobe 8, k=10. This is not a production SLO claim.

## Method

`experiments/query_slo.py` starts the real `HttpApiServer` on a read-only
`MyceliumDB`, sends concurrent `POST /v1/collections/documents/search`
requests with 200 HDF5 test queries, and records successful request latency,
wall-clock QPS, and typed errors. Each measured run sends 1,000 requests after
50 sequential warmups. The budget is p99 <= 20 ms, QPS >= 50, error rate 0.

Reproduce:

```bash
python -m experiments.query_slo \
  --path /tmp/s4_1m.db \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --requests 1000 --concurrency 4 --warmup 50 \
  --budget /tmp/s4_budget.json --out /tmp/s4_slo.json
```

The 1M database is built by:

```bash
python experiments/scale_run.py --corpus sift1m \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --index e8ivf --nprobe 8 --compact --warm-index \
  --reopen --path /tmp/s4_1m.db --out /tmp/s4_build.json
```

## Results

| Concurrency | Requests | p50 ms | p95 ms | p99 ms | QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,000 | 14.52 | 21.40 | 23.71 | 61.31 | 0 |
| 4 | 1,000 | 66.02 | 80.20 | 90.42 | 60.90 | 0 |
| 8 | 1,000 | 131.58 | 153.83 | 163.61 | 60.58 | 0 |

All three runs fail only the p99 budget. The single-query p99 is 23.71 ms, so
the local 20 ms gate remains open. The T123 store benchmark reported p50
13.48 ms and p99 23.00 ms; HTTP adds about 1 ms to p50 here.

## Findings

- `HttpApiServer._search` holds `api.lock` for the whole `search_with_budget`
  call. That serializes searches, so QPS stays flat at about 61 while p50 and
  p99 grow with concurrency. This is a queue, not a throughput gain.
- Removing that lock alone would not make the 4-core sandbox scale linearly.
  A direct concurrent `MyceliumDB.search` probe moved from 49 QPS at one thread
  to about 69 QPS at four threads; the native f32 scan already uses Rayon over
  the available cores. The next slice needs both a read-safe concurrent path
  and a larger host or a smaller candidate budget.
- There were no HTTP errors, timeouts, or malformed responses in 3,000 measured
  requests. The endpoint's error handling is not the bottleneck.
- The p99 target is a service target, not a store target. A local 1M result
  with one process and four cores cannot close it by adding request threads.

## Limits

- The host is a 4-core x86_64 sandbox; the 1M build peaks near 9.6 GB.
- This is one collection, one process, no TLS, no proxy, and no write traffic.
- The budget uses the PRD local p99 target. The result is a failed gate, not a
  production readiness claim.
- The 10M and 24-hour gates still need a durable host.

A 100k exact slice with `max_concurrent` admission control is recorded in
`labs/reports/S4_SERVICE_SLO.md`. It shows the same queueing shape and the
fail-closed `503` path under overload.

Receipt: `labs/data/s4_query_slo.json`.
