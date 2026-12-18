# T253-PERF - Exact payload candidates skip redundant predicate checks

## Problem

After T250 prefiltered filtered search before ranking, Python still ran the full
compiled predicate over every payload-index candidate. For a simple equality or
range filter, that candidate set is already the exact matching set.

Profiling 50,000 x 64D records with `where={"n": {"$gte": 0}}` showed
`_matching_keys()` taking 197 ms of a 227 ms cProfile search: 130 ms in
predicate checks and 34 ms in `payload_for_key()` lookups, while the exact
vector ranking took 27 ms. The filtered search took about 80-100 ms versus
about 1-2 ms unfiltered. Even `where={"g": 1}` with 5,000 candidates spent most
of its time checking the same 5,000 payloads again.

## Change

- Added `exact_candidate_keys()` in `mycelium/payload_index.py`. It returns the
  exact matching key set for index plans where the index semantics equal the
  predicate semantics: scalar literals, `$eq`, `$ne`, `$in`, `$nin`, `$exists`,
  and ordered `$gt`/`$gte`/`$lt`/`$lte` on numbers or strings, including exact
  `$and`/`$or` trees. Non-scalar operands, object equality, empty `$and`, and
  mixed conservative branches return `None`.
- Added `MyceliumKV.exact_payload_candidates()` and updated
  `MyceliumDB._matching_keys()` and `count()` to use exact matches directly.
  Conservative plans still apply the full predicate to their candidate set.
- Added parity tests for exact plans, fallback cases, and additional filtered
  search operators. No snapshot, WAL, or payload-index binary format changes.

## Measurements

Host: shared 2-core container with 3.8 GB RAM. Corpus: 50,000 Gaussian x 64D
vectors, flat index, payload fields `g` (0-9) and `n` (0-49,999), payload index
built in memory, 16 queries, k=10, 5 trials per variant (minimum reported).
Baseline is `bc1e0b1` extracted with `git archive bc1e0b1 mycelium` into
`/tmp/perf_t253_base`; candidate is this branch. Three alternating
baseline/candidate runs; the shared host is noisy, so ranges are shown.

| Filter | Single `search` baseline | Single candidate | Batch `search_batch` baseline | Batch candidate | Batch change |
| --- | ---: | ---: | ---: | ---: | ---: |
| equality `{"g": 1}` (5,000 matches) | 7.65-12.95 ms | 4.99-6.76 ms | 12.89-14.79 ms | 8.00-8.44 ms | 1.6-1.8x faster |
| range `{"n": {"$gte": 0}}` (50,000 matches) | 88.11-116.33 ms | 36.19-43.82 ms | 114.85-117.82 ms | 37.75-58.83 ms | 2.0-3.0x faster |
| `$or` pair (10,000 matches) | 26.04-35.44 ms | 9.06-10.34 ms | 22.91-33.07 ms | 10.17-12.29 ms | 2.2-2.7x faster |

Every baseline and candidate run returned the same `single_digest` and
`batch_digest` for all cases, with 16 rows and 10 hits per query. The receipt is
`labs/data/filtered_search_t253.json`.

## Reproduce

```bash
mkdir -p /tmp/perf_t253_base
git archive bc1e0b1 mycelium | tar -x -C /tmp/perf_t253_base
PYTHONPATH=/tmp/perf_t253_base python3 experiments/filtered_search_bench.py
PYTHONPATH=. python3 experiments/filtered_search_bench.py \
  > labs/data/filtered_search_t253.json
```

## Limits

- The shortcut applies to the Python `MyceliumDB` path; Node behavior is
  unchanged.
- Non-scalar equality and conservative plans still check the predicate on each
  candidate payload.
- The range-all case still materializes and scans the 50,000-row subset matrix;
  its remaining cost is the subset ranking copy, not predicate evaluation.
- No cursor or index state changes; exactness follows the same JSON scalar
  rules as the predicate compiler.

## Verification

- `tests/test_payload_index.py` checks exact candidate parity with `matches()`
  and fallback to `None` for conservative plans.
- `tests/test_filtered_search_prefilter.py` adds `$in`, `$nin`, multi-operator,
  `$exists`, and `$or` cases against brute force.
- Focused Python tests: 61 passed across payload index, filtered search,
  filters, count/delete-where, update-where, search budget, and get-many.
