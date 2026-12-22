# SQL key-probe batches without boundary payload copies

Date: 2026-12-22
Base: `staging` `fd6c41c1a2e0cec6efb954582f0389787f23ce24`

## Change

The SQL executor still reached the public `db.get_many()` batch API for key
probes. Public `get_many()` clones every returned payload at the batch
boundary, including probes where the executor only counts rows, reads fields,
or copies nested values at its own result edge.

- `mycelium/store/kv.py`: public `get_many()` now delegates to a shared
  `_get_many(owned=True)` implementation. New internal `_get_many_refs()` uses
  the same miss handling, vector copies, and vector-loaded check with
  `owned=False`, so it returns stored payload references instead of clones.
- `mycelium/db.py`: public `get_many()` now delegates to a shared
  `_get_many(owned=True)` implementation with the same key validation, order,
  duplicate, and miss behavior. New internal `_get_many_refs()` calls the
  store's internal batch when present and falls back to public
  `store.get_many()` otherwise. Public `get_many()` still clones every
  payload, and both forms still copy vectors.
- `mycelium_ext/adapters/sql/executor.py`: `_get_many_refs()` helper selects
  the internal batch for an exact `MyceliumDB` and falls back to public
  `db.get_many()` for other stores. The three remaining SQL `get_many()` call
  sites now use it:
  - `_primary_key_not_in_count()` for primary-key `NOT IN` counts;
  - `_probe_key_rows()` for primary-key `IN` and composite-key batches, used
    by `SELECT`, `UPDATE`, and `DELETE`;
  - `_order_index_rows()` for ordered-index pages.
- Join probes were checked separately. Primary-key join probes and filtered
  join probes use `_join_index_probe()`, `_probe_entries()`, and
  `_collection_rows(extra_keys=...)`, which already read through
  `_payload_reader()` or internal scan pages. They do not call `db.get_many()`.
- Result ownership stays at the projection edge: `_result_value()` still
  copies nested dict/list/tuple values for normal, filtered, joined, grouped,
  distinct, and `RETURNING` results. Write paths still clone payloads through
  `put()`/`put_many()`/`write_batch()` and transaction puts, and vectors from
  the internal batch are still copies.

`tests/test_sql_key_probe_refs.py` adds tests for internal batch reference
sharing against public `get_many()` copies, SQL key-probe paths with public
`get_many()`, `payload_for_key()`, and `iter_payloads()` set to fail, nested
result ownership for primary-key `IN`, filtered probes, ordered pages, a
joined filtered probe, and `UPDATE ... RETURNING`, plus the non-`MyceliumDB`
helper fallback. `tests/test_sql_in_list.py`, `tests/test_sql_order_limit.py`,
and `tests/test_http_sql_paths.py` now spy on `_get_many_refs()` because the
SQL key-probe paths use the internal batch.

`experiments/sql_key_probe_refs_speed.py` builds the deterministic 50k x 8D
SQL corpus, times six key-probe shapes with 10,000-key `IN`/`NOT IN` lists or
5,000-10,000-row ordered pages, and compares baseline and candidate source
trees in alternating subprocesses. Every round records a SHA-256 digest of all
result columns and rows.

## Results

50,000 rows, d8, 6 alternating rounds, best of 3 trials with 3 repeats per
trial, CPU 0. Values are CPU time (`process_time`) medians across rounds;
speedup is the median of per-round baseline/candidate ratios. All digests
matched.

| Case | Rows | Baseline median (ms) | Candidate median (ms) | Speedup | Range |
| --- | ---: | ---: | ---: | ---: | --- |
| `primary_key_in_rows`: `WHERE id IN (10,000 keys)` | 10,000 | 118.87 | 99.26 | 1.16x | 0.89-1.40x |
| `filtered_primary_key_in_rows`: same plus `n >= 500` | 5,000 | 114.35 | 107.12 | 1.16x | 0.71-1.37x |
| `not_in_count`: `count(*) WHERE id NOT IN (10,000 keys)` | 1 | 70.74 | 54.37 | 1.23x | 1.10-2.42x |
| `filtered_not_in_count`: same plus `n >= 500` | 1 | 77.81 | 53.58 | 1.32x | 0.72-2.22x |
| `ordered_index_page`: `WHERE n >= 500 ORDER BY n LIMIT 10000` | 10,000 | 77.29 | 74.47 | 1.29x | 0.80-1.63x |
| `filtered_ordered_index_page`: `tenant IN (...) ORDER BY n LIMIT 5000` | 5,000 | 50.05 | 35.26 | 1.53x | 0.88-1.75x |

Receipt: `labs/data/sql_key_probe_refs_50k.json`.

Reproduce:

```bash
python3 experiments/sql_key_probe_refs_speed.py --count 50000 --trials 3 \
  --repeats 3 --cpu 0 --alternating-median --rounds 6 \
  --baseline-source ../key-probe-base --candidate-source . \
  --out labs/data/sql_key_probe_refs_50k.json
```

## Verification

- `tests/test_sql*.py`, `tests/test_get_many*.py`, `tests/test_scan.py`,
  `tests/test_ranges.py`, and `tests/test_0_4_core_safety.py`: 1656 passed,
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
- The corpus uses four scalar payload fields. Nested payloads copy more, so
  their savings can be larger; this table keeps the same conservative corpus
  fields as the earlier SQL read benchmarks.
- Public `get_many()` still clones payloads, and non-`MyceliumDB` wrappers
  still fall back to public `get_many()`.
- Single-key point reads (`db.get()`), key-like/key-prefix scans, and public
  `db.scan()` remain unchanged.
- This is not a full-suite local run; CI runs the full Python matrix.
