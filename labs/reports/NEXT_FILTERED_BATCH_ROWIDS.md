# Filtered batch search with row-id candidates

Date: 2026-12-22
Base: `hypha/next-wins-2` (`2ff1076`, including PR #215 and the six new wins)

## Gap

Exact filtered `search_batch(where=...)` built Python key-string sets in the
payload index, returned that set through `MyceliumDB._matching_keys`, and then
rebuilt a set of integer row ids in `nearest_batch_keys`. On 1M rows the
previous report measured 131.7 ms for a 10% range against 90.1 ms for direct
ranking, and 1392 ms for a full-range filter against 988 ms direct. Narrow
filters were close; wide filters paid for both key-set conversions.

## Change

- `mycelium/payload_index.py`: add `exact_candidate_ids(where, index, key_to_id)`.
  It mirrors the exact shape rules of `exact_candidate_keys` and returns sorted
  int64 row ids, not key strings. Postings and ordered slices map directly to
  ids; small results sort ids, wide results scatter into a boolean mask and use
  `flatnonzero`. `$and`/`$or` combine id arrays; `$ne`, `$nin`, `$exists` false,
  and other wide complements use masks. Unsupported, conservative, non-scalar,
  or uncertain shapes return `None`. No snapshot, WAL, JSON, or payload-index
  binary format changed.
- `mycelium/store/kv.py`: add `_exact_payload_row_ids(where)`, which builds the
  payload index lazily like `payload_plan` and returns `None` for fallback
  shapes or a missing key mapping. Add `_nearest_batch_ids`, `_nearest_batch_rank`,
  and `_nearest_batch_mapped` so filtered batch search can rank resolved row ids
  without a key set. The lazy compact-graph subset path still decodes only the
  selected rows. Public `nearest_batch_keys(keys=...)` keeps its existing API.
  Row ids are derived from the current `_key_to_id` on each call, so there is no
  cache to invalidate after inserts, updates, deletes, or reload.
- `mycelium/db.py`: `_search_batch` tries `_exact_payload_row_ids` for exact
  filters and calls `_nearest_batch_ids` for both public and internal-reference
  batch search. Empty matches return `[[] ...]` without loading vectors.
  Conservative/unsupported filters, wrappers without the new helpers, and calls
  that pass extra store kwargs keep the existing `_matching_keys` /
  `nearest_batch_keys` path. Public results still own cloned payloads.

## Measurements

Host: shared CPU container; native extension unavailable (`MYCELIUM_NATIVE=auto`,
pure Python/NumPy fallback). Each round alternates the old key-set path and the
new row-id path, warms once, and reports the median of timed trials. CPU time is
`process_time`; every case checks matching result digests (keys and exact float
hex distances).

### 50,000 rows x 64D, 16 queries, k=10, 3 rounds, 2 trials

| Case | Candidates | Old key-set median | New row-id median | Speedup median (range) | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| equality 1% | 500 | 1.0755 ms | 1.0454 ms | 1.09x (0.88-1.24x) | match |
| range 10% | 5,000 | 6.4372 ms | 5.0921 ms | 1.26x (1.22-1.31x) | match |
| `$or` pair 2% | 1,000 | 2.8847 ms | 2.9120 ms | 0.99x (0.79-1.00x) | match |
| range all | 50,000 | 52.6014 ms | 28.0941 ms | 1.87x (1.51-2.80x) | match |

### 1,000,000 rows x 64D, 4 queries, k=10, 2 rounds, 1 trial

| Case | Candidates | Old key-set median | New row-id median | Speedup median (range) | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| equality 1% | 10,000 | 75.1195 ms | 16.9924 ms | 4.66x (1.21-8.12x) | match |
| range 10% | 100,000 | 171.8451 ms | 111.3999 ms | 1.54x (1.53-1.56x) | match |
| `$or` pair 2% | 20,000 | 39.2244 ms | 35.9316 ms | 1.10x (0.89-1.32x) | match |
| range all | 1,000,000 | 1372.3284 ms | 817.9764 ms | 1.68x (1.66-1.69x) | match |

The 1M equality range is wide because the host is shared and that case ran only
two rounds; the wide-filter rows are the stable evidence. Narrow filters show
little or no gain because ranking dominates and their key sets are small.

Receipts: `labs/data/filtered_batch_rowids_50k.json` and
`labs/data/filtered_batch_rowids_1m.json`.

Reproduce:

```bash
python3 -m experiments.filtered_batch_rowids_speed \
  --count 50000 --queries 16 --trials 2 --rounds 3 \
  --out labs/data/filtered_batch_rowids_50k.json
python3 -m experiments.filtered_batch_rowids_speed \
  --count 1000000 --queries 4 --trials 1 --rounds 2 \
  --out labs/data/filtered_batch_rowids_1m.json
```

## Verification

- `tests/test_filtered_batch_rowids.py` (18): exact row ids match brute-force
  predicate matches and the forced old path across equality, `$eq/$ne/$in/$nin`,
  ranges, `$exists`, `$and`, `$or`, duplicate `$or`, top-level multi-field
  filters, missing/null values, public and internal references, and payload
  ownership; a spy proves exact batch search does not call `_matching_keys`; a
  lazy-built index test; unsupported shapes return `None` and fall back; row ids
  stay correct after put, replacement, delete, `delete_many`, and snapshot
  reload; public `nearest_batch_keys` still matches internal refs.
- Focused suite: **171 passed, 1 skipped, 1 warning** across the new tests,
  filtered search, payload index, filters, lazy graph search, KV, serving refs,
  transactions, DB contract, core safety, search budget, HTTP API, get-many,
  and SQL search refs.
- Sidecar tests: **36 passed**.
- `compileall`, `git diff --check`: passed.

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback because
  the native extension is unavailable in this worktree. The earlier 1M native
  receipts were not rerun, so do not compare these absolute times directly with
  them.
- Key strings remain the payload index's stored postings for all other callers;
  this change adds a row-id read path only for exact filtered batch search.
- Non-exact/conservative shapes and calls with extra store kwargs keep the old
  key-set path by design.
- The 1M run has two rounds and one trial per side; it is evidence for the wide
  key-set removal, not a precision benchmark.
