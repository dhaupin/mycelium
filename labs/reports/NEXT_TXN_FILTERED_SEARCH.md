# Filtered transaction exact search uses exact payload-index candidates

Date: 2026-12-22
Base: `hypha/next-wins` `8ef2fce`

## Change

Filtered transaction search used to evaluate the compiled predicate over every
base payload even when the store had a loaded payload index that could answer
the filter exactly. On 50,000 x 8D rows the previous report measured 14.42 ms
for unfiltered `search_with_budget(k=5000)` and 31.99 ms for
`search_with_budget(k=1000, where={'tenant': 't7'})`.

`mycelium/transactions.py` now tries an exact candidate shortcut:

- `_indexed_candidate_indices()` asks the base store for
  `exact_payload_candidates(where)` only when the payload index is already
  loaded and the filter is exact. It subtracts all staged overlay keys from
  that base set, so a replaced base key is never judged twice or by its old
  payload.
- Staged puts are then checked by the same compiled predicate in
  `_staged_candidates()` and added only when they match. Staged deletes and
  replacements that move out of the filter remain excluded.
- The resulting base row ids and staged matches go through the existing exact
  base-array ranking (`_top_indices` with `(distance, key)` order). Squared-L2
  `search()` and norm `search_with_budget()` keep their exact distances,
  candidate counts, explain fields, `fallback="transaction_scan"`, and public
  payload ownership.
- `_base_candidate_indices()` and `_fast_search_rows()` now take `where` so
  `_candidate_count()`, `search()`, and `search_with_budget()` share the same
  exact candidate set and count.

## Contract and safety guards

This intentionally changes the earlier contract that the payload index stays
out of transaction search. The index is only a candidate narrowing step; the
transaction still ranks exact vectors, and the base payload index is exact for
the accepted filters. The shortcut fails closed to the original full exact
payload scan when:

- the payload index is not loaded (transaction search does not build one);
- the store has no `exact_payload_candidates` method;
- `exact_payload_candidates()` returns `None` for a conservative,
  non-exact, or unsupported filter;
- the method raises, or the payload index is uncertain in any way.

Staged puts/deletes/replacements are always applied around the base candidate
set. The shortcut does not use an approximate vector index; transaction search
stays exact on `e8ivf` and other approximate base stores.

## Measurements

`PYTHONPATH=. python3 experiments/transaction_filtered_speed.py --count 50000
--dim 8 --rounds 3 --trials 3 --out /tmp/txn_filtered.json` builds a
deterministic 50,000 x 8D flat corpus with a loaded payload index, stages one
put and one delete, and compares the indexed shortcut with the same tree forced
through the old full-scan path (`exact_payload_candidates` disabled). CPU time,
median of 3 trials per round, 3 alternating rounds; the indexed and forced
filtered cases return the same result digest (`4cc41ec9...`), and the indexed case reports
`explain.candidates == 2501` and `fallback == "transaction_scan"`.

| Case | Median CPU | Notes |
| --- | ---: | --- |
| filtered, forced full scan | 28.90 ms | same tree, index shortcut disabled |
| filtered, indexed shortcut | **4.19 ms** | **6.90x faster** than forced scan |
| unfiltered context (`k=5000`) | 24.35 ms | separate context case |

The shared host was slower than the earlier report's 14.42 ms unfiltered
number; the same-tree forced-scan comparison is the primary result. A first
run measured 32.85 -> 4.72 ms (6.96x), so host noise moves absolute times but
not the direction. Receipt: `labs/data/transaction_filtered_speed.json`.

## Verification

- `tests/test_transaction_search_fast.py` adds tests for exact equality,
  range, `$in`, `$or`, `$exists`, and compound filters; staged puts, deletes,
  and replacements moving into/out of the filter; candidate counts; `k` above
  the match count; ties; empty and staged-only matches; public ownership;
  forced-scan parity; non-exact filter fallback; unloaded index fallback;
  missing and raising index API fallback; and exact filtered search on an
  approximate base index.
- Focused plus transaction/search/SQL suite:
  **1694 passed, 6 skipped, 1 warning** (the existing
  `FitSaturationWarning`).
- `python3 -m compileall -q mycelium/transactions.py
  experiments/transaction_filtered_speed.py tests/test_transaction_search_fast.py`
  and `git diff --check`: passed.

## Limits

- The shortcut needs a loaded exact payload index. Without one, a filtered
  transaction search keeps the old full exact scan and its cost.
- Conservative or unsupported filters still scan all base payloads; only exact
  candidate filters get the shortcut.
- The benchmark uses one shared sandbox host and a synthetic 50k x 8D corpus.
  It measures exact vector ranking plus staged overlay handling, not SQL
  parsing or transaction commit.
- Public `search()` and `search_with_budget()` still copy payloads; the
  internal `_search_refs()` path returns stored/staged references as before.
