# T249 - SQL - filtered-right-side join-key pruning

## Question

T247 prunes the right side of a join from a filtered left side. The common
`JOIN ... WHERE right.column = value` shape still scanned the whole left table.
Can the same join-key `$in` filter work in the other direction without changing
inner, left, or right join semantics?

## Result

Yes for inner and right joins. A filtered right side now prunes the left side
before it is materialized. A left join still prunes only its right side, and a
right join still preserves unmatched right rows. The fast `COUNT(*)` path does
the same work while it builds the right hash counts.

On 50k rows at d8, best of 5:

| Query | Before T249 | After T249 | Speedup |
| --- | ---: | ---: | ---: |
| Right-filtered join, `LIMIT 100` | 46.26 ms | 6.94 ms | 6.67x |
| Right-filtered join count | 28.47 ms | 5.50 ms | 5.18x |
| Left-filtered join control | 8.02 ms | 7.90 ms | unchanged |
| Left-filtered count control | 5.58 ms | 5.66 ms | unchanged |
| Unfiltered join count control | 58.42 ms | 59.04 ms | unchanged |

The benchmark query is:

```sql
SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant
WHERE b.n = 123 LIMIT 100;
```

`b.n = 123` selects about 50 right rows. Their distinct tenants become an `$in`
filter on the left tenant payload index, so the executor reads about 2,500 left
rows instead of 50,000.

## What changed

- `_join_index_filter()` takes a `source_side`. It reads distinct join values
  from the filtered side and builds the `$in` filter for the other side's
  payload index.
- `_relation_rows()` reverses materialization for an inner or right join when
  only the right side has a pushed predicate. It materializes the right side
  first, derives the left filter, then materializes the left side with that
  filter.
- `_fast_join_count_direct()` collects filtered right values while it builds
  the hash counts, then scans only the matching left rows. A broad right result
  falls back to the full left scan.

## Bounds and fallbacks

The filter stays bounded: at most 10,000 source rows and 4,096 distinct
values, scalar finite values only, and no primary-key, `rowid`, or vector keys.
It also falls back for CTEs, views, full joins, non-binary text collations,
and column types that do not match the join values. The exact SQL predicate
still guards every row, and the exact join still runs.

A right join prunes only its left side, so unmatched right rows still emit. A
left join prunes only its right side, so unmatched left rows still emit.

## Full benchmark

```text
count_all              1.8 ms
filter_eq              2.5 ms
filter_range          26.5 ms
like_prefix           80.8 ms
group                 56.1 ms
order_top10           63.5 ms
join_count            59.0 ms
join_filter            6.9 ms
join_filter_count      5.5 ms
join_left_filter       7.9 ms
join_left_filter_count 5.7 ms
project_100            0.2 ms
expression           145.2 ms
concat_unordered     167.0 ms
concat_ordered       282.0 ms
```

Receipts: `labs/data/sql_bench_t249.json` and
`labs/data/sql_join_probe_t249.json`.

## Verification

```bash
python -m pytest -q tests/test_sql_c4.py
python -m pytest -q tests/test_sql_dialects.py
python -m experiments.sql_corpus --dialect postgres
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
python -m pytest -q
```

- `tests/test_sql_c4.py`: 20 passed.
- `tests/test_sql_dialects.py`: 26 passed; 46 with C4.
- Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56.
- Full Python suite: 1697 passed, 1 skipped.

New tests cover an inner join with only the right side filtered and a right
join whose filtered right row has no left match.
