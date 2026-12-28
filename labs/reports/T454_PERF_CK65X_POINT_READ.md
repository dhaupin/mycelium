# T454-PERF-CK65X: primary-key point-read fast path

Task: `T454-PERF-CK65X`. Branch: main `rnd-151` integration on base `82d71b04`.
Date: 2026-12-28.

## What changed

- **Statement-level point plan cache.** `_point_select` registers a compiled
  `_PointSelect` in `_point_plan_fast` for plain single-table primary-key
  equality statements with no CTE, `LOCKING`, `OFFSET`, or `LIMIT`. `_select_impl`
  checks this cache before materializing empty CTEs, computing limit values, or
  re-walking the statement shape, so repeated parameterized reads go straight to
  `_run_point_select`. The quick cache also returns a hit without a second
  `catalog.table()` lookup.
- **Payload-only projection.** `MyceliumDB._payload_ref` and the transaction
  overlay's `_payload_ref` return the stored payload reference without copying
  the vector. Typed plain-column projections with no vector request use it, and
  other DB wrappers keep the existing `_get_ref` fallback.
- **Cheaper parameter and row-column handling.** `_run_point_select` accepts a
  list as well as a tuple for positional parameters, skips key text coercion for
  non-string values, and `_point_result_columns` builds the shape key with
  `tuple(map(type, row))` instead of a generator. The ordered-page column cache
  uses the same C-level shape construction.
- **Schema invalidation.** `CREATE/DROP VIEW` and `ATTACH/DETACH DATABASE` now
  clear schema plan caches, matching the existing invalidation for table and
  index DDL. This keeps the new fast plan and the existing point/ordered quick
  caches safe when relations appear or disappear.

Files changed: `mycelium_ext/adapters/sql/executor.py`,
`mycelium/db.py`, `mycelium/transactions.py`,
`tests/test_sql_point_read.py`, `experiments/sql_point_read_speed.py`.

## Paired measurement

`experiments/sql_point_read_speed.py --rows 100000 --queries 400 --blocks 5
--rounds 5` ran five alternating baseline (`engine-base-152`, detached at
`82d71b04`) and candidate (integrated tree) worker processes. Each query is a
parameterized `SELECT id, name, price FROM items WHERE id = $1` on 100,000 rows;
the reported value is the median of 2,000 per-query latencies per worker.
Digests match in every run.

| metric | baseline median (range) | candidate median (range) | median ratio |
| --- | ---: | ---: | ---: |
| point read latency | 10.510 us (9.695-11.150) | 4.250 us (4.110-5.380) | **2.47x** |
| point reads per second | 95,147.5 | 235,294.1 | **2.47x** |

The per-run ranges do not overlap, so this is a clean paired win. A 2,000-query
`cProfile` run dropped from 0.087 s to 0.028 s; the wall-clock paired receipt is
the reported result.

Receipt: `labs/data/sql_point_read_t454_ck65x.json`.

## Integrated verification (T451 + T452 + T453 + T454)

The final tree was re-measured against the same `82d71b04` baseline with each
task's paired driver; all integrated runs produced matching lane digests.

| workload | integrated baseline -> candidate | ratio | noise note |
| --- | ---: | ---: | --- |
| `bulk_insert` single-row (`T451` driver) | 48,432 -> 79,610 rows/s | 1.64x | ranges overlap: baseline 40,002-58,712, candidate 34,352-95,691 (one candidate low outlier; medians positive) |
| `bulk_insert_batch` (`T451` driver) | 81,442 -> 99,907 rows/s | 1.23x | slight overlap 87,849-88,931; mostly separated |
| `bulk_insert` total / commit (`T452` driver) | 1,893.2 -> 1,269.6 ms / 967.9 -> 598.3 ms | 1.49x / 1.62x | ranges do not overlap |
| `bulk_insert_batch` total / commit (`T452` driver) | 1,220.1 -> 952.3 ms / 867.4 -> 533.7 ms | 1.28x / 1.63x | ranges do not overlap; stage 382.7 -> 374.8 ms overlaps (noise) |
| `txn_100` median txn / commit (`T452` driver) | 8.832 -> 4.187 ms / 7.559 -> 2.982 ms | 2.11x / 2.54x | ranges do not overlap |
| ordered index direct write+read (`T453` driver) | 18.496 -> 6.167 ms | 3.00x | ranges do not overlap; materialize 0.002 -> 4.622 ms (deferred) |
| SQL `txn_100` median / 20-txn total (`T453` driver) | 12.999 -> 4.512 ms / 272.4 -> 161.2 ms | 2.88x / 1.69x | ranges do not overlap |
| SQL first ordered read / total+read (`T453` driver) | 8.639 -> 23.500 ms / 281.1 -> 177.4 ms | 0.37x / 1.58x | historical T453 result; T455-PERF-77FYF removes the first-read regression with a lazy ordered page view (paired 9.629 -> 4.582 ms vs the T453 tree)

Receipts: `labs/data/sql_insert_fast_t451_s5fcq_integrated.json`,
`labs/data/txn_commit_t452_gcfv8_integrated.json`,
`labs/data/payload_index_ordered_t453_x9gnd_integrated.json`.

## Tests

```bash
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q tests/test_sql_point_read.py
# 12 passed

# Combined focused suite covering T451-T454 and affected SQL/store/transaction/
# payload-index/WAL/DB/attach/view paths:
# 772 passed, 2 skipped (two existing fit-saturation warnings)
```

`python3 -m py_compile` on all changed Python files and `git diff --check`
passed. New point-read tests cover list parameters, payload-only projection
without a vector copy, staged transaction payloads, detach invalidation, and the
existing schema-change cases.

## Limits

- The fast plan cache applies only to the plain single-table primary-key
  equality shape without CTEs, locking, `OFFSET`, or `LIMIT`; other statements
  keep the existing path and quick cache.
- Payload-only projection requires a DB wrapper with `_payload_ref`; wrappers
  without it fall back to `_get_ref` and its vector copy.
- T453's pending ordered deltas still keep first-read materialization work and
  the documented edge where a pending empty view can defer a `KeyError`; the
  integrated write wins are non-overlapping, but the first ordered read is a
  clear regression.
- Shared-host noise remains: T451's integrated single-row range has a low
  outlier; T452's staging differences are weak/noisy; T454 and the integrated
  T452/T453 write lanes above have non-overlapping ranges.
