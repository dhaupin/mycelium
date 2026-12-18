# T250-PERF - Filtered search prefilter before ranking

## Problem

`MyceliumDB.search(where=...)` and `MyceliumDB.search_batch(where=...)` used
the payload-index candidate set to narrow records, but then ranked every
candidate with `k=len(candidate_keys)` and applied the predicate after ranking.
For example, `where={"g": 1}` on 50,000 records gave 5,000 candidates; each
query forced a full candidate rerank and sort even though only 10 matching
records were returned. Filtered batch search repeated that full candidate
rerank for every query and took about 154-207 ms for 16 queries.

The same candidate-then-filter shape is required for correctness when a plan
is conservative, so the expensive part is applying the predicate to candidate
keys before ranking, not ranking non-matching records.

## Change

- Added `MyceliumDB._matching_keys(where, predicate)`: it uses
  `store.payload_candidates(where)` when the payload index has a plan and
  checks each candidate's payload with the compiled predicate; for an
  unplannable filter it scans `iter_payloads()` and keeps matching keys.
- `MyceliumDB.search()` now ranks only matching keys with the requested `k`
  instead of ranking all candidates and filtering afterwards.
- `MyceliumDB.search_batch()` now passes only matching keys to
  `store.nearest_batch_keys(queries, k, matching_keys)`, so each query ranks
  matching keys with the requested `k` and reuses the batched exact subset
  scan. Both paths return the ranked matches directly.
- `delete_where()` and `update_where()` reuse `_matching_keys()` for the same
  candidate filtering without changing their behavior.
- Added `experiments/filtered_search_bench.py` to measure filtered single and
  batch search on a fixed 50,000 x 64D corpus with equality, range, and `$or`
  filters. The receipt is `labs/data/filtered_search_t250.json`.
- Updated `docs/FILTERS.md` to describe prefiltering the conservative candidate
  set before ranking.

The compiled predicate filters candidate keys before ranking; for an
unplannable filter, the payload scan keeps matching keys before ranking. Ties
keep the same subset order, and benchmark result digests match the baseline for
every case.

## Measurements

Host: shared 2-core container with 3.8 GB RAM. Corpus: 50,000 Gaussian x 64D
vectors, flat index, payload fields `g` (0-9) and `n` (0-49,999), payload index
built in memory, 16 queries, k=10, 5 trials per variant (minimum reported).
Baseline is `e75c48e` extracted with `git archive e75c48e mycelium` into
`/tmp/perf_t250_base`; candidate is this branch. Alternating baseline/candidate
runs; the shared host is noisy, so ranges are shown.

| Filter | Single `search` baseline | Single candidate | Batch `search_batch` baseline | Batch candidate | Batch change |
| --- | ---: | ---: | ---: | ---: | ---: |
| equality `{"g": 1}` (5,000 matches) | 20.06-21.93 ms | 10.57-15.96 ms | 154.05-207.02 ms | 13.01-17.38 ms | 8.9-15.9x faster |
| range `{"n": {"$gte": 0}}` (50,000 matches) | 162.92-189.79 ms | 102.62-146.38 ms | 1966.49-2204.28 ms | 103.86-159.21 ms | 12.4-21.2x faster |
| `$or` pair (10,000 matches) | 28.11-32.10 ms | 23.66-36.12 ms | 387.95-398.01 ms | 27.28-35.76 ms | 10.8-14.6x faster |

Single-query filtered search improved about 1.3-2.1x for equality and 1.1-1.8x
for the range; the `$or` single-query result was within shared-host noise.
Batch filtered search improved 9-21x in every measured case. Every case
returned the same result digest as the baseline (`single_digest` and
`batch_digest` match across baseline and candidate runs), with 16 rows and 10
hits per query.

## Reproduce

```bash
mkdir -p /tmp/perf_t250_base
git archive e75c48e mycelium | tar -x -C /tmp/perf_t250_base
PYTHONPATH=/tmp/perf_t250_base python3 experiments/filtered_search_bench.py
PYTHONPATH=. python3 experiments/filtered_search_bench.py \
  > labs/data/filtered_search_t250.json
```

## Limits

- Prefiltering still visits every candidate key and compiles the predicate
  against each candidate payload before ranking; it removes vector-ranking work,
  not payload filtering work.
- The Node filtered search path is unchanged.
- For an unplannable filter, all payloads are scanned, as before; only matching
  records are ranked.
- Filtered Python search ranks matching keys with exact vectors even when the
  configured index is approximate; the approximate index still answers
  unfiltered search. The `source="codes"` path still filters after ranking
  decoded codes.

## Verification

- `tests/test_filtered_search_prefilter.py` checks single and batch filtered
  search against brute-force expectations for equality, range, `$or`, `$and`,
  `$ne`, and an unplannable `$or` scan fallback, including empty matches and
  payload predicate checks.
- Existing `tests/test_filters.py`, `tests/test_payload_index.py`,
  `tests/test_count_delete_where.py`, `tests/test_update_where.py`,
  `tests/test_search_budget.py`, and `tests/test_get_many.py` pass (52 focused
  tests).
- Full-suite results are recorded in the PR body and `labs/TASKS.md` handoff.
