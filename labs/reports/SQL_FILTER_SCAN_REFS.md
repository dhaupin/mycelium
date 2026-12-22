# SQL pushed-filter scans without boundary payload copies

Date: 2026-12-21
Base: `staging` `d5987dd8a9ca9c3a53dbf1dadd12ab9dcac0e9c6`

## Change

The SQL executor still reached the public `db.scan()` API for pushed payload
filters. Public `scan()` clones every returned payload at the page boundary,
including scans where the executor only inspects rows or copies nested values
at its own result edge.

- `mycelium/db.py`: public `scan()` now delegates to a shared `_scan_page()`
  implementation with owned payloads. New internal `_scan_ref_page()` uses the
  same bounds, filter, cursor, validation, and vector behavior, but returns
  stored payload references instead of clones. `scan()` still clones every
  payload, so its callers keep owned values.
- `mycelium_ext/adapters/sql/executor.py`: `_scan_ref_page()` helper selects
  the internal page for an exact `MyceliumDB` and falls back to public
  `db.scan()` for other stores. Pushed-filter scans now use it in:
  - `_scan_rows()` when `plan.where` is pushed;
  - `_key_range_rows()` when a payload `where` is pushed (paged loop and
    stopped page);
  - `_fast_join_count_single()` and `_fast_join_count_direct()` entry scans;
  - `_collection_rows()` pushed-filter chunks.
- Result ownership stays at the projection edge: `_result_value()` still
  copies nested dict/list/tuple values for normal, filtered, joined, grouped,
  distinct, and `RETURNING` results. The write paths still clone payloads
  through `put()`/`put_many()` before storing them.

`tests/test_sql_filter_scan_refs.py` adds tests for internal reference sharing
against public scan copies, pushed-filter SQL paths with public `db.scan()`,
`payload_for_key()`, and `iter_payloads()` set to fail, result ownership for
filtered rows and filtered `UPDATE ... RETURNING`, and the non-`MyceliumDB`
fallback helper. `tests/test_sql_range_pushdown.py` now spies on
`_scan_ref_page()` because the SQL pushed-filter path uses the internal scan.

`experiments/sql_filter_scan_speed.py` builds the deterministic 50k x 8D SQL
corpus, times seven filtered scan shapes, and compares baseline and candidate
source trees in alternating subprocesses. Every round records a SHA-256 digest
of all result columns and rows.

## Results

50,000 rows, d8, 6 alternating rounds, best of 3 per round, CPU 0. Values are
the median across rounds; speedup is the median of per-round baseline/candidate
ratios. All digests matched.

| Case | Baseline median (ms) | Candidate median (ms) | Speedup | Range |
| --- | ---: | ---: | ---: | --- |
| `filtered_scan_rows`: `SELECT id, n, s FROM docs WHERE n < 500` (25,000 rows) | 118.32 | 92.86 | 1.22x | 1.12-1.40x |
| `filtered_range_rows`: key range + `n < 500` (20,000 rows) | 123.03 | 109.23 | 1.11x | 1.06-1.24x |
| `filtered_range_page`: key range + `n < 500 ORDER BY id LIMIT 1000` | 6.54 | 5.47 | 1.15x | 1.03-1.36x |
| `filtered_join_rows`: filtered primary-key join `LIMIT 500` | 162.06 | 148.14 | 1.07x | 1.02-1.14x |
| `filtered_join_probe_rows`: filtered join probe (2,500 rows) | 190.96 | 179.50 | 1.05x | 0.96-1.15x |
| `filtered_join_both_rows`: both sides filtered, `LIMIT 1000` | 259.77 | 240.00 | 1.09x | 0.88-1.21x |
| `filtered_join_count`: filtered join count | 21.93 | 19.27 | 1.13x | 0.91-1.34x |

Receipt: `labs/data/sql_filter_scan_50k.json`.

Reproduce:

```bash
python3 experiments/sql_filter_scan_speed.py --count 50000 --trials 3 --cpu 0 \
  --alternating-median --rounds 6 --baseline-source ../filter-refs-base \
  --candidate-source . --out labs/data/sql_filter_scan_50k.json
```

## Verification

- `tests/test_sql_filter_scan_refs.py` plus SQL, scan, range, and core safety
  tests: 1632 passed, 5 skipped.
- `scripts/check_docs.py`, `scripts/check_release.py`,
  `scripts/check_extensions.py`, `scripts/task_ids.py check`, and
  `git diff --check`: passed.
- `experiments/sql_conformance.py`: passed (see output below).

## Limits

- Measurements are one shared sandbox host. The alternating harness disables GC
  during each timed trial to reduce allocator noise; the gain comes from fewer
  payload copies, not from a new index or format.
- The join cases still copy payloads in other boundary calls such as
  `get_many()` key probes, so their speedup is smaller than the pure scan case.
- DDL scans, key-like/key-prefix scans without a payload `where`, and
  non-`MyceliumDB` wrappers still use the public `db.scan()` boundary.
- This is not a full-suite local run; CI runs the full Python matrix.
