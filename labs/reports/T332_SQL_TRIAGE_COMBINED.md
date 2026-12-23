# T332-SQL-MNDNH: triage of the merged SQL perf work, and the combined-tree baselines

Date: 2026-12-22
Tree: `staging` `dec7bae` (== `main`)
Base refs: `2509bac`, `b6d7c42`, `69a8de3` (see each section)

## Why this report exists

Five SQL/perf branches and two site branches merged in one day while the 1v1
lane was being measured. Every committed receipt for those lanes was taken on
its own branch tip, against a base that no longer matches the tree, so none of
them described what `staging` actually does. This pass reads what landed, names
the baseline impact of each, and re-measures the combined tree.

## What landed, and what it moves

| Commit | Task | Baseline impact |
| --- | --- | --- |
| `f4892a5` (PR #222) | engine-wins-2: cross-field `$and` scoping, prefixed filtered aggregates, prefixed `GROUP BY` | `payload_cross_field_and_50k.json`, `sql_filtered_agg_50k.json`, the 1v1 `range_count`/`filter_agg` rows |
| `ab1aec7` (PR #223) | join materialization streaming, limited-join probe, bulk-insert setup | `sql_join_insert_50k.json`, the 1v1 `join`/`bulk_insert` rows |
| `9838a61` | Rust WAL row assembler (`encode_wal_put_many_json`) | every write-throughput number, **only with a rebuilt native wheel** |
| `5642c70` (PR #226) | AUTOINCREMENT high-water cache | `sql_autoincrement_insert.json`, the insert rows of `sql_join_insert_50k.json` |
| `6c8edf0` + `8221d8e` (T330) | `field_kinds` cache, exact-key group iteration, `_insert_plan` memo | `sql_filtered_agg_50k.json`, `sql_1v1_100k.json`, insert rows |
| `db26ce1` + `cce75d0` (T329-SITE) | community roster/ballot/vote flow | none (web only; eyes baselines refreshed in the same PR, `eyes:check` 24/24) |
| `764a163` (T329-VECTOR) | `experiments/vector_1v1.py` | new lane of its own; no existing receipt |
| `b89995e` + `69a8de3` | WAL clippy fix, rustfmt | none |

PR #227 (`a390ef6`, T331-SITE-SPYB4) merged after this pass: coreforge 1.8.1 to
1.10.4, the lockfile, an eyes adoption wave, and a docs permalink rename. It is
site lane and moves no SQL or search number; it merged cleanly once the branch
took current staging, with the vector 1v1 superlative resolved in staging's
favour (the version that cites the 200k table).

Two notes that matter for reading the numbers below:

- **The Rust WAL lane is inactive in this sandbox.** The installed
  `mycelium_core` wheel predates `9838a61` and has no
  `encode_wal_put_many_json`, so every write number here is the pure-Python
  encoder. The 3.5x encode win needs a wheel built from this tree, which is a
  release artifact.
- **`group_by` in `sql_1v1` and in `sql_filtered_agg_speed` are not the same
  query.** The 1v1 shape carries `ORDER BY category`, which the grouped
  aggregate fast path does not take, so the two lanes legitimately differ.

## Cross-field `$and` (50k, base `2509bac`)

`labs/data/payload_cross_field_and_50k.json`, 7 CPU trials, all digests match.

| Case | Base | Combined | Speedup |
| --- | ---: | ---: | ---: |
| equality + wide `n >= 0` | 2.546 ms | 0.050 ms | 50.6x |
| equality + wide `n >= 5000` | 2.358 ms | 0.529 ms | 4.5x |
| equality + wide `n < 45000` | 2.977 ms | 0.591 ms | 5.0x |
| equality + middle range | 1.508 ms | 0.743 ms | 2.0x |
| equality + wide string range | 2.417 ms | 0.555 ms | 4.4x |
| equality + narrow range | 0.075 ms | 0.061 ms | 1.2x |
| range only (control) | 2.127 ms | 2.318 ms | 0.92x |
| same-field range (control) | 1.930 ms | 1.928 ms | 1.00x |

The wide-all case is better here (50.6x) than the 30.4x the branch reported:
T330's `field_kinds` cache removes the per-query kind walk that both the base
and the branch paid while planning the range. The `range_only_control` 0.92x
is host noise on a 2 ms measurement, not a regression; it was 1.00x on the
branch's own receipt.

## Filtered aggregates and `GROUP BY` (50k, base `2509bac`)

`labs/data/sql_filtered_agg_50k.json`, 7 CPU trials, all digests match.

| Case | Base | Combined | Speedup |
| --- | ---: | ---: | ---: |
| cross-field range count | 2.345 ms | 1.722 ms | 1.36x |
| filtered float aggregate | 11.707 ms | 5.811 ms | 2.01x |
| filtered float aggregate, wide | 34.188 ms | 6.065 ms | 5.64x |
| filtered integer aggregate | 17.601 ms | 8.597 ms | 2.05x |
| filtered aggregate, empty | 0.128 ms | 0.147 ms | 0.87x |
| `group_by` float | 70.304 ms | 49.119 ms | 1.43x |
| `group_by` float, wide | 88.945 ms | 88.499 ms | 1.01x |
| `group_by` int | 66.912 ms | 20.648 ms | 3.24x |
| `group_by` int + `HAVING` | 196.594 ms | 20.460 ms | 9.61x |

The integer group-bys are the combined win: #222 made prefixed tables
eligible for the posting-count path and T330 made it iterate exact candidate
keys, so `HAVING` now costs the same as no `HAVING` at all. The float
group-bys stay on the payload path because float sums cannot be answered from
postings; `group_by_float_wide` is unchanged within noise. `filter_agg_empty`
is 19 microseconds slower than base, which is the fixed cost of asking the
index a question before discovering the result is empty.

## Joins and inserts (50k, base `b6d7c42`)

`labs/data/sql_join_insert_50k.json`, 3 passes, all digests match.

| Case | Base | Combined | Speedup |
| --- | ---: | ---: | ---: |
| `join_limit_narrow` | 191.250 ms | 7.530 ms | 25.4x |
| `join_limit_star` | 361.840 ms | 10.620 ms | 34.1x |
| `join_limit_offset` | 245.480 ms | 53.050 ms | 4.6x |
| `join_limit_left` | 190.910 ms | 7.360 ms | 25.9x |
| `join_both_filtered_limit` | 936.270 ms | 699.870 ms | 1.34x |
| `join_both_filtered_target` | 111.180 ms | 15.380 ms | 7.2x |
| `join_group_eq` | 29.890 ms | 17.270 ms | 1.73x |
| `join_composite_limit` | 1.620 ms | 1.080 ms | 1.50x |
| bulk literal insert | 22,273 rows/s | 29,083 rows/s | 1.31x |
| transactional parameterized insert | 25,385 rows/s | 31,035 rows/s | 1.22x |

`join_both_filtered_limit` is still 700 ms and is the one join shape the
streaming pass does not reach: both sides carry predicates, so neither side can
be streamed past the other. It is the next join task, and it is a rewrite of
the two-filter merge rather than a tune.

## AUTOINCREMENT inserts (2k rows, base `69a8de3`)

`labs/data/sql_autoincrement_insert.json`, 3 trials, digests match.

| Case | Base | Combined | Change |
| --- | ---: | ---: | ---: |
| `txn_autoincrement_insert` | 3,353.98 ms (596 rows/s) | 64.67 ms (31,783 rows/s) | 51.9x |
| `txn_explicit_id_insert` (control) | 76.45 ms | 61.36 ms | 1.2x |

Autoincrement is now 0.95x the explicit-id control, which is the point of
#226: the key no longer costs a store probe per row. The control's own 1.2x is
the T330 insert-plan memo.

## 1v1 at 100k rows, 200 queries

`labs/data/sql_1v1_100k.json`, p50 unless noted. This is the first committed
1v1 receipt; earlier numbers lived only in the T330 report.

| Engine | point_get | range_count | filter_agg | group_by | join | order_limit | update/s | delete/s | bulk rows/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mycelium | 0.06 ms | 2.71 ms | 12.13 ms | 95.79 ms | 88.58 ms | 0.18 ms | 3,260 | 2,877 | 29,397 |
| sqlite 3 | 0.01 | 0.29 | 3.28 | 65.25 | 3.79 | 0.04 | 8,165 | 16,166 | 420,435 |
| postgres 17 | 0.17 | 1.88 | 1.40 | 11.03 | 1.93 | 0.21 | 1,595 | 1,685 | 46,898 |
| mysql 8.4 | 0.30 | 1.41 | 4.18 | 77.96 | 4.38 | 16.02 | 376 | 439 | 84,129 |

All six read shapes agree across the four engines on digest. Mycelium leads
PostgreSQL on `point_get` (2.8x), `order_limit` (1.2x), `update` (2.0x), and
`delete` (1.7x); PostgreSQL leads on the aggregate shapes and on insert.

## Search gate

`python -m experiments.search_perf --count 20000 --dim 64 --queries 100`
against `labs/data/search_perf_baseline_20k.json`: **0 failures**, bytes per
query identical at 12,800. The payload-index work changed filtered plans, not
the unfiltered search plan the gate pins, so the CI baseline stays valid and
no search receipt needs refreshing.

## Reproduce

```bash
git worktree add /tmp/base-2509bac 2509bac
git worktree add /tmp/base-b6d7c42 b6d7c42
git worktree add /tmp/base-69a8de3 69a8de3

PYTHONPATH=/tmp/base-2509bac python experiments/payload_cross_field_and_speed.py --count 50000 --repeats 7 --out /tmp/cf_base.json
python experiments/payload_cross_field_and_speed.py --count 50000 --repeats 7 --out /tmp/cf_now.json
PYTHONPATH=/tmp/base-2509bac python experiments/sql_filtered_agg_speed.py --count 50000 --repeats 7 --out /tmp/fa_base.json
python experiments/sql_filtered_agg_speed.py --count 50000 --repeats 7 --out /tmp/fa_now.json
PYTHONPATH=/tmp/base-b6d7c42 python experiments/sql_join_insert_bench.py --rows 50000 --out /tmp/ji_base.json
python experiments/sql_join_insert_bench.py --rows 50000 --out /tmp/ji_now.json
PYTHONPATH=/tmp/base-69a8de3 python experiments/sql_autoincrement_insert.py --rows 2000 --repeats 3 --out /tmp/ai_base.json
python experiments/sql_autoincrement_insert.py --rows 2000 --repeats 3 --out /tmp/ai_now.json
python -m experiments.sql_1v1 --rows 100000 --queries 200 --reopen --out /tmp/one_v_one_100k.json
```

The receipts keep the base/candidate pair shape the branch reports used, with
`candidate_ref` added so a later pass can tell which tree the candidate column
describes.

## Correctness

Full suite on `dec7bae`: 3,520 passed, 31 skipped. Corpora: PostgreSQL 90/90,
MySQL 90/90, SQLite 59/59; shared conformance 15/15. Every refreshed receipt
records `digest_match: true` for every case.
