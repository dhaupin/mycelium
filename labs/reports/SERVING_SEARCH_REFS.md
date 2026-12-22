# Read-only serving search without boundary payload copies

Date: 2026-12-22
Base: `staging` `c5560be`

## Change

HTTP search and the Vant sidecar are read-only serving doors. They serialize
search results directly to JSON, but they called public search methods that
clone every returned payload. The sidecar filtered search also called
`payload_for_key()` for every candidate key while evaluating the predicate.

- `mycelium/store/kv.py`: `nearest_batch()` and `nearest_batch_keys()` now
  delegate to shared owned/reference implementations. New internal
  `_nearest_batch_refs()` and `_nearest_batch_keys_refs()` return stored
  payload references. The keyed variant accepts `unique_keys=True` when the
  caller already has a unique candidate iterable, which avoids a second Python
  set. Public `nearest_batch()` and `nearest_batch_keys()` still clone payloads
  and still de-duplicate their input keys.
- `mycelium/db.py`: public `search_batch()` delegates to `_search_batch(...,
  owned=True)`. New `_search_batch_refs()` returns payload references while
  keeping candidate filtering, source selection, tie order, and output shape.
  `_matching_keys()` returns the exact payload-index set directly instead of
  copying it to a list first; search and delete callers already consume it
  without depending on list order. Filtered batch search tells the store its
  matching keys are unique, so it sorts row ids without rebuilding a set.
- `mycelium_ext/connectors/http_api_server.py`: unscoped `/search` uses
  `_search_with_budget_refs()`, unscoped `/search-batch` uses
  `_search_batch_refs()`, scoped search uses `_scan_ref_page()` and
  `_nearest_refs()`, and scoped batch uses `_nearest_batch_keys_refs()`. Scoped
  search records no longer request vectors they do not use. HTTP records and
  count also use the internal scan page, so they avoid payload clones before
  JSON formatting. Public `MyceliumDB` methods remain the fallback for wrappers
  without internal helpers.
- `integrations/vant/srv/mycelium-sidecar/backends.py`: `search()` uses
  `_nearest_refs()`, `search_batch()` uses `_nearest_batch_refs()` or
  `_nearest_batch_keys_refs()`, and `_filtered_search_keys()` evaluates its
  predicate against `_payload_ref()` instead of cloning every candidate with
  `payload_for_key()`. `_format_results()` already builds new JSON result
  objects, so it never exposes the stored payload.
- Public `search()`, `search_with_budget()`, `search_batch()`, `nearest()`,
  `nearest_batch()`, and `nearest_batch_keys()` still return owned payload
  copies. No format, filter, distance, or result format changed.

`tests/test_serving_search_refs.py` adds five focused tests:

- public and internal batch results match for unfiltered, equality-filtered,
  and cross-field `$or` queries, while public copies stay independent and
  internal payloads are stored references;
- public and internal keyed batch results match, including duplicate input
  keys and missing keys;
- HTTP search and batch work when public database search methods raise, and
  return the same result JSON as the public path;
- scoped HTTP search and batch work when public scan and search methods raise;
- Vant sidecar filtered and unfiltered search and batch work when public store
  search methods and `payload_for_key()` raise.

`tests/test_http_api.py` now instruments `_search_with_budget_refs()` for its
concurrency tests because that is the HTTP search hook.

## Results

Host: shared CPU container. Corpus: deterministic Gaussian `float32` vectors,
50,000 x 64D, flat index, 16 queries, `k=10`, data seed `20261222`, native
extension unavailable (`MYCELIUM_NATIVE=auto`, fallback path in both trees).
Sidecar corpus: 20,000 x 64D with the same queries. Three alternating
baseline/candidate subprocess pairs were run; each process warmed once and
timed three rounds per case. The table reports the median across those three
runs, in milliseconds. Baseline is `c5560be`; every output digest matched
between baseline and candidate in every run.

### Public batch vs internal refs, 50,000 rows

| Case | Public clone (ms) | Internal refs (ms) | Speedup |
| --- | ---: | ---: | ---: |
| equality 1% | 1.7716 | 1.3178 | 1.34x |
| `$or` pair 2% | 2.3738 | 1.8102 | 1.31x |
| unfiltered | 7.8404 | 7.5217 | 1.04x |

The public clone path is unchanged for callers. The internal reference path
removes the per-hit payload clone and the duplicate set work for unique
matching keys. The unfiltered case has the same ranking work as the public
path; its small difference is host noise.

### Serving doors, baseline vs candidate

| Door and case | Baseline (ms) | Candidate (ms) | Speedup | Digest match |
| --- | ---: | ---: | ---: | --- |
| HTTP `/search`, equality 1% | 1.2640 | 1.1704 | 1.08x | yes |
| HTTP `/search-batch`, equality 1% | 3.4723 | 3.3206 | 1.05x | yes |
| HTTP `/search-batch`, `$or` pair 2% | 4.0562 | 3.7652 | 1.08x | yes |
| sidecar search, equality 1% | 1.7101 | 1.2789 | 1.34x | yes |
| sidecar batch, equality 1% | 3.0704 | 2.3434 | 1.31x | yes |
| sidecar search, wide `$ne` filter | 37.0819 | 12.9922 | 2.85x | yes |
| sidecar batch, wide `$ne` filter | 41.1705 | 17.4023 | 2.37x | yes |
| sidecar search, unfiltered | 0.9170 | 0.9366 | 0.98x | yes |
| sidecar batch, unfiltered | 5.4657 | 5.3672 | 1.02x | yes |

The wide filter is the clearest sidecar win: baseline `_filtered_search_keys()`
cloned all 20,000 candidate payloads to evaluate the predicate, while the
candidate reads stored references. Public `search_batch()` was 1.7444 ms
baseline and 1.7716 ms candidate for equality (0.98x, noise) and 2.3029 ms
baseline and 2.3738 ms candidate for `$or` (0.97x, noise), with the same digest
as baseline. Public `search_with_budget()` was 0.6245 ms baseline and 0.5892 ms
candidate; candidate internal was 0.5957 ms. These changes do not claim a
public batch win; the measured serving win comes from the reference doors.

Reproduce with the harness in `/tmp/w5_bench.py` (not committed): extract
`mycelium`, `mycelium_ext`, and `integrations` from `c5560be`, then run with
`PYTHONPATH` pointing at that tree for baseline and at this worktree for the
candidate.

## Verification

- `tests/test_serving_search_refs.py`, `tests/test_filters.py`,
  `tests/test_http_api.py`, `tests/test_sql_search_refs.py`,
  `tests/test_filtered_search_prefilter.py`, `tests/test_search_budget.py`,
  `tests/test_0_4_core_safety.py`, `tests/test_high_recall_indexes.py`, and
  `tests/test_transactions.py`: 99 passed, 3 skipped.
- `python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py`:
  36 tests passed.
- `git diff --check` and `compileall` for the changed files passed.

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback because
  the native extension is unavailable in this worktree. The earlier 1M x 64D
  native receipt was not rerun; the tables measure the clone reduction on this
  host and must not be compared directly with those 1M numbers.
- HTTP timings include a persistent localhost connection and JSON encode/decode.
  Sidecar timings call the backend directly, without the HTTP socket.
- The payload index still builds a Python candidate set inside
  `payload_plan()` / `_matching_keys()` for exact filtered batches. Removing
  that set needs ordered row-id postings in the payload index or snapshot
  state, which is a larger core/index change. This change removes the extra
  list copy and the duplicate id set once matching keys are unique.
- Public `search_batch()` still clones payloads for its callers. Only the
  read-only serving doors and the new internal helpers return references.
- A wrapper database without `_search_with_budget_refs`, `_search_batch_refs`,
  `_scan_ref_page`, or the internal store methods keeps the public copy path.
