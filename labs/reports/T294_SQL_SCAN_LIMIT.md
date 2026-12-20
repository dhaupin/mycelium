# T294-SQL-TSXRN: a LIMIT reaches the scan only when one row is one row

## The gap

`_scan_rows` stops after `offset + limit` rows when it is allowed to. That is
the whole point of a page, but it is only sound when the statement projects one
output row per scanned row. The caller decided with

```python
bool(statement.order) or (statement.where is not None and plan.where is None)
```

which says nothing about `DISTINCT`, `GROUP BY`, `HAVING`, a window frame, a set
operation, or an aggregate. So a query whose count is decided *after* the scan
could still stop the scan early. Two consequences:

**A short answer.** `SELECT DISTINCT tenant FROM documents LIMIT 2` on a table
whose first twelve rows share one tenant returned one row. The scan read two
rows, the dedup left one, and the limit was already spent:

```sql
SELECT DISTINCT s FROM t LIMIT 2;   -- (('a',),)  should be (('a',), ('b',))
SELECT DISTINCT s FROM t LIMIT 6;   -- 5 rows for 7 distinct values
```

**A slow answer.** Every `ORDER BY` forced `scan_all`, so a page sorted by the
primary key read the whole table and sorted it even though the storage order
already *is* that order. On 50,000 rows:

```sql
SELECT id FROM t ORDER BY id LIMIT 10;                          -- 140.78 ms
SELECT id FROM t WHERE bucket = 'b1' ORDER BY id LIMIT 10;      -- 131.97 ms
```

## The design

One predicate, computed once, says whether one scanned row is one output row:

```python
row_per_row = (
    statement.having is None
    and not statement.group_by
    and not statement.distinct
    and not statement.distinct_on
    and not statement.set_ops
    and not any(_is_aggregate(item.expression) for item in statement.items)
    and not any(window for item in statement.items
                for window in _iter_windows(item.expression))
)
```

It gates both decisions:

- **The scan limit.** `scan_all = not row_per_row or ...`, so a statement that
  can change the count reads every match.
- **The key stop.** `_primary_key_rows(..., stop_after=offset + limit)` was
  already gated by the same conditions inline; it now reads the shared flag.

And one more term for the sort: the order is already the scan order when
`_key_order()` reports `asc` — the `ORDER BY` is exactly the single primary-key
column, ascending, with no `NULLS` clause. Then the scan may stop at
`offset + limit` and the sort has nothing to do. A descending order, a
multi-column order, an expression order, or a `NULLS FIRST/LAST` clause still
reads every match and sorts, because the scan is forward-only in key order.

`DISTINCT` without an order stays a full read. The scan does not know the
projection, so it cannot stop when the distinct set is full; the honest cost of
`SELECT DISTINCT x FROM t LIMIT 2` is a full scan, which is what it now pays.
That is slower than the wrong answer it used to return (0.05 ms, one row) and
the same cost as `SELECT DISTINCT x FROM t`.

## Measurements

50,000 rows, PostgreSQL dialect, three rounds, minimum
(`experiments/sql_scan_limit_bench.py`):

| Statement | Before | After |
| --- | --- | --- |
| `ORDER BY id LIMIT 10` | 140.78 ms | **0.09 ms** |
| `WHERE bucket <> 'b1' ORDER BY id LIMIT 10` | 170.67 ms | **14.92 ms** |
| `WHERE bucket <> 'b1' LIMIT 10` | 15.28 ms | 16.66 ms |
| `WHERE bucket = 'b1' ORDER BY id LIMIT 10` | 131.97 ms | **1.28 ms** |
| `DISTINCT bucket LIMIT 2` | 0.05 ms, **1 row (wrong)** | 165.19 ms, 2 rows |

The residual-filtered page costs about 15 ms because the `$and` payload filter
itself costs about 15 ms on 50,000 rows; the scan and the sort are gone. Receipt:
`labs/data/sql_scan_limit_t294.json`, which also re-checks every shape against a
Python reference and records any mismatch.

Corpora: PostgreSQL 90/90, MySQL 90/90, SQLite 59/59, with a new
`distinct-limit` case in each that fails on the old executor
(`expected tag 'SELECT 2', got 'SELECT 1'`).

## What is pinned

- `tests/test_sql_scan_limit.py` (39) runs on all three dialects: `DISTINCT`
  with a `LIMIT` returns enough rows, `DISTINCT ... ORDER BY ... LIMIT` is the
  sorted prefix, `GROUP BY ... LIMIT` is not shortened, a key-ordered page
  equals the full read sliced at five `LIMIT`/`OFFSET` combinations in both
  directions, a page with a pushed residual and a page with an unpushed `LIKE`
  both match, a second order key still reads everything, and the counts are
  unchanged. A staged `INSERT` inside `BEGIN` is visible in the ordered page,
  in both directions and through a predicate, and `ROLLBACK` removes it: the
  page reads through `db.scan`/`db.get`, so a transaction overlay keeps
  working now that `LIMIT` queries take the key-order path by default.
- `sql/corpus/{postgres,mysql,sqlite}/corpus.json` gain `distinct-limit`.
- `experiments/sql_scan_limit_bench.py` reproduces the table above and exits
  non-zero if any shape disagrees with its reference.

## Follow-ups

- `SELECT DISTINCT x FROM t LIMIT n` could stop once the distinct set is full.
  That needs the projection in the scan loop, so it is its own task.
- A descending key-ordered page still reads every match. `MyceliumDB.scan`
  accepts a reverse walk, so `ORDER BY id DESC LIMIT n` can use it once the
  cursor handling for `before` is wired through `_scan_rows`.
