# T295-SQL-N58QY: read a descending key page from the end

## The gap

T294-SQL-TSXRN taught `_scan_rows` to stop after `offset + limit` rows when the
statement is a plain projection and the `ORDER BY` is the single primary-key
column *ascending*. A descending order kept `scan_all`, so the whole table was
read and sorted to answer a ten-row page:

```sql
SELECT id FROM documents ORDER BY id DESC LIMIT 10;              -- 156.11 ms
SELECT id FROM documents WHERE bucket = 'b1'
  ORDER BY id DESC LIMIT 10;                                     -- 140.87 ms
```

`MyceliumDB.scan` already accepts `reverse=True` and a `before` cursor, so the
tail of the store is as cheap to read as the head.

## The change

Three lines of intent, in `_scan_rows`:

- the caller passes `reverse=key_reverse`, the same flag the key probe already
  used, so one notion of direction serves both paths;
- `scan_all` now treats `desc` like `asc`, because a descending page is also
  exactly `offset + limit` rows;
- the pagination loop continues with `before=` the smallest key returned
  instead of `after=` it, which is what a reverse walk needs. Reusing `after=`
  would have re-read the same top keys and looped until the page was full of
  duplicates.

The unfiltered fast branch (`type(db) is MyceliumDB`, no pushed predicate) walks
`store.ordered_keys()` in reverse, so it also stops after the page.

Multi-column, expression, and `NULLS FIRST/LAST` orders still read every match
and sort: `_key_order` returns `None` for them, so `key_reverse` stays `False`
and `scan_all` stays on.

## Measurements

50,000 rows, PostgreSQL dialect, three rounds, minimum
(`experiments/sql_scan_limit_bench.py`):

| Statement | Before | After |
| --- | --- | --- |
| `ORDER BY id DESC LIMIT 10` | 156.11 ms | **0.19 ms** |
| `WHERE bucket = 'b1' ORDER BY id DESC LIMIT 10` | 140.87 ms | **1.28 ms** |
| `ORDER BY id LIMIT 10` (T294) | 140.78 ms | 0.09 ms |
| `WHERE bucket = 'b1' ORDER BY id LIMIT 10` (T294) | 131.97 ms | 1.27 ms |
| `WHERE bucket <> 'b1' ORDER BY id LIMIT 10` | 170.67 ms | 15.17 ms |
| `DISTINCT bucket LIMIT 2` (T294, still a full read) | 164.47 ms | 169.11 ms |

Receipt: `labs/data/sql_scan_limit_t295.json`, which also re-checks every shape
against a Python reference.

## What is pinned

`tests/test_sql_scan_limit.py` grows from 39 to 60:

- `test_a_key_ordered_page_reads_only_the_page` wraps the store's payload reads
  in a counter and asserts a page of `limit` rows at `offset` reads at most
  `offset + limit + 1` payloads, for both directions and three page shapes
  including `LIMIT 1 OFFSET 199`. Without the change the six descending cases
  fail, because the page read all 200 rows.
- `test_a_filtered_key_ordered_page_reads_only_matching_pages` does the same
  through the payload index on a descending page and stays under 60 reads of
  200.

The existing `test_key_order_page_matches_the_full_read` already compared both
directions against the full read for five `LIMIT`/`OFFSET` combinations, so
correctness was pinned before this change; the new tests pin the cost.

## Follow-up still open

`SELECT DISTINCT x FROM t LIMIT n` still reads the whole table: the scan does
not know the projection, so it cannot stop when the distinct set is full.
