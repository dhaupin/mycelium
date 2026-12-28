# T462-PERF-56D3A: compound exact payload counts without key sets

Task: `T462-PERF-56D3A`. Worktree: `w-t461-count`, branch
`hypha/t462-count-fast`, base `31bf79d2` (`staging`). Date: 2026-12-28.

## What changed

`MyceliumDB.count(where=...)` and SQL `COUNT(*)` previously treated compound
payload filters such as `{"tenant": "t7", "n": {"$gte": 500, "$lt": 900}}`
(or the equivalent `$and` form) as non-exact for `payload_exact_count`. They
fell back to `payload_plan`, which materializes an exact candidate key set before
counting it. `exact_candidate_count_in_range` also returned `None` for compound
filters.

- `mycelium/payload_index.py`: `_exact_compound_count` adds an index-native
  exact count path for compound equality-plus-one-range and multi-field
  equality filters (top-level dicts, mixed `$and` children, and nested `$and`).
  It uses the existing posting sets and one ordered slice, counts a narrow
  range by walking the slice, and counts a wide range on a fully ordered field
  by subtracting the smaller outside slices. It never creates a candidate key
  string set. Single-field `$and`, two range fields, `$or`, `$in`, `$ne`,
  `$exists`, mixed field overlap, unsupported operands, and bounded calls keep
  the historical fallback contract (bounded returns `None` from the index
  helper).
- `mycelium/store/kv.py`: `_compound_payload_count` adds the store-level exact
  count used by `payload_exact_count` and `payload_exact_count_in_range`.
  Equality fields use their existing posting sets; a small range slice walks
  keys, a wide fully ordered field subtracts the outside slices, small equality
  postings can test the stored range field directly for bounded counts, and
  all other shapes return `None` for the existing fallback. A one-entry count
  cache keyed by the canonical filter, store revision, and index identity lets
  the SQL planner and executor share one count without rebuilding keys; the
  cache is cleared on every revision bump and misses when a caller mutates the
  filter dict in place.
- No format, API, default path, or query result changed.

Files changed: `mycelium/payload_index.py`, `mycelium/store/kv.py`;
`tests/test_payload_index_count_t462.py`;
`experiments/payload_count_speed.py`;
`labs/data/payload_count_t462_56d3a.json`;
`labs/reports/T462_PERF_56D3A_COMPOUND_COUNT.md`;
`changelog.d/t462-compound-count.md`.

## Paired measurements

Receipt: `labs/data/payload_count_t462_56d3a.json`.

```bash
PYTHONPATH="$PWD:../.pydeps" python3 -m experiments.payload_count_speed \
  --baseline ../base-t461 --candidate . --rounds 7 --rows 50000 \
  --out labs/data/payload_count_t462_56d3a.json
```

Seven alternating baseline (`base-t461` at `31bf79d2`) and candidate worker
subprocesses on a deterministic 50,000-row table with a loaded payload index.
Workers use `time.process_time()`, warm each shape once, clear the repeated
filter count cache before every counted call, average short batches (5 direct
calls, 3 SQL queries), and report a worker median. Direct and SQL counts and
digests matched across every baseline and candidate worker
(`digests_match: true`). Tables show milliseconds with full min-max ranges over
the seven rounds.

### Claims supported by non-overlapping ranges

| shape | baseline median (range) | candidate median (range) | speedup |
| --- | ---: | ---: | ---: |
| direct multi-field equality (`tenant` + `n` equality) | 0.0583 (0.0571-0.0613) | 0.0252 (0.0248-0.0288) | **2.31x** |
| direct wide equality+range (`tenant` + `n >= 100 AND n < 1000`) | 11.0747 (5.1230-18.8775) | 0.2076 (0.2032-0.2897) | **53.35x** |
| SQL `COUNT(*)` multi-field equality | 0.1649 (0.1502-0.3813) | 0.0952 (0.0911-0.0999) | **1.73x** |

### Noise: ranges overlap, so no speedup is claimed

| shape | baseline median (range) | candidate median (range) | result |
| --- | ---: | ---: | --- |
| direct `tenant` equality + `n` range | 3.2960 (2.0401-5.4674) | 1.0287 (0.9453-3.4348) | ranges overlap = noise; no claim |
| direct `$and` equality + `n` range | 2.2829 (1.0279-3.3957) | 1.2947 (0.8988-3.3262) | ranges overlap = noise; no claim |
| direct key-bounded equality+range | 0.9307 (0.7905-2.0073) | 1.9443 (1.2369-6.3937) | ranges overlap; slower median; no win claimed |
| SQL equality+range | 5.1850 (1.3334-15.3046) | 8.4059 (1.3593-12.3184) | ranges overlap = noise; no claim |
| SQL `$and` equality+range | 8.6420 (2.7942-10.9018) | 6.2960 (1.1953-12.4576) | ranges overlap = noise; no claim |
| SQL wide equality+range | 3.2053 (1.5438-4.4302) | 0.7726 (0.5419-4.2822) | ranges overlap = noise; no claim |

The shared host produced overlapping ranges for the mid-selectivity range
queries even though the median moved, so only the three non-overlapping rows
above are claimed. The bounded row is not a win claim: `MyceliumDB.count` asks
for the unbounded exact count before applying its key range, so it pays the
compound exact count and then the bounded count; this is a follow-up outside
this task's allowed files (`db.py`).

## Tests

```bash
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q \
  tests/test_payload_index_count_t462.py \
  tests/test_payload_index.py tests/test_payload_index_batch.py \
  tests/test_payload_index_replace_t448.py tests/test_payload_index_ordered_t453.py \
  tests/test_payload_index_ordered_t455.py tests/test_count_delete_where.py \
  tests/test_sql_filtered_aggregates.py tests/test_filters.py \
  tests/test_sql_planner.py tests/test_sql_range_pushdown.py \
  tests/test_sql_order_limit.py tests/test_sql_order_page_plan.py \
  tests/test_sql_point_read.py
# 379 passed, 2 skipped
```

New `tests/test_payload_index_count_t462.py` (19 passed) covers compound index
counts against `exact_candidate_keys` and the real predicate across missing
fields, nulls, bool/int/float equality, mixed kinds, nested `$and`, conflicts,
unsupported fallbacks, key-range bounds, MyceliumDB count + cache invalidation,
SQL `COUNT(*)`, and mixed-payload store fast-path vs forced-fallback parity.
`py_compile` on the changed Python files and `git diff --check` passed.

## Limits

- Two range fields, `$or`, `$in`, `$ne`, `$exists`, and overlapping same-field
  equality/range shapes keep the existing fallback.
- Compound key-bounded counts pay one unbounded exact count first because
  `MyceliumDB.count` is outside this task's allowed files; do not claim a
  bounded-count speedup.
- The count cache is one entry per store and is dropped on every revision bump;
  a caller mutating a filter dict in place misses because the cache key is the
  canonical filter.
- Shared-host noise remains; the overlapping rows above are explicitly not
  claimed as speedups.
