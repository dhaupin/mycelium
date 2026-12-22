# SQL key scans and point reads without boundary payload copies

Date: 2026-12-22
Base: `staging` `9d325fc` (`perf(sql): read key-probe batches without payload copies (#207)`)

## Change

The SQL executor still reached the public `db.scan()` API for key-like,
key-prefix, DDL, and catalog sample scans, and the public `db.get()` API for
single-key point reads. Public boundaries clone every payload, including
reads where the executor only counts rows, checks existence, or builds results
that copy nested values at the projection edge.

- `mycelium/store/kv.py`: public `get()` now delegates to a shared
  `_get(owned=True)` implementation with the same miss and vector-loaded
  checks. New internal `_get_ref()` uses the same checks and copies vectors,
  but returns the stored payload reference instead of a clone.
- `mycelium/db.py`: new internal `_get_ref()` validates the open state and
  calls the store's internal point read when present, falling back to public
  `store.get()` otherwise. Public `get()` still clones every payload.
- `mycelium_ext/adapters/sql/executor.py`: new `_get_ref()` helper selects
  the internal point read for an exact `MyceliumDB` and falls back to public
  `db.get()` for other stores. It now serves:
  - `_primary_key_rows()` for a single exact primary key;
  - `_match_row()` for vector search and vector join rows;
  - `_existing_row()` for `INSERT ... ON CONFLICT` and update collision checks;
  - `_foreign_key_parent_exists()` for parent existence checks.
  The existing `_scan_ref_page()` helper now serves:
  - `_key_like_rows()` and `_key_prefix_rows()` for key-prefix scans;
  - `_truncate()`, `_rename_table()`, `_rename_column()`, `_drop_column()`,
    and `_drop_table()` for DDL scans.
- `mycelium_ext/adapters/sql/catalog.py`: `Catalog.from_store()` uses the
  internal sample scan for an exact `MyceliumDB` and keeps the public
  `db.scan()` fallback for other stores.
- Result ownership stays at the projection edge: `_result_value()` still
  copies nested dict/list/tuple values for normal, filtered, joined, grouped,
  distinct, and `RETURNING` results. Write paths still clone payloads through
  `put()`/`put_many()`/`write_batch()` and transaction puts, and vectors from
  the internal point read are still copies.

`tests/test_sql_read_refs.py` adds 10 tests: internal point reference sharing
against public `get()` copies, loaded-vector validation, helper and store
fallbacks, catalog sample scan, key-like and key-prefix SQL paths, UPDATE/
DELETE with `RETURNING`, single-key point reads, `INSERT ... ON CONFLICT`,
update key collision checks, vector search and vector join rows, foreign-key
parent checks, rename/drop/truncate/drop-table DDL, and nested result
ownership.

`experiments/sql_read_refs_speed.py` builds a deterministic 50k-row corpus
with a single-key table (`docs`) and a composite-key table (`parts`), times
key-like scans, key-prefix scans, single-key point reads, composite-key point
reads, and a vector search, and compares baseline and candidate source trees
in alternating subprocesses. Every round records a SHA-256 digest of all
result columns and rows.

## Results

100,000 records total (50,000 `docs` rows plus 50,000 `parts` rows), d8, 6
alternating rounds, best of 3 trials with 5 repeats per trial, CPU 0. Values
are CPU time (`process_time`) medians across rounds; speedup is the median of
per-round baseline/candidate ratios. All digests matched.

| Case | Rows | Baseline median (ms) | Candidate median (ms) | Speedup | Range |
| --- | ---: | ---: | ---: | ---: | --- |
| `key_like_single_key`: `WHERE id LIKE 'k001%'` | 1,000 | 5.999 | 3.5189 | 1.64x | 1.26-2.80x |
| `key_like_composite`: `WHERE sku LIKE 's0%'` | 10,000 | 107.3603 | 96.544 | 1.12x | 1.04-1.31x |
| `key_prefix_composite`: `WHERE sku = 's00'` | 1,000 | 10.7998 | 8.6737 | 1.41x | 0.77-1.56x |
| `single_key_point`: `WHERE id = 'k000123'` | 1 | 0.0935 | 0.0963 | 0.98x | 0.86-1.25x |
| `composite_key_point`: composite equality | 1 | 0.1344 | 0.1338 | 1.02x | 0.89-1.30x |
| `vector_search_rows`: `ORDER BY emb <-> ... LIMIT 1000` | 150 | 2.9958 | 2.6993 | 1.07x | 0.75-1.24x |

Receipt: `labs/data/sql_read_refs_50k.json`.

Reproduce:

```bash
python3 experiments/sql_read_refs_speed.py --count 50000 --dim 8 \
  --trials 3 --repeats 5 --cpu 0 --alternating-median --rounds 6 \
  --baseline-source ../read-refs-base --candidate-source . \
  --out labs/data/sql_read_refs_50k.json
```

## Verification

- `tests/test_sql*.py`, `tests/test_get_many*.py`, `tests/test_scan.py`,
  `tests/test_ranges.py`, and `tests/test_0_4_core_safety.py`: 1666 passed,
  6 skipped.
- `scripts/check_docs.py`, `scripts/check_release.py`,
  `scripts/check_extensions.py`, `scripts/task_ids.py check`, and
  `git diff --check`: passed.
- `experiments/sql_conformance.py`: 15/15 shared cases passed for PostgreSQL,
  MySQL, and SQLite.

## Limits

- Measurements are one shared sandbox host. Per-round variance is visible in
  the speedup ranges; the alternating harness uses CPU time and disables GC
  during each timed trial to reduce allocator and scheduler noise.
- The single-key point cases are about 0.1 ms of mostly query parse and plan
  overhead. Removing one small scalar payload copy is within measurement noise
  there; nested or larger payloads have more to save.
- Public `get()`, `get_many()`, and `scan()` still clone payloads for their
  callers, and non-`MyceliumDB` wrappers (including transactions) still fall
  back to the public read methods.
- Vector search still uses public `search_with_budget()`, so `Match.payload`
  copies at the search boundary remain; only SQL's row read uses
  `_get_ref()`. The final `_collection_rows()` fallback for non-`MyceliumDB`
  stores also keeps public `scan()`.
- This is not a full-suite local run; CI runs the full Python matrix.
