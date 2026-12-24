# T385-SQL-KP3P4: a compiled ordered page

`ORDER BY col LIMIT n` is the most common query a store sees after a point
read, and it was paying for the whole generic SELECT path before it reached the
ordered walk. The point read already compiles its shape once; this applies the
same treatment, plus projection pushdown and a bounded tie sort.

## Where the time went

100k rows, the harness's `order_limit` statement, per-query medians with the
engine's own timers:

| phase | µs/query | calls |
| --- | --- | --- |
| `_order_index_rows` | 78.7 | 1 |
| `build_select_plan` | 38.4 | 1 |
| `_compile_scalar` | 15.4 | 8 |
| `_table_sources` | 8.9 | 1 |
| `_primary_key_rows` (probed, rejected) | 4.6 | 1 |
| `_row_builder` | 3.7 | 1 |
| `_point_select` (probed, rejected) | 0.7 | 1 |

Only the ordered walk can change the answer. Everything else is a pure function
of the statement shape and the table.

## What changed

`_order_limit_select` compiles `(table, alias, result columns, projection
getters, row builder, ordered field, index)` once per statement shape and
memoizes it; `_run_order_limit_select` replays it. It engages only for a shape
the ordered walk can answer exactly: one table, no CTE/view/virtual source, no
`GROUP BY`/`HAVING`/`DISTINCT`/`DISTINCT ON`/set ops, a `LIMIT`, one or two
`ORDER BY` keys where the first is an indexed payload column, and a projection
of bare columns or `*`. Anything else falls through to the general path
untouched, and a `None` from the walk hands back the same way.

The bound values are still resolved per call — `to_json_filter` with the same
`allow_range` decision `build_select_plan` makes, so range bounds and candidate
sets are unchanged.

Two further wins came from the compiled plan being able to see the projection:

- **Projection pushdown.** The row builder already accepts a `needed` set; the
  compiled plan passes the columns the projection names, so a three-column page
  stops copying the rest of the payload. `SELECT *` keeps the full row.
- **Bounded tie sort.** `emit()` sorted a whole tie group to return ten keys.
  It now picks only the keys that can reach the page
  (`heapq.nlargest/nsmallest(limit, run, key=tie_sort)`, which is defined as
  `sorted(...)[:n]`), and the tie key strips the table prefix inline instead of
  calling back into the engine per key.

## Measurements

Same statement, compiled path against the general path in one process:

| shape | compiled | general | speedup |
| --- | --- | --- | --- |
| `WHERE price >= $1 ORDER BY price DESC, id ASC LIMIT 10` | 80.5 µs | 161.2 µs | 2.00x |
| `ORDER BY price DESC, id ASC LIMIT 10` | 54.6 µs | 98.8 µs | 1.81x |
| `ORDER BY qty DESC, id DESC LIMIT 10` (100 distinct values) | 332.9 µs | 388.1 µs | 1.17x |

Board, 100k rows, 200 queries:

| lane | T383 | T385 | sqlite | vs sqlite |
| --- | --- | --- | --- | --- |
| filter_agg | 0.330 | 0.334 | 3.242 | 9.71x |
| group_by | 0.982 | 0.945 | 63.704 | 67.41x |
| join | 0.648 | 0.631 | 3.741 | 5.93x |
| order_limit | 0.206 | 0.089 | 0.018 | 0.20x |
| point_get | 0.012 | 0.012 | 0.008 | 0.67x |
| range_count | 0.056 | 0.056 | 0.289 | 5.16x |
| txn_100 | 9.888 | 9.949 | 4.021 | 0.40x |
| bulk_insert (rows/s) | 34,916 | 35,956 | 378,636 | 10.53x |
| bulk_insert_batch (rows/s) | 37,441 | 38,171 | 1,011,102 | 26.49x |

`order_limit` went from 11.4x behind sqlite to 4.9x. Every other lane held
within run-to-run noise.

## What is left

The remaining ~80 µs is row materialization, not query planning:

| step | µs per 10-row page |
| --- | --- |
| `build` x 10 (narrowed to 3 columns) | 20.7 |
| `_get_many_refs` | 9.2 |
| projection (3 getters x 10 rows) | 4.6 |
| `to_json_filter` | 6.1 |
| `db.count(prefix)` | 2.5 |

sqlite's 18 µs returns ten tuples from C with no per-row dict. Beating it would
need a row representation that is not a Python dict per row, which is a
different product decision, not a query-path fix.

The low-cardinality shape (`qty` with 100 distinct values) is still ~330 µs:
the payload index stores ties in key **text** order, so a numeric tiebreak
needs a sort of the group. A numeric tie index would make it O(k); that is an
index format change.

## A tie-order difference that is not new

`ORDER BY qty DESC LIMIT 10` without a tiebreak returns the same rows in
Mycelium as in its own row-sort path, but not the same rows as sqlite: ties
come back in storage-key **text** order (`10041, 10212, ... 1113`), where
sqlite uses numeric rowid order (`34, 161, 271, ...`). Verified identical on
the pre-T383 tree, so this predates the work here. Both orders are valid for an
unordered tie group, and adding the tiebreak (`ORDER BY qty DESC, id DESC`)
matches sqlite exactly. It is recorded here rather than changed, because
sorting every tie group numerically would cost the walk the speed it just
gained.

## Verification

- New tests in `tests/test_sql_order_limit.py`: the compiled page against the
  general path for every tie statement, projection narrowing (`SELECT id`
  narrows, a computed column keeps the general path), narrowed projections
  against the row sort, and a large tie group answering a small page.
- Parity against sqlite: every tie direction, offsets, a range predicate, a
  category predicate, `SELECT *`, and a single-column page match byte for byte
  except the documented unordered-tie case above.
- Full suite: 3957 passed, 79 skipped.
- Receipts: `labs/data/sql_1v1_t385_2eng.json`.
