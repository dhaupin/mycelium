# T459-PERF-3A8K7: exact payload-index candidates for transaction scans

Task: `T459-PERF-3A8K7`. Branch: `hypha/t459-tx-scan` in worktree `w-t459`,
base `6f2b742f`. Date: 2026-12-28.

## What changed

`Transaction._scan` always built `records = {key: (vector, payload) ...}` from
`_records_refs()` for every base row, then sorted every key, before applying
`where`, cursors, or `limit`. Filtered transaction scans therefore paid for a
full copy of the base keys, payloads, and vectors even when only a few rows
matched.

`Transaction._scan` now tries `_fast_scan_page` first:

- A filtered scan asks the already-loaded exact payload index through
  `_indexed_candidate_indices(store, where)`, which excludes staged overlay
  keys. A missing index, a non-exact filter, an unavailable exact store, or a
  raising candidate API returns `None` and keeps the existing full exact scan
  unchanged; scans never build an index themselves.
- An unfiltered scan uses the store's live ordered keys excluding staged keys.
  Staged puts (including replacements and new keys) are merged by key; staged
  deletes and moved-out replacements stay absent.
- Keys are filtered by prefix/start/end/after/before, sorted in the requested
  direction, cut to `limit`, and only the page rows are read for payloads. Base
  vectors are fetched and copied only for page rows when `include_vectors=True`.
- Public `scan` keeps cloned page payloads and copied vectors; internal
  `_scan_ref_page` keeps stored/staged payload references and copied vectors,
  matching the previous ownership contract. `next_after`/`has_more` and cursor
  semantics are unchanged.

Files changed: `mycelium/transactions.py`,
`tests/test_transaction_scan_t459.py`,
`experiments/transaction_scan_speed.py`.

## Paired measurements

Receipt: `labs/data/transaction_scan_t459_3a8k7.json`. Five alternating worker
rounds per mode (baseline `base-t459` at `6f2b742f`, candidate `w-t459`); each
worker reports the median of three in-worker trials on a deterministic
50,000-row corpus with a loaded payload index and a transaction overlay (staged
replacement put, staged delete, staged new put). All baseline and candidate
result digests matched for every case (`digest_match: true`).

### Direct transaction `_scan_ref_page` (50k rows, ms)

| case | baseline median (range) | candidate median (range) | median ratio | ranges |
| --- | ---: | ---: | ---: | --- |
| filtered range, limit 5 | 196.967 (157.121-249.547) | 9.042 (8.112-10.261) | **21.78x** | non-overlap |
| filtered range, limit 100, vectors | 179.023 (155.618-190.226) | 9.818 (8.193-13.244) | **18.23x** | non-overlap |
| filtered equality, limit 10 | 176.035 (167.291-185.130) | 0.745 (0.730-0.787) | **236.16x** | non-overlap |
| filtered `n < 500`, limit 1000 | 170.305 (159.823-183.337) | 13.230 (10.705-15.792) | **12.87x** | non-overlap |
| unfiltered page, limit 5 | 146.365 (123.153-161.999) | 4.421 (4.176-6.526) | **33.11x** | non-overlap |

### SQL filtered SELECT inside `BEGIN` (50k rows, ms)

The embedded SQL table has a payload index on `n`; one row is updated, one
deleted, and one inserted inside the transaction before the queries.

| case | baseline median (range) | candidate median (range) | median ratio | ranges |
| --- | ---: | ---: | ---: | --- |
| `WHERE tenant = 't7' LIMIT 100` | 211.314 (179.528-246.349) | 1.724 (1.523-5.356) | **122.57x** | non-overlap |
| `WHERE n >= 500 AND n < 900 LIMIT 100` | 232.445 (183.232-240.285) | 15.255 (11.909-30.836) | **15.24x** | non-overlap |
| `WHERE n < 500` (returns 25k rows) | 347.116 (316.277-585.288) | 164.358 (150.815-359.112) | not claimed | **overlap = noise** |

Noise notes: every direct row and the equality/range SQL rows have
non-overlapping ranges across five paired rounds. The wide `n < 500` SQL row
returns 25,000 projected rows and its ranges overlap because one candidate
round hit 359.112 ms while baseline ranged 316.277-585.288 ms; no speedup ratio
is claimed for that row.

## Tests

`tests/test_transaction_scan_t459.py` covers exact candidate scans without
`_records_refs` fallback, staged replacements moving in/out, staged deletes and
new keys, prefix/start/end/after/before/reverse/limit/vector pages, page walking
in both directions, owned payload isolation and reference identity, missing
raising and unloaded index fallbacks, non-exact filter fallback, deferred
tombstones, and argument validation. Focused suite:

```bash
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q \
  tests/test_transaction_scan_t459.py tests/test_transaction_search_fast.py \
  tests/test_transactions.py tests/test_scan.py tests/test_sql_completion.py \
  tests/test_transaction_owned_batch.py tests/test_transaction_staged_puts_t452.py \
  tests/test_sql_range_pushdown.py tests/test_sql_read_refs.py \
  tests/test_sql_like_prefix.py tests/test_sql_filter_scan_refs.py
# 114 passed
```

`py_compile` and `git diff --check` passed. Smoke checks matched the forced
fallback on compact and `e8ivf` stores with vectors.

## Integrated follow-up (T458 + T460)

With T458 passing exact SQL UPDATE/DELETE filters into transaction scans and
T460 compiling the payload predicates, the merged paired receipt
(`labs/data/sql_engine_integrated_t458_t460.json`) adds transaction equality
update 150.354 -> 0.175 ms (860.6x), equality delete 166.834 -> 0.0741 ms
(2251x), equality select 77.218 -> 0.235 ms (328.7x), and range select 80.105
-> 1.309 ms (61.2x), all non-overlapping; range update 1.46x non-overlap and
range delete medians 187.253 -> 159.943 ms with overlapping ranges (no claim).
See `T458_T460_ENGINE_INTEGRATED_PERF.md`.

## Limits

- The filtered shortcut requires an already-loaded exact payload index; an
  unloaded/unsupported index keeps the old exact full-row fallback.
- Unfiltered scans sorted the candidate key list on each call when an
  overlay or cursor was present; T461-PERF-4CAAA removes that full-key sort
  for small pages (this T459 receipt predates T461).
- SQL UPDATE/DELETE inside transactions only benefit once the executor passes
  an exact filter into `Transaction._scan_ref_page` (separate T458 task); this
  task's SQL measurements are filtered SELECTs.
- Shared-host noise remains; the `n < 500` SQL row overlaps and carries no
  speedup claim.
