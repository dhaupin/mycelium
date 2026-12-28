# T461-PERF-4CAAA: small-limit transaction scan pages without full key sorts

Task: `T461-PERF-4CAAA`. Worktree: `w-t461-tx`, branch
`hypha/t461-tx-scan-limit`, base `31bf79d2`. Date: 2026-12-28.

## What changed

`Transaction._fast_scan_page` used to build the full live key list, filter it
for bounds, sort every kept key, and then take the first `limit` keys. Small
pages therefore paid for a full live-key copy and sort, even when the cached
store order already knew the answer.

The fast path now:

- uses the store's cached ascending `ordered_keys()` list directly for an
  unfiltered scan with no staged operations and takes the bounded page slice
  directly through `_key_range` (including reverse order);
- merges only the bounded base slice with sorted staged puts when a staged
  overlay exists, skipping staged deletes/replacements, and stops after
  `limit + 1` keys so `has_more` and `next_after` stay exact;
- builds the exact candidate key list once for a filtered scan without sorting
  row ids first, applies bounds only when present, and uses
  `heapq.nsmallest`/`heapq.nlargest(limit + 1, keys)` when the page is much
  smaller than the candidate set. Otherwise it keeps the C list sort of the
  candidate keys;
- keeps the exact full-row fallback when the store has no exact arrays or the
  loaded payload index cannot answer the filter exactly.

Prefix, `start`/`end`, `after`/`before`, reverse, staged replacement/delete/new
keys, public owned payload copies, internal reference payloads, vector copies,
empty pages, and `next_after`/`has_more` semantics are unchanged.

Files changed: `mycelium/transactions.py`,
`tests/test_transaction_scan_limit_t461.py`,
`experiments/transaction_scan_limit_speed.py`.

## Paired measurements

Receipt: `labs/data/transaction_scan_limit_t461_4caaa.json`.

The driver alternates baseline (`base-t461`, detached at `31bf79d2`) and
candidate worker processes over nine rounds on a deterministic 50,000-row
store with a loaded payload index and a staged replacement/delete/new-key
overlay. Each worker warms each shape, then times five executions with
`time.process_time()` (CPU time, so host scheduling does not inflate one
side); all result digests match across both trees (`digest_match: true`).
Values are medians of the nine per-worker medians in milliseconds; ranges span
the nine rounds.

| shape | baseline median (range) ms | candidate median (range) ms | speedup | ranges |
| --- | ---: | ---: | ---: | --- |
| unfiltered page, limit 5 | 7.1837 (5.7809-12.0566) | 0.0132 (0.0127-0.0264) | **544.22x** | non-overlap |
| unfiltered page, limit 10, reverse, vectors | 8.2974 (7.0923-14.0290) | 0.0280 (0.0267-0.0378) | **296.34x** | non-overlap |
| filtered range, limit 5 | 5.2181 (2.4112-10.5882) | 2.3928 (1.4083-6.6005) | 2.18x | **overlap = not claimed** |
| filtered range, limit 100, reverse | 5.1278 (2.7594-10.5205) | 2.8978 (1.8098-10.1125) | 1.77x | **overlap = not claimed** |
| filtered range, limit 1000 | 5.5732 (3.9009-14.1577) | 4.7973 (3.3764-8.8804) | 1.16x | **overlap = not claimed** |
| filtered equality, limit 10 | 1.6817 (0.8703-4.1373) | 0.7245 (0.4947-3.3587) | 2.32x | **overlap = not claimed** |

The two unfiltered page shapes separate cleanly and are the supported wins.
The filtered shapes have positive medians because the candidate path removes
the full row-id sort and uses bounded selection, but their ranges overlap on
the shared host; their ratios are **not** claimed as speedups. The filtered
path still pays for exact payload-index candidate extraction, so the clean
claim is limited to the cached-order unfiltered page path.

## Tests

New `tests/test_transaction_scan_limit_t461.py` checks:

- forward and reverse pages across limits 1, 2, 3, 7, and 100 with
  prefix/start/end/after/before combinations, exact range, `$in`, equality,
  empty results, staged replacements, staged deletes, and new staged keys
  against the forced full-row fallback;
- a guarded ordered-key list that fails if an unfiltered page iterates or
  sorts every key;
- bounded-selection call evidence for large filtered candidate sets in both
  directions;
- owned public payload isolation against internal references and staged
  payload/vector identity.

Focused run:

```bash
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q \
  tests/test_transaction_scan_limit_t461.py \
  tests/test_transaction_scan_t459.py \
  tests/test_transaction_search_fast.py tests/test_transactions.py \
  tests/test_scan.py tests/test_transaction_owned_batch.py \
  tests/test_transaction_staged_puts_t452.py \
  tests/test_sql_engine_integrated_t458_t460.py tests/test_sql_read_refs.py
# 66 passed
```

`python3 -m py_compile` on the changed Python files and `git diff --check`
passed.

## Limits

- Filtered exact scans still build the candidate key list and ask the payload
  index for exact candidates; only the key ordering step is bounded.
- Bounded heap selection is used only when `(limit + 1) * 32 < len(keys)`;
  smaller candidate sets keep the C list sort after removing the row-id sort.
- Unfiltered overlay merges walk staged keys in memory (the staged mapping is
  already in memory) and stop after the requested page; very large staged
  mappings still sort their staged keys, but base keys are never copied or
  sorted.
