# T274-SQL - wide filtered-side join probes, composite keys, calibrated recall

## Question

T247 and T249 prune one join side from a filtered other side, but only when the
distinct key set is at most 4,096 values. A wide filter (tens of thousands of
rows, thousands of distinct keys) fell back to materializing the whole other
side, and a primary-key join column could never be pruned at all because the
key is not in the payload. Three gaps were open:

1. A large filtered side still scanned the whole other side.
2. A composite join key had no probe; only single-column keys built an `$in`.
3. Vector `ORDER BY` queries ignored a measured search calibration.

## Result

All three are closed.

A single-column primary-key join column is now probed by storage key. The
executor converts each distinct join value to the target storage key and reads
only those rows, so a primary-key join no longer touches the target table. Other
join columns are probed through the payload index in chunks of at most 4,096
distinct key tuples, and composite keys use a per-tuple `$or` of their equality
parts. The fast `COUNT(*)` path uses the same probes: it counts left key
occurrences and multiplies by the matching right rows instead of enumerating
left rows.

`Engine(calibration=...)` accepts a `mycelium-search-perf@1` receipt. A vector
`ORDER BY` query uses the measured plan, and `EXPLAIN ANALYZE` reports the
estimated recall. A receipt whose index or dimension does not match a database
is ignored for that database.

## Measurements

50k `docs` rows over 2,000 join keys against a 200,000-row `tenants` table, d8,
best of 3. The fallback keeps every row but disables the probe with a right-side
`t.name LIKE '%'` predicate, so both arms return identical rows.

| Query | Fallback | Probe | Speedup |
| --- | ---: | ---: | ---: |
| `WHERE d.n < 25000`, materializing join, `LIMIT 1000` | 1,758.42 ms | 226.46 ms | 7.8x |
| `WHERE d.n < 25000`, `COUNT(*)` | 703.01 ms | 127.73 ms | 5.5x |
| `WHERE d.n < 100`, materializing join, `LIMIT 1000` | 1,547.57 ms | 1.85 ms | 837x |
| `WHERE d.n < 100`, `COUNT(*)` | 570.81 ms | 0.74 ms | 771x |

Every arm is row-for-row equivalent. Receipt:
`labs/data/sql_join_wide_t274.json`.

A 20k-row control against 40k tenant rows measured 101.70 vs 382.32 ms for the
wide join, 52.80 vs 160.76 ms for its count, 1.93 vs 294.12 ms for the narrow
join, and 0.74 vs 115.27 ms for the narrow count.

The T256/T257 composite controls are unchanged: `join_composite` 1.6 ms,
`join_composite_count` 0.8 ms, `join_composite_using` 1.5 ms, and
`join_left_filter` 10.7-11.1 ms against 10.9 ms before this change on the same
host.

## What changed

- `JoinProbe` (frozen dataclass) carries either chunked `filters` or `keys`.
- `_join_index_probe()` replaces `_join_index_filter()` and returns a
  `JoinProbe`. It returns `None` for a non-equi join, a target that is a CTE,
  view, or virtual table, a source with no alias predicate, a target with one,
  a non-scalar or non-finite key value, and more than 262,144 distinct tuples.
- `_primary_key_probe()` maps single-column primary-key values to storage keys.
- `_probe_entries()` yields `(key, payload)` for a key probe.
- `_pushdown_chunks()` combines an alias predicate with each filter chunk, and
  `_collection_rows()` scans once per chunk or reads the probed keys directly.
- `_fast_join_count_single()` counts distinct left keys and chunks the right
  filter; a primary-key right side is probed by key instead of scanned.
- `Engine(calibration=...)`, `Engine.calibration_for()`, and `Engine.fork()`
  carry a `SearchCalibration`. `--calibration` is on the SQL wire server and
  `sql.embedded`; `serve-http` and the replica cluster pass their receipt to
  the engine as well.
- `_vector_join_rows()` filters the driving matches by `Table.prefix`.
- A chunked probe over a target of at most 10,000 rows still uses one indexed
  scan, because one scan beats several probe rounds at that size.

## Composite keys on the vector join

T259 required the right side to be unique on its join keys and documented
composite-key targets as a fallback. The executor already accepts a composite
primary key that the join keys cover in full, so the doc was wrong, not the
code. Two gaps were found while pinning it:

- A composite-key target now has a test for both `INNER` and `LEFT`, compared
  row for row against the scan join, and a partial key (only one of two key
  columns) still falls back.
- Every declared table shares one store under its own key prefix, so a driving
  vector search could return another table's rows. `_vector_join_rows()` now
  drops matches outside the driving table's prefix. Before the fix a `LEFT`
  join over two declared tables returned the other table's storage key in the
  driving key column.

## Limits

- A materializing join still fails with `54000` above 1,000,000 estimated
  pairs. The probe lowers the materialized row count, not that estimate.
- Vector keys, text under a non-binary collation, full joins, CTEs, and views
  still materialize the other side.
- The probe is a partition of the source keys, not a bloom filter; a
  low-selectivity wide filter still reads many target rows.

## Reproduce

```bash
python -m experiments.sql_join_wide \
  --rows 50000 --keys 2000 --dimension 200000 --repeats 3 \
  --out labs/data/sql_join_wide_t274.json
python -m experiments.sql_bench --rows 50000 --dim 8 --repeats 3
python -m pytest tests/test_sql_join_wide.py tests/test_sql_vector_join.py -q
python -m pytest -q
python -m experiments.sql_corpus --dialect postgres
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
python -m experiments.sql_conformance
```

Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56. Shared conformance
15/15 on each dialect. Full Python suite: 1780 passed, 38 skipped.
