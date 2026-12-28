# T451-PERF-S5FCQ: INSERT fast-path coercion and single-row quick cache

Task: `T451-PERF-S5FCQ`. Branch: `hypha/engine-wins-7`, base `82d71b04`.
Date: 2026-12-28.

## What changed

- **Exact-type passthrough for SQLite affinity coercers.** `sqlite/affinity.py`
  now exposes `coercer_fast_kind()` for the exact scalar classes a coercer
  leaves unchanged: `str` for TEXT, `int` inside the SQLite 64-bit range for
  INTEGER, and `float` for REAL. `_insert_fast_plan` records that fast type per
  payload column and for the primary key. `_insert_fast` checks the value's
  exact type once and skips the coercer call for the common case; everything
  else (bool, subclasses, out-of-range integers, numeric text, blobs, NULLs)
  still calls the original coercer. This removes the 500k affinity calls in
  the 100k-row write profile while keeping every coercion result and error
  order unchanged.
- **Precomputed plan fields and loop locals.** `_insert_fast_plan` now
  precomputes the plain-payload layout and required-name set. `_insert_fast`
  uses precomputed fast types, hoists the zero-vector row buffer, avoids a
  per-row list for single-row statements, and binds the row append/seen methods
  outside the loop.
- **Single-row quick cache.** `_insert_fast_memo` remembers the resolved
  `(statement, target, schema generation, table, fast descriptor)` for a
  repeated parameterized local INSERT, so the row-at-a-time lane does not
  re-walk `_write_table` and `_insert_plan` on every statement. The entry is
  invalidated by `_invalidate_schema_plans`, requires `self.db` identity
  equality (so transaction targets never leak across COMMIT/ROLLBACK), is not
  used for attached tables, and keeps the read-only check, key-presence check,
  duplicate-key rejection, and missing-parameter behavior on every call.

Files changed: `mycelium_ext/adapters/sql/executor.py`,
`mycelium_ext/adapters/sql/sqlite/affinity.py`,
`tests/test_sql_insert_fast_cache.py`, `experiments/sql_insert_fast_speed.py`,
`labs/data/sql_insert_fast_t451_s5fcq.json`.

## Paired measurement

`experiments/sql_insert_fast_speed.py --rows 100000 --batch 1000 --rounds 7`
ran baseline (`82d71b04`, read-only worktree) and candidate workers in
alternating order. Every run checks both lane digests and row counts against
the baseline; all match.

| lane | baseline median rows/s | candidate median rows/s | median speedup | baseline min-max | candidate min-max |
| --- | ---: | ---: | ---: | ---: | ---: |
| single-row `bulk_insert` | 50,003.8 | 60,944.6 | **1.22x** | 43,380.9-63,322.5 | 56,371.0-66,039.0 |
| batch `bulk_insert_batch` | 82,771.1 | 87,490.6 | **1.06x** | 73,185.4-97,493.3 | 78,871.3-98,886.2 |

The host is shared and noisy: the run ranges overlap, so the single-row median
gain (about +22%) is the reliable win and the batch median gain (about +6%) is
small. A separate post-change profile confirms the affinity coercer functions
are no longer in the top frames; the remaining batch time is dominated by
`_insert_fast` row construction and transaction staging/key checks, which are
outside this task's files.

Receipt: `labs/data/sql_insert_fast_t451_s5fcq.json`.

## Tests

```bash
PYTHONPATH=/workspace/chats/082a3af6c60337dfb75df414/.pydeps python3 -m pytest -q \
  tests/test_sql_insert_fast_cache.py tests/test_sql_insert_fast_path.py \
  tests/test_sql_insert_batch.py tests/test_sql_prepared_insert_cache.py \
  tests/test_sql_bulk_insert.py tests/test_sql_insert_floor.py \
  tests/test_sql_key_affinity.py tests/test_sql_row_values.py \
  tests/test_sql_engine.py tests/test_sql_c4.py tests/test_sql_completion.py
```

**278 passed.** `python3 -m py_compile` and `git diff --check` passed.

New `tests/test_sql_insert_fast_cache.py` covers fast-vs-general payload
agreement for bool, numeric text, out-of-range integer, non-integral float, and
Inf values; the quick path skipping catalog/plan lookup after the first row;
schema-change cache clearing; transaction target switching and rollback; and
duplicate/read-only rejection.

## Integrated rerun (with T452 and T453)

`experiments/sql_insert_fast_speed.py --rounds 7` rerun with the integrated
`rnd-151` tree as candidate (`labs/data/sql_insert_fast_t451_s5fcq_integrated.json`)
gave single-row `bulk_insert` 48,432 -> 79,610 rows/s (1.64x; ranges overlap
40,002-58,712 vs 34,352-95,691 because one candidate run was low) and batch
`bulk_insert_batch` 81,442 -> 99,907 rows/s (1.23x; slight overlap 87,849-88,931).
Both lane digests matched; the medians are positive, but the range overlap is
noisy and is not a clean separation.

## Limits

- The fast coercer check is SQLite-specific; other dialects get `fast_type =
  None` and keep the existing general coercion calls.
- The batch lane gain is small and host noise overlaps the ranges. The
  single-row lane is the clear measured win.
- `_insert_fast` still checks every row and writes the full payload dict; this
  task does not change transaction staging or payload-index commit work.
