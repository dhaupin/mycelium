# T460-PERF-0PBFP: fast compiled payload-filter specialization

Task: `T460-PERF-0PBFP`. Worktree: `w-t460`, branch `hypha/t460-filter-compile`,
base `6f2b742f` (`staging`). Date: 2026-12-28.

## What changed

`mycelium/filters.py` compiled each field operator into a nested closure. For
example, `{"n": {"$gte": 500, "$lt": 900}}` called two operator closures plus
two typed-comparison closures for every row, and every field in a multi-field
filter repeated the payload mapping check.

The compiler now builds specialized per-field matchers:

- Scalar equality, `$eq`, `$ne`, `$in`, `$nin`, `$exists`, and single/multiple
  range operators (`$gt`, `$gte`, `$lt`, `$lte`) avoid the nested closure chain.
- Multi-operator numeric or string ranges are folded into one type check and
  one ordered comparison chain; membership lists keep precomputed typed sets.
- Flat multi-field predicates check `type(payload) is dict` once and loop the
  field matchers in key order; non-dict mappings and non-mapping payloads keep
  the original missing-field and `$exists` behavior.
- `$and`/`$or` remain nested compiled checks, preserving short-circuit order.

Exact semantics are unchanged for missing `_MISSING`, bool vs int, int/float
equality, NaN, string subclasses, nested lists/dicts, custom mappings/non-JSON
values that implement equality, `$exists: false` on non-mapping payloads,
empty filters/combinators, and compile-time `ValueError` messages and order.
The original `_compile_operator` / `_compile_operators` / `_json_equal` helpers
remain in the module as the reference/fallback path.

Files changed: `mycelium/filters.py`,
`tests/test_filters_fast_t460.py`, `experiments/filter_compile_speed.py`.

## Paired measurements

Receipt: `labs/data/filter_compile_t460_0pbfp.json`.
The driver alternates baseline (`/workspace/chats/082a3af6c60337dfb75df414/base-t460`,
detached at `6f2b742f`) and candidate worker processes over six rounds. Worker
outputs include counts/query digests; all runs matched (`counts_digest`
`8ad3fa9284ebe980`, `query_digest` `96dfc959d2333c85`).

### Direct predicate throughput

20,000 deterministic payloads, 5 timed scans per shape; milliseconds per scan,
medians and full sample ranges over six rounds.

| shape | baseline median (range) | candidate median (range) | median speedup |
| --- | ---: | ---: | ---: |
| `range_n` (`$gte` + `$lt`) | 13.455 (10.578-29.991) | 4.940 (4.628-12.166) | **2.72x** |
| `range_tenant_n` (two fields) | 13.399 (12.922-18.270) | 4.278 (4.113-6.215) | **3.13x** |
| `eq_n` (scalar equality) | 12.565 (10.927-16.544) | 2.768 (2.584-5.151) | **4.54x** |
| `in_n` (`$in`) | 7.888 (7.394-10.202) | 4.324 (4.259-4.553) | **1.82x** |
| `range_ne` (`$gte` + `$lt` + `$ne`) | 16.705 (15.208-21.262) | 7.615 (7.413-11.178) | **2.19x** |
| `or_range` (`$or`) | 24.005 (23.064-34.728) | 10.562 (10.298-15.525) | **2.27x** |

Noise note: five of six direct shapes have non-overlapping ranges and clear
wins. `range_n` ranges overlap only at the edge (one candidate sample 12.166
ms above the baseline minimum 10.578 ms) while the medians separate 2.72x; treat
the range_n ratio as a noisy positive signal. All other direct ranges separate
cleanly.

### SQL pushed-filter scan and count shapes

40,000-row embedded SQL table, 4 timed executions per query; milliseconds per
query, medians and full sample ranges over six rounds. All result digests
matched.

| query | baseline median (range) | candidate median (range) | median ratio |
| --- | ---: | ---: | ---: |
| `scan_range` (`n >= 500 AND n < 900`) | 197.547 (146.344-244.414) | 157.368 (142.582-186.046) | 1.255x |
| `scan_tenant_range` (`n < 500 AND tenant = 't7'`) | 19.754 (13.431-29.079) | 15.928 (12.520-26.216) | 1.240x |
| `scan_like_prefix` (`s LIKE 'name01%'`) | 144.537 (118.559-197.519) | 151.299 (119.445-198.051) | 0.955x |
| `count_range` | 0.134 (0.113-0.171) | 0.124 (0.112-0.219) | 1.079x |
| `count_tenant_range` | 6.397 (2.734-9.471) | 4.343 (2.245-7.861) | 1.473x |

Noise note: every SQL scan/count row has overlapping ranges and wide host
variance. `scan_range`, `scan_tenant_range`, and `count_tenant_range` lean
positive in the medians, while `scan_like_prefix` is 0.955x and
`count_range` is within noise; none is a clean SQL speedup. These end-to-end
queries are dominated by row projection, store reads, or payload-index counts,
not predicate evaluation. The SQL result is an integration/no-regression check
with matching digests, not the basis for the claim. The measured win is the
direct compiled-predicate throughput above.

## Tests

```bash
cd /workspace/chats/082a3af6c60337dfb75df414/w-t460
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q \
  tests/test_filters_fast_t460.py tests/test_filters.py \
  tests/test_filter_edges.py tests/test_filtered_search_prefilter.py \
  tests/test_filtered_batch_rowids.py tests/test_payload_index.py \
  tests/test_transaction_search_fast.py tests/test_sql_filter_scan_refs.py \
  tests/test_sql_range_pushdown.py tests/test_filter_index_receipt.py \
  tests/test_filter_receipt.py tests/test_count_delete_where.py \
  tests/test_sql_filtered_aggregates.py
```

Result: 125 passed, 1 skipped, with 2 subprocess receipt tests failing
only because system Python lacks `gistory_sync` in their subprocess env; run
with `.venv/bin/python` those two receipt test files pass (4 passed). The
same focused suite excluding the subprocess receipt files: 123 passed, 1
skipped; `py_compile` and `git diff --check` passed. New
`tests/test_filters_fast_t460.py` compares the optimized compiler against a
reference compiler built from the original operator helpers across a fixed
edge matrix (32 payloads crossing missing, bool/int/float/NaN, strings,
nested containers, custom mappings/non-JSON values, and 70+ filter shapes),
all invalid-filter error messages, and 250 randomized differential filters.

## Integration note

Merged with T458 and T459 on `rnd-151`; the direct predicate wins above remain
the clean signal. The integrated transaction/equality SQL receipt is in
`labs/reports/T458_T460_ENGINE_INTEGRATED_PERF.md`; SQL scan/count ranges
remain overlapping noise with matching digests.

## Limits

- This is a pure Python predicate evaluator win. It does not change the filter
  language, payload index candidate planning, SQL row projection, or formats.
- SQL scan/count ranges overlap under shared-host noise; do not quote the SQL
  medians as clean wins.
- `compile_where` still calls `_validate_field` once for operator objects; the
  fast path assumes that validation has run, and the reference/fallback
  helpers remain for non-covered operator shapes.
