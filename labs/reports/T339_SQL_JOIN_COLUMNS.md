# T339-SQL-71BJ3: a join aggregate that reads columns, not rows

The 100k-row one-on-one lane put the grouped join at 92.97 ms against SQLite's
3.75 ms: 24.8x slower, the worst gap in the whole SQL surface. The row path
builds one dict per candidate, merges it with its match, and evaluates every
aggregate expression per row. The same answer from payload columns is a mask, a
match array, and a few reductions.

## What changed

- `Engine._column_join_aggregate()` answers a two-table inner equi-join with
  `count`, `sum`, `avg`, `min`, and `max`, grouped or not. It is tried before
  `_relation_rows()` and returns None for any shape it cannot answer exactly.
- `PayloadColumns.key_coded()` reads a table's storage keys as codes. A declared
  table keeps its key column out of the payload, so a join key that is the
  primary key had no column view before.
- `Engine._column_group_result()` is the output stage both column paths now
  share: group id back to key values, aggregate entry back to the scalar the row
  path would produce, then ORDER BY, LIMIT, OFFSET, and result OIDs.
- `Engine._join_output_estimate()` replaces the cross-product estimate in the
  join row cap. `2000 x 600` pairs is 1.2M and was refused even when the keyed
  output was 600 rows; bucketing the right side counts what the hash join will
  actually emit, so a fact table against a small dimension table answers instead
  of raising `54000`. A real fan-out still fails closed.

The path requires: an inner join of two declared tables in one store, an
`ON a.x = b.y` condition, a right side unique on the join key, every select item
a group column or one of the five aggregates, `sum`/`avg` arguments built from
column references, literals, and `+ - *`, and a WHERE whose conjuncts each read
one side. Anything else, including LEFT/RIGHT joins, HAVING, DISTINCT, window
frames, extra `ON` predicates, ambiguous names, and duplicate right keys, runs
the row path unchanged.

## Result

`python -m experiments.sql_join_columns --rows 100000 --queries 30` on 4 cores,
x86_64, NumPy 2.5.5, Python 3.13.15. Receipt:
`labs/data/sql_join_columns_t339.json`.

| case | row path p50 | column path p50 | speedup |
| --- | ---: | ---: | ---: |
| join_group_filtered | 91.643 ms | 0.707 ms | 130x |
| join_group_all | 1,086.529 ms | 2.063 ms | 527x |
| join_group_product | 1,476.640 ms | 2.471 ms | 598x |
| join_group_right_filter | 948.346 ms | 2.224 ms | 426x |
| join_ungrouped | 1,301.807 ms | 2.787 ms | 467x |

The unfiltered rows are the ones the row cap used to refuse; before
`_join_output_estimate()` the row path could not answer them at all.

The one-on-one lane (`python -m experiments.sql_1v1 --engines mycelium sqlite
--rows 100000 --queries 200 --reopen`) moves the join op from 92.97 ms to
0.778 ms and SQLite from 24.8x faster to 4.7x slower:

| op | mycelium p50 | sqlite p50 | ratio | digest |
| --- | ---: | ---: | ---: | --- |
| point_get | 0.062 ms | 0.008 ms | 0.13x | same |
| range_count | 2.151 ms | 0.297 ms | 0.14x | same |
| filter_agg | 0.328 ms | 3.183 ms | 9.70x | same |
| group_by | 0.940 ms | 64.020 ms | 68.1x | same |
| join | 0.778 ms | 3.680 ms | 4.73x | same |
| order_limit | 0.282 ms | 0.018 ms | 0.06x | same |

Every result digest still matches SQLite's, so the fast path answers the same
question.

## What is exact and what is not

- Counts, `min`, `max`, and integer sums are exact.
- A float sum is a float64 array reduction. Its last digits depend on the order
  the engine adds in, which SQL does not define, so a float sum can differ from
  a sequential Python sum by a few ULPs. The benchmark compares values with
  `rel_tol=1e-9, abs_tol=1e-6` and records `exact_match` separately; three cases
  are value-equal and not bit-equal.
- A group by without ORDER BY has no defined row order. The column path emits
  groups in first appearance in key order, the same contract as the single-table
  column path; the row join path emits them in its own materialization order.
- A `sum`/`avg` argument may combine two columns (`sum(i.price * d.weight)`)
  because that is the shape the lane measures. A NULL on either side drops the
  row from the sum, as SQL requires.

## Tests

`tests/test_sql_join_columns.py` compares the column path against the row path
on eleven shapes and pins that the path is used, that a duplicate right key, a
left join, a mixed-side filter, HAVING, and an extra `ON` predicate all fall
back, and that a write rebuilds the views. `tests/test_sql_c4.py` gains the two
join-cap cases. Full Python suite: 3,640 passed, 18 skipped. Corpora: PostgreSQL
90/90, MySQL 90/90, SQLite 59/59. Shared conformance: 15/15.

## Next gaps

In the same lane, in order of cost: bulk insert (29.2k rows/s against SQLite's
431.5k), `order_limit` (0.282 ms against 0.018 ms), `point_get` (0.062 ms
against 0.008 ms), and `range_count` (2.151 ms against 0.297 ms).
