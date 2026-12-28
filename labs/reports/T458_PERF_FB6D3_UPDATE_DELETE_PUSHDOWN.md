# T458-PERF-FB6D3: exact payload pushdown for non-point UPDATE/DELETE

Task: `T458-PERF-FB6D3`. Worktree: `w-t458`, branch
`hypha/t458-update-pushdown`, base `6f2b742f` (`staging`).
Date: 2026-12-28.

## What changed

- `Engine._write_pushdown_filter` translates a single-table UPDATE/DELETE
  `WHERE` clause through the existing `to_json_filter` path. It only accepts
  unqualified or target-table-qualified columns and returns `None` for
  anything not provably exact. SQLite ranges still require the existing
  `range_pushdown_allowed` homogeneous-kind check; transactions do not use
  base-store range kind checks because staged rows can add kinds.
- `Engine._write_pushdown` asks `store.payload_plan(filter)` on a plain
  `MyceliumDB`. A selective exact key set (less than half the visible table)
  is passed to `_collection_rows(extra_keys=...)` so both equality/OR filters
  and multi-operator ranges skip the scan heuristic and read only matches. A
  selective conservative candidate set is used the same way; empty exact sets
  return no rows; broad or unknown plans stay on the normal full scan so the
  compiled SQL predicate runs once without filter overhead.
- `_update` and `_delete` use this plan instead of only
  `_homogeneous_range_filter`. The compiled SQL predicate still guards every
  returned row. Point-key paths, primary-key reads, `UPDATE ... FROM`,
  `DELETE ... USING`, triggers, foreign keys, key-changing updates, `RETURNING`,
  NOT NULL and row-value validation are unchanged. A transaction or other
  non-`MyceliumDB` source keeps the exact payload filter for its own scan.

Files changed: `mycelium_ext/adapters/sql/executor.py`,
`tests/test_sql_update_delete_pushdown_t458.py`,
`experiments/sql_update_delete_pushdown_speed.py`.

## Paired measurements

Receipt: `labs/data/sql_update_delete_pushdown_t458_fb6d3.json`.

Command:

```bash
PYTHONPATH="$PWD:../.pydeps" \
  python3 -m experiments.sql_update_delete_pushdown_speed \
  --baseline ../base-t458 --candidate . --rounds 5 --rows 30000 \
  --out labs/data/sql_update_delete_pushdown_t458_fb6d3.json
```

Five alternating baseline/candidate worker subprocesses on a deterministic
30,000-row table (`auto_flush=False`, `log=False`, `fsync=False`, payload
index built). The driver verified that baseline workers imported
`base-t458/mycelium` and candidate workers imported `w-t458/mycelium`. Every
shape matched command tags and the final table digest across both trees
(`digest_match: true`). Values are per-round worker medians in milliseconds.

| shape | baseline median (range) | candidate median (range) | speedup | noise |
| --- | ---: | ---: | ---: | --- |
| `update_eq_and` (`WHERE tenant=? AND n=?`, `UPDATE 30`) | 104.583 (92.887-148.177) | 1.972 (1.750-2.900) | **53.04x** | ranges do not overlap |
| `update_or` (`WHERE n=? OR n=?`, `UPDATE 60`) | 140.267 (107.386-150.567) | 4.891 (2.358-5.980) | **28.68x** | ranges do not overlap |
| `update_range` (`WHERE price>=? AND price<?`, `UPDATE 1`) | 41.214 (32.185-57.352) | 4.145 (2.715-7.859) | **9.94x** | ranges do not overlap |
| `update_residual_control` (`WHERE n+0=?`, fallback) | 115.622 (109.319-140.064) | 122.910 (102.262-151.859) | not claimed | **ranges overlap: noise; control is the unchanged full-scan path** |
| `delete_eq` (`DELETE ... WHERE price=?`, `DELETE 1`) | 153.591 (131.208-193.870) | 12.499 (8.214-17.392) | **12.29x** | ranges do not overlap |
| `delete_range` (`DELETE ... WHERE price>=? AND price<?`, `DELETE 1`) | 57.644 (46.200-67.482) | 18.106 (11.768-21.978) | **3.18x** | ranges do not overlap |

The residual control intentionally falls back to the full scan and its ranges
overlap; no speedup ratio is claimed for it. The pushdown shapes all separate
cleanly. Raw per-round and per-repeat samples are in the receipt.

## Tests

New `tests/test_sql_update_delete_pushdown_t458.py` (10 passed) covers:

- fast vs forced-full-scan agreement across PostgreSQL, MySQL, and SQLite for
  equality AND, OR, homogeneous range, `BETWEEN`, `IN`, `IS NULL`, `IS NOT
  NULL`, combined OR/AND, residual expression fallback, and `RETURNING`;
- observability that exact filters reach `payload_plan` for equality AND and
  OR/range shapes;
- mixed-kind SQLite range refusal (filter is `None`, scan gets no filter) and
  exact agreement with the full scan;
- missing/null payload fields with `IS NULL`, `<>` and equality;
- triggers, `RETURNING`, composite key changes, and staged rows inside a
  transaction.

Additional focused runs:

```bash
PYTHONPATH="$PWD:../.pydeps" python3 -m pytest -q \
  tests/test_sql_update_delete_pushdown_t458.py \
  tests/test_sql_point_update.py tests/test_sql_update_bulk_path.py \
  tests/test_sql_update_from.py tests/test_sql_update_from_index.py \
  tests/test_sql_range_pushdown.py tests/test_update.py \
  tests/test_update_where.py tests/test_update_range.py \
  tests/test_count_delete_where.py tests/test_prefix_delete.py \
  tests/test_sql_point_delete_compaction.py
# 116 passed, 1 skipped

PYTHONPATH="$PWD:../.pydeps" python3 -m pytest -q tests/test_sql_path_fuzz.py
# 28 passed

PYTHONPATH="$PWD:../.pydeps" python3 -m pytest -q \
  tests/test_sqlite_foreign_keys.py tests/test_sqlite_triggers.py \
  tests/test_sql_key_range.py tests/test_sql_in_list.py \
  tests/test_sql_planner.py tests/test_sql_filter_scan_refs.py \
  tests/test_sql_payload_refs.py
# 168 passed
```

`py_compile` and `git diff --check` passed on the changed files.

## Integrated follow-up (T459 + T460)

T459 wires filtered transaction scans to exact base payload-index candidates,
so T458's exact filter now reaches a fast scan inside `BEGIN`. Paired on the
merged tree (`labs/data/sql_engine_integrated_t458_t460.json`): transaction
equality update 150.354 -> 0.175 ms (860.6x), equality delete 166.834 ->
0.0741 ms (2251x), range update 176.394 -> 120.908 ms (1.46x non-overlap),
and range delete medians 187.253 -> 159.943 ms with overlapping ranges (no
speedup claim). See `T458_T460_ENGINE_INTEGRATED_PERF.md`.

## Limits

- Only single-table UPDATE/DELETE without `UPDATE ... FROM` / `DELETE ... USING`
  candidates use the new pushdown; those statements keep their existing
  source-join path.
- The `MyceliumDB` exact-key fast path requires an index plan; a table with no
  payload index falls back to a full scan when the plan is unknown.
- Transaction sources apply the exact JSON filter through T459's transaction
  fast scan, which uses exact base payload-index candidates and the staged
  overlay; SQLite staged range writes still keep the full range scan.
- Broad filters intentionally skip candidate materialization; no format, API,
  or default-path change is made.
