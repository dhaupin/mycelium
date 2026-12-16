# S4: 1M query-service concurrency and p99 budget

Date: 2026-12-12. Scope: one local HTTP process, one read-only 1M SIFT1M
collection, `e8ivf`, k=10. This is not a production SLO claim. The T132
update adds an int8 candidate scan and releases the GIL during native scans;
the original S4b baseline is kept below for comparison.

## Method

`experiments/query_slo.py` starts the real `HttpApiServer` on a read-only
`MyceliumDB`, sends concurrent `POST /v1/collections/documents/search`
requests with 200 HDF5 test queries, and records successful request latency,
wall-clock QPS, and typed errors. Each measured run sends 1,000 requests after
50 sequential warmups and freezes the GC after warmup. The budget is
p99 <= 20 ms, QPS >= 50, error rate 0. Read-only servers allow concurrent
searches; writable servers still hold one process lock.

The T132 runs use `--nprobe` explicitly. The default nprobe 8 result is also
recorded for concurrency 4 so the tuning is visible.

Reproduce:

```bash
python experiments/query_slo.py --path /tmp/t132_q8.db \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --requests 1000 --concurrency 8 --nprobe 1 --warmup 50 \
  --out labs/data/s4_q8_c8.json
```

The 1M database is built by:

```bash
python experiments/scale_run.py --corpus sift1m \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --index e8ivf --nprobe 8 --compact --warm-index \
  --reopen --path /tmp/t132_q8.db --out labs/data/t132_q8.json
```

## Results after T132

| Concurrency | nprobe | p50 ms | p95 ms | p99 ms | QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 6.04 | 8.67 | 9.79 | 150.98 | 0 |
| 4 | 2 | 7.23 | 11.63 | 14.85 | 515.73 | 0 |
| 8 | 1 | 10.62 | 15.91 | 17.83 | 392.54 | 0 |

All three measured service settings meet the local p99 20 ms gate with zero
errors. The nprobe 8 control at concurrency 4 is p50 16.11 / p95 23.67 / p99
27.35 ms at 242.95 QPS, so the default probe count does not meet the gate at
concurrency 4 on this host. The lower nprobe settings keep the local
1,000-query recall@10 at 1.0000 for nprobe 2 and 0.9993 for nprobe 1; the
200-query scale receipt reports 0.998492 at nprobe 8.

Receipts: `labs/data/s4_q8_c1.json`, `labs/data/s4_q8_c4.json`,
`labs/data/s4_q8_c8.json`, `labs/data/s4_q8_c4_n8.json`,
`labs/data/s4_q8_recall.json`, `labs/data/t132_q8.json`. Details:
`labs/reports/T132_QUERY_FAST_PATH.md`.

## S4b baseline before T132

| Concurrency | Requests | p50 ms | p95 ms | p99 ms | QPS | Errors |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,000 | 12.76 | 19.25 | 21.15 | 69.02 | 0 |
| 4 | 1,000 | 57.98 | 82.43 | 98.13 | 68.93 | 0 |
| 8 | 1,000 | 114.96 | 168.80 | 193.48 | 67.78 | 0 |

The baseline failed only the p99 budget. The single-query p99 was 21.15 ms.

## Findings

- The S4b read-only lock removal helped QPS, but native scans still held the
  GIL, so concurrent requests serialized inside the extension. T132 moves the
  scan under `Python::allow_threads`; this is the largest concurrency win.
- The int8 candidate scan cuts scan bytes 4x. The exact float32 rerank keeps
  recall unchanged; the 1M scale run stays at 0.998492 recall.
- nprobe is part of the service budget. nprobe 8 is fine at concurrency 1 but
  misses 20 ms at concurrency 4 on this 4-core host; nprobe 2/1 meet the gate
  and stay above the 0.99 recall floor in the local check.
- There were no HTTP errors, timeouts, or malformed responses in the measured
  runs. The endpoint's error handling is not the bottleneck.
- The concurrency-8 tail is sensitive to host scheduling. Freezing the GC after
  warmup removes a large collection pause; the receipt records the request
  count and settings.

## Limits

- The host is a 4-core x86_64 sandbox; the 1M build peaks near 9.6 GB. The
  read-only concurrent path is measured here; writable traffic remains
  serialized.
- This is one collection, one process, no TLS, no proxy, and no write traffic.
- The budget uses the PRD local p99 target. These are local results, not a
  production readiness claim.
- nprobe 1 is a measured service setting, not a new default. The default lane
  remains nprobe 8 unless a caller opts in.
- At this slice, the 10M and 24-hour gates still needed a durable host.
  T211/T226/T229 later measured true SIFT 10M on a 4-core sandbox; a
  durable-host repeat remains open, and the T228 24-hour run is in progress.

A 100k exact slice with `max_concurrent` admission control is recorded in
`labs/reports/S4_SERVICE_SLO.md`. It shows the same queueing shape and the
fail-closed `503` path under overload.

Receipt suite: `labs/data/s4_query_slo.json` (`mycelium-query-slo-suite@1`;
each run keeps the `mycelium-query-slo@1` shape).
