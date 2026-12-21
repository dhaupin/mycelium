# Automatic service defaults

## What changed

`mycelium serve-http` now picks concurrency-aware defaults when the matching
flags are omitted:

- Native scan threads follow the request concurrency: one worker per query
  when `--max-concurrent` is unset, `max(1, cpu // (max_concurrent * workers))`
  for a capped service, and the native default for one request at a time.
- IVF `nprobe` is capped at `min(stored, max(4, round(nlist / 20)))`: a stored
  `nlist=244, nprobe=23` profile becomes `nprobe=12`.
- `candidates` is halved down to a floor of 150: the default 300 becomes 150.
- Automatic tuning is skipped when `max_concurrent == 1`, and
  `--no-auto-defaults` keeps the stored index settings and native pool.
- Explicit `--native-threads`, `--nprobe`, and `--candidates` always win.
- The same rules apply to `HttpReplicaCluster`; the flag `service_defaults=False`
  disables automatic tuning for programmatic callers.

The helper lives in `mycelium/service_defaults.py`. Both the single server and
the preload/worker paths apply the index caps after opening the database.

## Why

T166 measured the default concurrent HTTP service at `nlist=32, nprobe=4,
candidates=300` with four native threads: 17.39 ms p99 and 340 QPS at recall
0.9695. The tuned profile (`nprobe=12`, `candidates=150`, one native thread)
held the same recall at 13.42 ms p99 and 504 QPS. The newer auto index profile
stores `nprobe=23`, so an operator had to repeat the tuning flags to reach the
measured service point. These defaults now select that point from concurrency
and index metadata, and leave single-request services at their stored quality.

## Verification

- `tests/test_auto_index.py` covers the thread formula, the `nprobe` cap, the
  candidates floor, explicit overrides, the concurrency-one skip, the opt-out,
  and the flat-index skip.
- `tests/test_http_replicas.py` starts real replica workers over an E8-IVF
  snapshot: `max_concurrent=4` gives `nprobe=5, candidates=150` for
  `nlist=100, nprobe=10, candidates=300`; `max_concurrent=1` and
  `service_defaults=False` keep `10 / 300`.
- A local `mycelium serve-http` subprocess check against the same shape gave
  `(5, 150)` for `--max-concurrent 4`, `(10, 300)` for `--max-concurrent 1`,
  `(7, 150)` with `--nprobe 7`, and `(10, 300)` with `--no-auto-defaults`.
- Focused suite: `tests/test_auto_index.py tests/test_http_replicas.py
  tests/test_http_api.py tests/test_service_contract.py` passed (60 tests).
- No new 1M service benchmark was run in this pass; the latency and recall
  evidence remains the T166 receipts in `labs/reports/T166_SERVICE_THREADS.md`.

## Receipt

`labs/data/service_defaults.json`.
