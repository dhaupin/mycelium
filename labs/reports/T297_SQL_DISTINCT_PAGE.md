# T297-SQL-PHASF: stop the scan when a DISTINCT page is full

## The gap

T294-SQL-TSXRN stopped pushing a `LIMIT` into the scan when `DISTINCT` decides
the count afterwards, which made `SELECT DISTINCT bucket FROM t LIMIT 2`
correct and left it reading every match. On 50,000 rows that page cost 167.49
ms and touched all 50,000 payloads.

## The change

The scan learns an optional `stop(row)` callback. `_scan_rows` calls it after
each row it builds and breaks when it returns `True`, in both the unfiltered
fast branch and the paged `db.scan` loop. A scan that can stop reads in growing
pages (`STOP_SCAN_CHUNK_ROWS`, 256, doubling), so a skewed column does not cost
a full materialization either.

`_distinct_stop(statement, sources, params, wanted)` builds the callback: it
evaluates the projection of each row, keeps a seen set keyed the same way the
`DISTINCT` block keys it, and answers `True` once `wanted = offset + limit`
distinct projections have been collected. The `DISTINCT` block downstream is
unchanged, so the result shape, `OFFSET`, and the row cap all keep working.

The callback is only built when stopping is sound:

- the projection is plain: no `GROUP BY`, `HAVING`, aggregate, window, or set
  operation, and no `DISTINCT ON`;
- there is a `LIMIT`;
- the order is absent or is the single primary-key column, so the scan order is
  the output order;
- the scan already applies the whole predicate (`statement.where is None or
  plan.where is not None`), because a residual predicate runs after the scan
  and the rows it would drop are exactly the ones an early stop might skip.

When the key order is descending, the scan walks the store from the end, so the
truncated page is the tail the query asked for.

## Two bugs the differential fuzz caught

The first cut of this change was wrong twice, and `experiments/sql_path_fuzz.py`
found both within 300 statements per seed:

```
SELECT DISTINCT s FROM t WHERE id < 'k0027' AND id = 'k0002' ORDER BY id LIMIT 1
  fast: ('c',)     row path: ()
SELECT DISTINCT n FROM t WHERE id < 'k0012' ORDER BY id DESC LIMIT 1
  fast: (23,)      row path: (None,)
```

The first is the unpushed-predicate case: the row path disables the payload
plan, so the scan read unfiltered rows, stopped after the first distinct value,
and the residual `id = 'k0002'` then dropped it. The second is the direction
case: `key_reverse` is only set for a row-per-row statement, so a `DISTINCT`
page with `ORDER BY id DESC` walked the store forwards and kept the head
instead of the tail. Both guards above are the fix; both shapes are pinned in
`tests/test_sql_scan_limit.py`, and with either guard removed twelve tests fail.

## Measurements

50,000 rows, PostgreSQL dialect, three rounds, minimum
(`experiments/sql_scan_limit_bench.py`; the reference in that script now
handles `DISTINCT` with a filter, an order, and a limit):

| Statement | Before | After |
| --- | --- | --- |
| `SELECT DISTINCT bucket FROM documents LIMIT 2` | 167.49 ms | **0.06 ms** |
| `SELECT DISTINCT bucket FROM documents WHERE bucket <> 'b1' LIMIT 3` | 215.00 ms | **15.33 ms** |
| `ORDER BY id DESC LIMIT 10` (T295) | 156.11 ms | 0.20 ms |
| `ORDER BY id LIMIT 10` (T294) | 140.78 ms | 0.10 ms |

The filtered `DISTINCT` shape is now bounded by the `<>` filter cost (14.4 ms
of the 15.33 ms); the distinct page itself is free. Receipt:
`labs/data/sql_scan_limit_t297.json`.

## What is pinned

`tests/test_sql_scan_limit.py` grows from 60 to 87:

- `test_a_distinct_page_stops_when_the_set_is_full` counts store payload reads
  and asserts a 3,000-row table answers `LIMIT 2..3 OFFSET 0..6` in at most
  `offset + limit + 1` reads.
- `test_a_filtered_distinct_page_reads_one_chunk` bounds a pushed predicate to
  one chunk of matches.
- `test_a_sorted_distinct_page_still_reads_everything` pins that
  `ORDER BY n DESC LIMIT 2` still reads the table, because the sort needs the
  whole distinct set.
- `test_a_distinct_page_needs_the_whole_predicate` and
  `test_a_descending_distinct_page_takes_the_tail` are the two fuzz regressions,
  each compared against the same query without a `LIMIT`.

The differential fuzz (`tests/test_sql_path_fuzz.py`, 3 seeds x 300 statements
per dialect) is green again, and a four-seed run across PostgreSQL and SQLite
compared 2,400 statements with no difference.
