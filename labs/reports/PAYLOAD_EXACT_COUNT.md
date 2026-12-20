# Exact payload count without materializing keys

## The gap

T291 left `count(*) WHERE n > 500` at 7.30 ms on 50,000 rows and 1.78 ms on
12,000 rows. Both the planner estimate and `payload_plan` built a match key set
for a single range filter, even when `MyceliumDB.count` only needed the number
of matches.

## The design

`mycelium/payload_index.py` adds `exact_candidate_count(where, index)`. It
counts posting lengths and ordered slice sizes without building a key set. It
supports single-field scalar equality, `$exists`, `$eq`, `$ne`, `$in` with
deduplicated canonical operands, `$nin`, and one or more range bounds. Range
bounds share `PayloadIndex.ordered_bounds`, so `ordered` and the count use the
same bisect limits. The helper returns `None` for compound, mixed-field,
unknown, or invalid filters. Callers keep the existing exact-key and
conservative plans for those filters.

`MyceliumKV.payload_exact_count(where)` builds the payload index lazily and
returns the count. `MyceliumDB.count(where)` uses it for unbounded counts
before `payload_plan`.

The SQL path uses the count only when the store has one visible table:

- `Engine._exact_payload_count` returns the exact count for an unprefixed
  table when `store.has_key_separator(TABLE_SEPARATOR)` is false.
- A prefixed table, or a store with hidden table keys, falls back to the exact
  key set plus `_visible_count`, which keeps the table visibility rules.
- `planner._scan_candidates` uses the exact count for its estimate. This
  removes the ordered key set that planning built before `_fast_count` ran.
- `MyceliumKV.has_key_separator(separator)` caches the key-separator check
  until the next key write or load. Unfiltered and fallback counts reuse it.

## Measurements

The probe is `python -m experiments.sql_key_probe`. The baseline receipts are
`labs/data/sql_key_probe_t290.json` (12,000 rows) and
`labs/data/sql_key_probe_t290_50k.json` (50,000 rows). The new receipts are
`labs/data/sql_key_probe_exact_count_12k.json` and
`labs/data/sql_key_probe_exact_count_50k.json`. All 50 probe rows match the
baseline in both runs.

| rows | case | before | after | change |
| --- | --- | --- | --- | --- |
| 12,000 | `count(*) WHERE n > 500` | 1.781 ms | 0.153 ms | 11.6x |
| 12,000 | `count(*) WHERE n IN (1, 2, 3)` | 0.076 ms | 0.082 ms | same |
| 50,000 | `count(*) WHERE n > 500` | 7.304 ms | 0.190 ms | 38.4x |
| 50,000 | `count(*) WHERE n IN (1, 2, 3)` | 0.081 ms | 0.079 ms | same |

The range-bound counts still intersect the exact match set with the key range,
so they still materialize keys. Their absolute times moved with shared-host
load in this run. For example, the 50,000-row `id BETWEEN ... AND n > 500`
probe read 6.58 ms (4.86 ms before) while its forced scan read 681.09 ms
(502.36 ms before). That path has no new counting logic; this report does not
claim a speedup for it.

## Verification

- `tests/test_payload_index.py`: compares `exact_candidate_count` with
  `exact_candidate_keys` across scalar, negative, set, range, mixed-type,
  invalid, and fallback filters.
- `tests/test_count_delete_where.py`: checks `MyceliumDB.count` counts without
  calling `payload_plan`, and checks the separator cache after put and delete.
- `tests/test_sql_count_plan.py`: checks SQL counts avoid `payload_plan` and
  `payload_candidates` for an equality filter, while `<>` and `IN` still fall
  back correctly.
- Focused suite: 123 passed.
- Full Python suite: 2432 passed, 58 skipped.
