# T250-PERF review and T252-PERF - Bulk delete with a loaded payload index

## Problem

`MyceliumDB.delete_many()` and `delete_where()` reach `MyceliumKV._delete_keys()`.
The old implementation removed present keys one at a time in descending index
order. Each deletion shifted the Python lists for keys, vectors, vector basis,
payloads, and optional codes, and called `PayloadIndex.remove()` for each key.
That method uses `bisect` and `list.pop()` on every sorted ordered field, so
bulk deletes with a loaded payload index spent most of their time in per-key
index maintenance and repeated list shifts.

On 50,000 records with a loaded payload index and four ordered payload fields,
a scattered `delete_many` of half the corpus took 688-791 ms before this change.

## Review of T250

- Removed the redundant post-ranking predicate filters and `[:k]` slices from
  `MyceliumDB.search()` and `search_batch()`. The matching-key set already
  applies the compiled predicate, and the subset rankers return at most `k`
  matches.
- Updated `docs/FILTERS.md` and the T250 report: Python filtered search ranks
  matching keys with exact vectors even when the configured search index is
  approximate. Only the `source="codes"` path still filters after ranking
  decoded codes.
- Added an unplannable `$or` filter to `tests/test_filtered_search_prefilter.py`
  so the payload-scan fallback is checked against brute force.

## Change

- Added `PayloadIndex.remove_many(items)`. It removes posting and existence
  entries for each `(key, payload)` pair, records the affected ordered
  `(field, kind)` lists, and filters each ordered list once against the
  removed-key set instead of popping one entry per key.
- Added a shared `_ordered_kind()` helper for the numeric/string ordered-value
  rules used by index add, single remove, and bulk remove.
- Updated `MyceliumKV._delete_keys()` to collect the present indices as a set,
  use `remove_many()` when the batch is at least 1/32 of the store
  (`_PAYLOAD_INDEX_BULK_DELETE_DIVISOR`; otherwise keep per-key removal),
  compact all record lists in one pass over kept indices, and rebuild
  `_key_to_id` once. Revision, ordered-key cache, dirty state, WAL frames, and
  insertion order are unchanged.
- Added `experiments/bulk_delete_bench.py` and
  `labs/data/bulk_delete_t252.json`; updated `docs/CONDITIONAL_WRITES.md`.
- Added tests for bulk index removal parity against a rebuilt index and for
  bulk `delete_many`/`delete_where` index consistency, including reopen.

## Measurements

Host: shared 2-core container with 3.8 GB RAM. Corpus: 50,000 Gaussian x 16D
vectors, flat index, loaded payload index with fields `g`, `n`, `label`, and
`name`, auto-flush/fsync/log disabled to isolate in-memory deletion and index
maintenance. Three alternating baseline/candidate runs, 5 trials per case per
run (minimum reported). Baseline is `33066b9` extracted with `git archive
33066b9 mycelium` into `/tmp/perf_t252_base`; candidate is this branch.

| Case | Deleted | Baseline | Candidate | Change |
| --- | ---: | ---: | ---: | ---: |
| `delete_many`, every 2nd key (scattered half) | 25,000 | 688.26-791.42 ms | 165.88-182.87 ms | 3.8-4.8x faster |
| `delete_many`, every 10th key (10%) | 5,000 | 218.05-253.68 ms | 75.16-81.00 ms | 2.7-3.4x faster |
| `delete_where`, `{"g": 1}` | 5,000 | 221.12-254.83 ms | 83.49-96.21 ms | 2.3-3.1x faster |
| `delete_where`, `{"n": {"$gte": 40000}}` (contiguous tail) | 10,000 | 167.50-190.12 ms | 101.63-127.38 ms | 1.3-1.9x faster |

Every baseline and candidate run matched on deleted count, remaining count,
payload-index key count, remaining-key SHA-256 digest, a positive all-rows
`count({"n": {"$gte": 0}})` equal to the remaining count, and the fixed
`search(vectors[0], k=5, where={"n": {"$gte": 0}})` result digest. The
contiguous tail case improved least because removing entries near the end of
the ordered lists was already cheap for per-key `pop()`.

A cleanup rerun with the strengthened verification checks recorded baseline ->
candidate: half-scattered 879.17 -> 200.60 ms, 10% scattered 251.17 -> 91.97 ms,
`delete_where({"g": 1})` 262.64 -> 93.43 ms, and range tail 227.02 -> 116.59 ms.
The receipt is from that cleanup rerun; all remaining-key and search digests
matched between baseline and candidate.

## Reproduce

```bash
mkdir -p /tmp/perf_t252_base
git archive 33066b9 mycelium | tar -x -C /tmp/perf_t252_base
PYTHONPATH=/tmp/perf_t252_base python3 experiments/bulk_delete_bench.py
PYTHONPATH=. python3 experiments/bulk_delete_bench.py \
  > labs/data/bulk_delete_t252.json
```

## Limits

- The benchmark disables WAL, fsync, and auto-flush, so it measures in-memory
  deletion and payload-index updates only. WAL serialization and snapshot flush
  costs are unchanged and shared by both variants.
- `delete_many` still writes all removed keys in one WAL frame; very large key
  lists remain linear in serialized frame size.
- Batches below 1/32 of the store still use per-key `PayloadIndex.remove()`, so
  small deletes keep their existing cost profile.
- Node CLI delete paths are unchanged.

## Verification

- `tests/test_payload_index.py` adds `test_payload_index_remove_many_matches_rebuild`
  and `test_bulk_delete_keeps_loaded_payload_index_consistent`.
- `tests/test_filtered_search_prefilter.py` now also covers an unplannable
  `$or` scan fallback.
- Focused Python tests: 45 passed across filtered search, payload index,
  count/delete-where, conditional writes, and update-where.
- Full-suite results are recorded in the PR body and `labs/TASKS.md` handoff.
