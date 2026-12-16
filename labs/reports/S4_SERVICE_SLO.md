# S4: query-service SLO and admission control

> **Update 2026-12-16:** S4 is done. T132 and T166 later closed the local 1M
> service p99 gate and added read-only replicas, timeouts, and metrics; see
> `S4_QUERY_SLO.md`, `T166_SERVICE_THREADS.md`, and `S4_REPLICAS.md`. The 100k
> slice below remains the admission-control evidence.

Date: 2026-12-12. Status: first slice. No 1M or 10M service run.

## What was built

- `HttpApiServer(max_concurrent=N)` and `mycelium serve-http --max-concurrent N`
  cap in-flight request handling. Excess requests get `503` with code `53300`
  and `Retry-After: 1`.
- `/health` reports the cap as `max_concurrent`.
- `experiments/service_slo.py` runs a fixed concurrent query set against a real
  in-process `HttpApiServer` and writes a `mycelium-service-slo@1` receipt.
- `experiments/service_contract.py` validates the receipt shape and metric
  relationships.
- `docs/SERVICE.md` documents the cap, harness, measured slice, and limits.

## Main 100k slice

Synthetic Gaussian, 100k x 64D, flat exact search, 100 queries, k=10, cap 8.
Receipt: `labs/data/s4_service_slo.json`.

| Concurrency | Recall@10 | p50 ms | p95 ms | p99 ms | Max ms | QPS | Success QPS | Errors | B/query |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1.0000 | 22.37 | 24.09 | 24.99 | 27.91 | 44.1 | 44.1 | 0 | 1004.30 |
| 2 | 1.0000 | 42.65 | 43.84 | 44.95 | 47.51 | 46.6 | 46.6 | 0 | 1004.30 |
| 4 | 1.0000 | 85.99 | 92.21 | 95.04 | 95.88 | 46.0 | 46.0 | 0 | 1004.32 |
| 8 | 1.0000 | 171.36 | 178.51 | 191.43 | 192.65 | 46.0 | 46.0 | 0 | 1004.33 |

## Overload drill

Same data, cap 2, concurrency 4/8. Receipt:
`labs/data/s4_service_slo_admission.json`.

| Concurrency | Recall@10 | p50 ms | p95 ms | p99 ms | Max ms | QPS | Success QPS | Error rate | Status |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 4 | 0.0500 | 1.64 | 48.43 | 107.84 | 135.49 | 486.5 | 24.3 | 0.95 | 5x200, 95x503 |
| 8 | 0.0500 | 5.52 | 9.83 | 57.61 | 59.15 | 769.2 | 38.5 | 0.95 | 5x200, 95x503 |

The rejected requests fail fast. Raw QPS therefore rises while completed-query
throughput falls; `success_qps` and `error_rate` are the useful numbers.

## Verdict

- The service is exact and stable at 100k: recall@10 is 1.0000 at every level,
  with no errors when the cap is not exceeded.
- Throughput is flat at roughly 46 QPS and p50 grows from 22.37 ms to 171.36 ms
  as concurrency goes from 1 to 8. The HTTP server holds one process lock around
  database access, so concurrent clients queue rather than search in parallel.
- The cap-2 drill proves fail-closed behavior: 95/100 requests get a fast `503`
  with `Retry-After: 1` instead of unbounded queueing.
- This slice did not close the PRD 1M p99 20 ms gate. T123 measured 1M E8-IVF
  p99 at 23.00 ms; T132/T166 later closed the local 1M service p99 gate, and a
  durable-host run remains open.

## Limits and next

- One process, one database, one collection, and a global search lock.
- No request timeout, connection cap, TLS, streaming, or compression.
- The cap limits in-flight handling, not every socket or thread.
- At this slice, next S4 work was a 1M service run with 4/8 clients, a
  lock-free read path or multi-process replicas, request timeouts, and
  connection/queue metrics.
- Later S4 reports and T166 cover the 1M local service runs and replicas; a
  durable-host run remains open.
