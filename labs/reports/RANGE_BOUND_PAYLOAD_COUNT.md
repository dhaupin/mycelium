# Range-bound payload counts no longer materialize an exact key set

## The gap

Unbounded exact payload counts use posting lengths (`payload_exact_count`), but
bounded `MyceliumDB.count()` still called `payload_plan()`. A key range with a
residual payload filter therefore built the full match set, then either walked
it or intersected it with the key range. On 50,000 rows the residual counts
`WHERE id > ... AND n > 500` took 8.98 ms and `WHERE id >= '' AND n > 500` took
11.88 ms.

## The change

- `mycelium/payload_index.py`: add `exact_candidate_count_in_range()`. It
  counts exact single-field matches with `low <= key < high` using posting
  lengths, ordered-index slices, and bounded `$and` chains of `$ne` tests on one
  field. It never builds a key set. Existing `exact_candidate_count()` behavior
  is unchanged.
- `mycelium/store/kv.py`: add `payload_exact_count_in_range()`.
- `mycelium/db.py`: bounded `count()` now:
  - returns `payload_exact_count()` directly when the key bounds cover every
    store key (for example `id >= ''`);
  - scans range keys with the compiled predicate only when the range is much
    smaller than the exact match count;
  - otherwise calls `payload_exact_count_in_range()` without `payload_plan()`;
  - scans narrow ranges with the compiled predicate before falling back to
    `payload_plan()` for unsupported compound filters.
- `mycelium_ext/adapters/sql/executor.py`: `_key_range_count()` uses the cached
  `_store_has_separator()` check instead of scanning every key for the table
  separator on each count.

Prefix, start/end, after/before, hidden-table, and transaction rules are
unchanged. All result row counts match the T290 baseline on both 12k and 50k
receipts (50/50 cases).

## Measurements

`python -m experiments.sql_key_probe --single-rows 12000` and
`--single-rows 50000`; probe times in ms (previous exact-count receipt ->
range-count receipt):

| case | 12k old | 12k new | 50k old | 50k new |
| --- | ---: | ---: | ---: | ---: |
| `single_count_payload` (`n > 500`) | 0.153 | 0.148 | 0.190 | 0.308 |
| `single_count_residual` (`id > half AND n > 500`) | 1.487 | 1.336 | 8.978 | 3.982 |
| `single_count_residual_wide` (`id >= '' AND n > 500`) | 1.882 | 0.201 | 11.883 | 0.320 |
| `single_count_residual_between` (100-key window) | 1.323 | 0.315 | 6.580 | 0.281 |

The 50k `single_count_payload` control stays on the unchanged exact-count path;
its 0.190/0.308 ms difference is timing noise on the shared host. The wide
counts are 9.4x faster at 12k and 37x faster at 50k. The 100-key window counts
are 4.2x and 23x faster. The half-range residual is 2.3x faster at 50k and
1.1x faster at 12k.

Receipts: `labs/data/sql_key_probe_range_count_12k.json` and
`labs/data/sql_key_probe_range_count_50k.json`.

## Limits

- `single_count_residual` still walks the matching ordered-filter entries to
  check the key bounds; it cannot binary-search them by key without another
  ordered view.
- Filtered page residuals (`single_page_residual*`) are unchanged; they still
  use the candidate-set scan path.
- Timings are from a shared 2 vCPU host and are single-run receipts.

## Verification

- `tests/test_payload_index.py`: range count parity against brute-force
  predicate matches for all supported exact operators, `$and` `$ne` chains,
  empty bounds, and invalid bounds.
- `tests/test_count_delete_where.py`: bounded counts fail if `payload_plan` is
  called, match brute-force rows for all bounds operators and prefixes, and
  cover prefixed keys.
- `tests/test_sql_count_plan.py`: bounded SQL residual counts avoid
  `payload_plan`, match row counts, preserve prefixed table visibility, and
  preserve hidden prefixed-key filtering.
- Focused suite: 119 passed (`test_sql_key_range.py`, `test_sql_count_plan.py`,
  `test_payload_index.py`, `test_count_delete_where.py`).
- `scripts/task_ids.py check`, `scripts/check_docs.py`, and
  `scripts/check_release.py` pass.
