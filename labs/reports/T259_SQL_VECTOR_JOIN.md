# T259-SQL-QYCFV - vector index for `ORDER BY` combined with a join

## Question

`ORDER BY embedding <-> $1 LIMIT n` uses the vector index for a single table,
but the same query over a join materialized both sides and sorted every joined
row. On a large pair that either exceeded the 1M-row join cap (`54000`) or paid
a full cross join. Can the vector index answer the driving table and join only
the top `OFFSET + LIMIT` rows?

## Result

Yes for an `INNER` or `LEFT` join whose right side is unique on its join keys.
The driving table is searched through `MyceliumDB.search_with_budget()` for
`OFFSET + LIMIT` rows, and only those rows are joined. The result order and the
rows match the scan join exactly.

On 50k rows at d64 with 100 tenants, best of 5:

| Query | Scan join | Vector join |
| --- | ---: | ---: |
| Inner join, `LIMIT 10` | `54000` | 1.03 ms |
| Left join, `LIMIT 10` | `54000` | 1.00 ms |
| Inner join with `d.n < 25000`, `LIMIT 10` | `54000` | 20.06 ms |

The scan join cannot run at this size: 50,000 x 100 exceeds the 1M-row join
cap. Below the cap the speedup grows with the table:

| Rows (x 100 tenants) | Inner scan | Inner vector join | Speedup |
| ---: | ---: | ---: | ---: |
| 2,000 | 33.44 ms | 0.63 ms | 53x |
| 5,000 | 83.86 ms | 0.68 ms | 123x |
| 10,000 | 171.34 ms | 0.97 ms | 177x |

| Rows (x 100 tenants) | Filtered scan | Filtered vector join | Speedup |
| ---: | ---: | ---: | ---: |
| 2,000 | 27.17 ms | 1.23 ms | 22x |
| 5,000 | 66.25 ms | 1.96 ms | 34x |
| 10,000 | 137.21 ms | 3.57 ms | 38x |

The filtered query keeps 25,000 of 50,000 rows, so the index still ranks all
surviving candidates. That is why it does not scale like the unfiltered top-10.
Every equivalence check (inner, filtered, left) returns identical rows.

The benchmark query is:

```sql
SELECT d.id, t.name FROM docs d JOIN tenants t ON d.tenant = t.id
ORDER BY d.embedding <-> $1 LIMIT 10;
```

## What changed

- `planner.find_vector_order()` accepts the driving alias and an optional
  `qualified_only` flag, so a qualified `d.embedding` is matched even when the
  other table has a vector column with the same name.
- `executor._VectorJoinPlan` and `_vector_join_plan()` describe the plan: the
  driving table, alias, and columns, the other side, the pushed filter, `k`,
  and a `SelectPlan` with `strategy="vector_search"`.
- `executor._vector_join_rows()` searches the driving table, builds its rows,
  joins them with the materialized other side, and returns rows and sources.
  `_select_impl()` calls it before `_fast_join_count()`.
- `_join_order_needs_vector()` loads leaf vectors for the scan fallback when an
  `ORDER BY` reads a vector column. Before this, a descending or non-L2 vector
  order over a join failed with `column does not exist: d.embedding`.
- `EXPLAIN` reports `strategy: vector_join` with a `join` block; `EXPLAIN QUERY
  PLAN` renders `SEARCH <table> USING INDEX <index>`. `_last_plan` is reset on
  the scan join path so it does not report a subquery's plan.

## Bounds and fallbacks

The optimization requires a single `ORDER BY` on the left table's vector column
with `<->` or `vector_distance(..., 'l2')`, ascending, with a positive `LIMIT`.
It rejects `OFFSET + LIMIT` above 100,000, aggregates, windows, `GROUP BY`,
`HAVING`, `DISTINCT`, `DISTINCT ON`, and set operations. Both sides must be
plain table references that are not CTEs or views, and the right side's primary
key must be covered by the equality join keys. `USING` and `ON` forms work,
including composite keys.

Predicates are split per side. A predicate that references only the driving
alias is translated with `to_json_filter()` and pushed into the search, then
checked again on each row. A predicate that references only the other alias
runs on the other-side scan. A predicate that spans both aliases, a bare column
name, or an untranslatable form returns no plan and the exact scan join runs.

When the joined rows do not reach `OFFSET + LIMIT` - a right-side predicate
drops the NULL side of a left join, or the right side has no match - the search
deepens in doubling steps from `OFFSET + LIMIT` up to 100,000 rows. The outer
`WHERE` runs inside the loop, so the loop counts rows that actually survive. If the
right side has more than one row for a key, the join falls back, because the
prefix property no longer holds. `RIGHT` and `FULL` joins, descending order,
non-L2 metrics, and joins over subqueries or CTEs also fall back.

## Evidence

```bash
python -m pytest -q tests/test_sql_vector_join.py
python -m experiments.sql_vector_join --rows 50000 --dim 64 --tenants 100
python -m experiments.sql_vector_join --rows 5000 --dim 64 --tenants 100
python -m experiments.sql_corpus --dialect postgres --no-write
python -m experiments.sql_conformance
```

- Tests: `tests/test_sql_vector_join.py` (69, including a 48-case equivalence sweep).
- Receipt: `labs/data/sql_vector_join_t259.json`.
- Full Python suite at this pass: 1764 passed, 38 skipped.
- Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; shared conformance
  15/15 on all three dialects.
