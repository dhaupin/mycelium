# S4b: 1M query-service concurrency and p99 budget

Date: 2026-12-12. Scope: one local HTTP process, one read-only 1M SIFT1M
collection, `e8ivf`, nprobe 8, k=10. This is not a production SLO claim.

## Method

`experiments/query_slo.py` starts the real `HttpApiServer` on a read-only
`MyceliumDB`, sends concurrent `POST /v1/collections/documents/search`
requests with 200 HDF5 test queries, and records successful request latency,
wall-clock QPS, and typed errors. Each measured run sends 1,000 requests after
50 sequential warmups. The budget is p99 <= 20 ms, QPS >= 50, error rate 0.
Read-only servers now allow concurrent searches; writable servers still hold
one process lock.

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
| 1 | 1,000 | 12.76 | 19.25 | 21.15 | 69.02 | 0 |
| 4 | 1,000 | 57.98 | 82.43 | 98.13 | 68.93 | 0 |
| 8 | 1,000 | 114.96 | 168.80 | 193.48 | 67.78 | 0 |

All three runs fail only the p99 budget. The single-query p99 is 21.15 ms, so
the local 20 ms gate remains open. The T123 store benchmark reported p50
13.48 ms and p99 23.00 ms; the HTTP p50 is now slightly lower because the
read-only path no longer queues behind the process lock.

## Findings

- Before this change, `HttpApiServer._search` held `api.lock` for the whole
  `search_with_budget` call. That serialized searches: QPS stayed near 61 while
  p50 and p99 grew with concurrency. The read-only path now skips that lock;
  QPS rises to about 68-69. Writable servers still serialize reads and writes.
- Removing the lock is not enough to close the p99 gate. A direct concurrent
  `MyceliumDB.search` probe moved from 49 QPS at one thread to about 69 QPS at
  four threads; the native f32 scan already uses Rayon over the available cores.
  At concurrency 4/8, CPU contention raises p99 to 98/193 ms even though p50
  improves. The next slice needs a larger host, a smaller candidate budget, or
  multi-process replicas.
- There were no HTTP errors, timeouts, or malformed responses in 3,000 measured
  requests. The endpoint's error handling is not the bottleneck.
- The p99 target is a service target, not a store target. A local 1M result
  with one process and four cores cannot close it by adding request threads.

## Limits

- The host is a 4-core x86_64 sandbox; the 1M build peaks near 9.6 GB. The
  read-only concurrent path is measured here; writable traffic remains
  serialized.
- This is one collection, one process, no TLS, no proxy, and no write traffic.
- The budget uses the PRD local p99 target. The result is a failed gate, not a
  production readiness claim.
- The 10M and 24-hour gates still need a durable host.

A 100k exact slice with `max_concurrent` admission control is recorded in
`labs/reports/S4_SERVICE_SLO.md`. It shows the same queueing shape and the
fail-closed `503` path under overload.

Receipt suite: `labs/data/s4_query_slo.json` (`mycelium-query-slo-suite@1`;
  each run keeps the `mycelium-query-slo@1` shape).
