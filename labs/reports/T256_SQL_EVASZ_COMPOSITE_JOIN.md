# T256-SQL-EVASZ: composite equi-join keys

## Question

The join executor recognized only a single equality key. A join on
`ON a.tenant = b.tenant AND a.n = b.n`, or `USING (tenant, n)`, fell back to a
nested loop. At 50k rows the row estimate then tripped `MAX_JOIN_ROWS` before
the filtered side could prune the other side. Can the hash join and the
join-side payload filter use a composite key without changing SQL semantics?

## Result

Yes. `_equi_join_keys()` now returns every equality pair from an `AND` tree and
supports multi-column `USING`. The hash join buckets and probes on the tuple.
The join-side `$in` filter emits one filter per key column and combines them
with `$and`, so the target payload index still prunes before materialization.

On 5k rows at d8, best of 3:

| Query | Before | After | Speedup |
| --- | ---: | ---: | ---: |
| Composite `ON`, `LIMIT 100` | 156.63 ms | 0.41 ms | 382x |
| Composite `USING`, `LIMIT 100` | 30.82 ms | 0.42 ms | 73x |
| Composite count | 171.91 ms | 17.86 ms | 9.6x |

At 50k rows the after timings are 1.37 ms for the composite `ON` query,
1.29 ms for `USING`, and 205.77 ms for the count. The 50k before case did not
run: the unfiltered right side made the estimate 2.5M rows, above
`MAX_JOIN_ROWS`. The composite filter now reads about 50 right rows instead of
50,000.

The benchmark query is:

```sql
SELECT a.id, b.id FROM docs a JOIN docs b
ON a.tenant = b.tenant AND a.n = b.n
WHERE a.n = 123 LIMIT 100;
```

## What changed

- `_equi_join_keys()` returns `list[(left_name, right_name)]` instead of one
  pair.
- `AND` collects equality pairs; `OR`, `NOT`, non-column comparisons, and
  mismatched column OIDs return no pair.
- `_hash_join()` keys buckets and probes by the tuple of key values. `NULL` in
  any key column never matches, which preserves equi-join null semantics.
- `_join_index_filter()` builds one bounded `$in` filter per key column and
  combines them with `$and`. The exact join and the full SQL predicate still
  run, so extra `ON` predicates and `OR` subtrees stay exact.
- `_fast_join_count()` uses the composite hash path. The single-key direct
  count path is unchanged; composite `COUNT(*)` falls back to the general hash
  count.

## Bounds and fallbacks

The join-side filter keeps the T247/T249 bounds: at most 10,000 source rows and
4,096 distinct values per key column, scalar finite values only, and no
primary-key, `rowid`, or vector keys. A column that cannot be pushed is skipped
while the remaining columns still prune. CTEs, views, full joins, and column
types that do not match the join values fall back to the exact nested path.

A left join still emits unmatched left rows. A right join still emits unmatched
right rows. A composite `USING` join hides every using column on the right, the
same as the single-column form.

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
- New tests cover composite `ON`, composite `USING`, composite count,
  unmatched left and right rows, and an `OR` predicate that must stay exact.

Receipt: `labs/data/join_probe_t256_evasz.json`.

## Next

- Extend the single-key fast count to composite keys. Done in T257.
- Per-row join-key probes for a filtered side above 10,000 rows.
- Index-aware `ORDER BY` combined with joins.
