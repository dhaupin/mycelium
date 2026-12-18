# T257-SQL-TVGD4: composite fast join count

## Question

T256 added composite hash joins and composite join-side filters. `COUNT(*)` on a
composite join still fell back to the general hash path because the direct
payload-reader count accepted one key. At 50k rows that cost 205.77 ms while the
single-key count stayed near 6 ms. Can the direct count use a composite key
without slowing the common single-key path?

## Result

Yes. `_fast_join_count_direct()` now takes lists of key columns. It reads a
tuple of values per row, keys the right hash counts by the tuple, and applies
one payload filter per key column. `_fast_join_count_single()` keeps the
original scalar path, so single-key joins do not pay tuple overhead.

On 5k rows at d8, best of 3:

| Query | Before T256 | After T256 | After T257 |
| --- | ---: | ---: | ---: |
| Composite `COUNT(*)` | 171.91 ms | 17.86 ms | 0.19 ms |

That is 904.8x faster than the nested-loop baseline and 94x faster than the
T256 general hash fallback. At 50k rows the same count drops from 205.77 ms to
0.75 ms (274x).

Controls at 50k are unchanged: single-key `join_count` 62.35 ms,
single-key filtered count 5.84 ms, composite `LIMIT 100` join 1.37 ms, and
composite `USING` 1.35 ms.

## What changed

- `_fast_join_count_direct()` accepts `left_keys` and `right_keys` lists.
- `_fast_join_count_single()` is the previous scalar implementation, restored
  for the one-column case.
- Composite rows are keyed by `tuple(value_key(value) for value in values)`.
- Per-column `$in` filters combine with `_combine_payload_filters()`.
- The same `MAX_JOIN_INDEX_ROWS` and `MAX_JOIN_INDEX_VALUES` bounds apply.

## Bounds and fallbacks

The direct path still requires every key column to have a payload or primary
key reader. A `rowid`, vector, or otherwise unreadable key column falls back to
the general hash count. A side above the row or value bound disables that side's
pushdown but keeps the exact count. `NULL` in any key column still does not
match.

## Verification

```bash
python -m pytest -q tests/test_sql_c4.py
python -m pytest -q tests/test_sql_dialects.py
python -m experiments.sql_corpus --dialect postgres
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
python -m experiments.sql_bench --rows 50000 --dim 8 --repeats 3
```

- SQL test modules: 92 passed.
- Full Python suite: 1735 passed, 1 skipped.
- Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56.
- Composite count tests cover no filter, left filter, right filter, and
  multi-column `USING`.

Receipt: `labs/data/join_count_probe_t257_tvgd4.json`.

## Next

- Per-row join-key probes for a filtered side above 10,000 rows.
- Index-aware `ORDER BY` combined with joins.
