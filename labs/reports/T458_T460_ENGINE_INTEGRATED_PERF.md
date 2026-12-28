# T458-T460 integrated engine wins: filtered writes, transaction scans, filters

Tasks: `T458-PERF-FB6D3`, `T459-PERF-3A8K7`, `T460-PERF-0PBFP`.
Base: `6f2b742f` (`staging`). Date: 2026-12-28.

## What merged

- **T458-PERF-FB6D3** (`mycelium_ext/adapters/sql/executor.py`): exact SQL
  payload-filter pushdown for single-table non-point UPDATE/DELETE. Selective
  exact payload-index key sets drive the candidate scan while the compiled SQL
  predicate still guards every row; point/PK paths, joins, triggers, foreign
  keys, key changes, row-value checks, mixed-kind SQLite ranges, and unknown
  plans keep their existing behavior.
- **T459-PERF-3A8K7** (`mycelium/transactions.py`): filtered and paged
  transaction scans use exact base payload-index candidates plus the staged
  overlay, avoiding a full records dictionary and vector copies for every base
  row. Missing/unloaded/raising index paths keep the old full-row fallback;
  cursors, prefix/reverse/limit/include_vectors and owned/ref payload semantics
  are preserved.
- **T460-PERF-0PBFP** (`mycelium/filters.py`): specialized compiled payload
  predicates for scalar equality, membership, `$exists`, and single/multiple
  range operators. Semantics are unchanged for missing values, bool vs number,
  int/float/NaN, strings, nested values, custom mappings, and validation errors.

Each task has its own paired receipt, report, changelog fragment, and tests.
Before this wave, T455-PERF-77FYF fixed the T453 first ordered read regression
with a lazy ordered page view. Its paired timing ranges overlap, so no T455
speedup ratio is claimed; the structural test proves pending deltas stay
unmaterialized. The clean direct write-only win is 13.03 -> 1.427 ms (9.13x)
vs the original baseline.

## Individual paired receipts

| task | receipt | clear signal | noise / overlap |
| --- | --- | --- | --- |
| T458 | `labs/data/sql_update_delete_pushdown_t458_fb6d3.json` | 30k rows, 5 rounds: update equality+AND 104.583 -> 1.972 ms (53.04x), OR 140.267 -> 4.891 (28.68x), range 41.214 -> 4.145 (9.94x), delete equality 153.591 -> 12.499 (12.29x), delete range 57.644 -> 18.106 (3.18x); ranges non-overlap | residual-expression control medians 115.622 -> 122.910, ranges overlap = noise/no claim; intentionally unchanged full scan |
| T459 | `labs/data/transaction_scan_t459_3a8k7.json` | 50k rows, 5 rounds, direct transaction scans: range limit 5 196.967 -> 9.042 ms (21.78x), range+vectors 179.023 -> 9.818 (18.23x), equality 176.035 -> 0.745 (236.16x), `n<500` limit 1000 170.305 -> 13.230 (12.87x), unfiltered limit 5 146.365 -> 4.421 (33.11x), all non-overlap; SQL inside `BEGIN`: equality 211.314 -> 1.724 (122.57x), range 232.445 -> 15.255 (15.24x), non-overlap | wide SQL `n<500` (25k rows) medians 347.116 -> 164.358, ranges overlap (one candidate outlier) = noise/no claim |
| T460 | `labs/data/filter_compile_t460_0pbfp.json` | direct predicates, 20k payloads, 6 rounds: two-field range 13.399 -> 4.278 ms (3.13x), equality 12.565 -> 2.768 (4.54x), `$in` 7.888 -> 4.324 (1.82x), range+`$ne` 16.705 -> 7.615 (2.19x), `$or` ranges 24.005 -> 10.562 (2.27x); non-overlap | direct `range_n` medians 13.455 -> 4.940, ranges overlap at one edge outlier = noise/no claim; all SQL pushed-filter scan/count shapes have overlapping ranges = noise/no claim; matching digests are the SQL check |

## Integrated paired run (T458 + T459 + T460 on merged `rnd-151`)

Receipt: `labs/data/sql_engine_integrated_t458_t460.json`.
Driver: `experiments/sql_engine_integrated_t458_t460_speed.py`.
20,000-row embedded SQL table with a loaded payload index, 5 alternating
baseline (`base-t458` at `6f2b742f`) and candidate worker rounds, 3 timed
trials per shape with `ROLLBACK`. State digests and per-query result digests
match (`digests_match: true`). Values are per-round worker medians; ranges span
the five rounds.

| shape | baseline median (range) ms | candidate median (range) ms | speedup | noise |
| --- | ---: | ---: | ---: | --- |
| transaction `UPDATE ... WHERE tenant=? AND n=?` | 150.354 (141.836-167.866) | 0.175 (0.145-1.330) | **860.6x** | ranges non-overlap |
| transaction `UPDATE ... WHERE price>=? AND price<?` | 176.394 (153.836-228.650) | 120.908 (118.115-136.908) | **1.46x** | ranges non-overlap |
| transaction `DELETE ... WHERE price=?` | 166.834 (160.143-190.451) | 0.074 (0.072-0.079) | **2251x** | ranges non-overlap |
| transaction `DELETE ... WHERE price>=? AND price<?` | 187.253 (178.635-247.560) | 159.943 (144.202-185.020) | not claimed | **ranges overlap = noise** |
| transaction `SELECT ... WHERE tenant=? AND n=? LIMIT 10` | 77.218 (72.685-113.034) | 0.235 (0.201-0.352) | **328.7x** | ranges non-overlap |
| transaction `SELECT ... WHERE n>=? AND n<? LIMIT 100` | 80.105 (72.886-86.010) | 1.309 (1.112-1.669) | **61.2x** | ranges non-overlap |

Reading: T458's exact filter reaches T459's transaction scan for equality
writes, producing three-digit speedups inside `BEGIN`. SQLite transaction range
writes still skip payload range pushdown because staged rows can add storage
classes; they only get T459's unfiltered transaction-scan reflection, so range
update is 1.46x and range delete ranges overlap (no speedup claim). No format,
API, or default path changed.

## Tests

Merged targeted suite (47 files covering filters, transactions, payload index,
SQL update/delete/read/order/plan/fuzz/FK/trigger paths and all new tests):

- system Python with `.pydeps`: **809 passed, 4 skipped, 2 failed** only in the
  two subprocess receipt replays because the system Python lacks
  `gistory_sync`;
- those two files under `.venv/bin/python`: **4 passed**;
- earlier post-merge focused run before the broad sweep: **398 passed, 2
  skipped**;
- new integrated test `tests/test_sql_engine_integrated_t458_t460.py`: **2
  passed**; it proves transaction UPDATE/DELETE pass exact filters into the
  transaction fast scan and compares against forced full-scan results with
  staged puts/updates/deletes.

## Release checks (0.5.1 prepared, not tagged/published)

After the merge and bookkeeping updates: `scripts/task_ids.py check` (343 rows,
max T460), `scripts/check_release.py --tag v0.5.1`, `scripts/generate_releases.py
--check`, `scripts/live_frame.py --check` (5 frames match), `scripts/check_docs.py`
(493 markdown files, 0 missing links, 0 version drift), the changelog gate
(`0.5.1` top release, 12 fragments open), `tests/test_search_perf.py` (7
passed), `npm run doctor` (52 gates, 0 failed), and `npm run check` (42 gates,
PASS) all passed. No tag or publish was performed.

## Limits

- T458 is exact-filter only: broad plans, residual expressions, mixed-kind
  SQLite ranges, and `UPDATE ... FROM` / `DELETE ... USING` keep the full scan.
- T459's filtered shortcut needs an already-loaded exact payload index; an
  unloaded/non-exact index keeps the old exact full-row fallback.
- T460 is a pure predicate-evaluation win; SQL scan/count integration remains
  host-noise dominated and is not claimed as a clean speedup.
- No tag or publish was done; version surfaces remain prepared at `0.5.1`.
