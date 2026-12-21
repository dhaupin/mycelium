# T309-SQL-SR0MZ: an ORDER BY page read from the ordered index

## The gap

`SELECT id, n FROM t ORDER BY n LIMIT 10` built every row, sorted all of them,
and threw away all but ten. The payload index already keeps each ordered column
as a sorted `(value, key)` list, so the page is simply the first ten matches in
that list and only those ten rows need reading.

## The change

`Engine._order_index_rows` answers a single-table statement whose `ORDER BY` is
one payload column and that carries a `LIMIT`:

- the page is the first `OFFSET + LIMIT` matches in the ordered list;
- ties keep key order in both directions, so the answer matches the stable sort
  the row path applies (the descending walk reverses equal-value runs);
- `NULL` and missing values form one group, placed first or last through
  `_order_nulls_first`, so PostgreSQL's and MySQL's opposite defaults both hold;
- a filter narrows the walk to the exact candidate set, so only matching rows
  count toward the page;
- only the page's rows are read, through one `get_many` in page order.

## Results

100,000 rows, 8 dimensions, 1,000 integer values and 50 text values, payload
index built, PostgreSQL grammar, best of five, every answer compared with the
row sort:

| Case | Index page | Row sort | Speedup |
| --- | --- | --- | --- |
| `ORDER BY n LIMIT 10` | 2.076 ms | 288.344 ms | 138.9x |
| `ORDER BY n DESC LIMIT 10` | 2.367 ms | 288.129 ms | 121.7x |
| `ORDER BY n LIMIT 100` | 3.077 ms | 294.245 ms | 95.6x |
| `ORDER BY n LIMIT 10 OFFSET 5000` | 29.308 ms | 313.745 ms | 10.7x |
| `WHERE s = 's7' ORDER BY n LIMIT 10` | 2.559 ms | 11.486 ms | 4.5x |
| `ORDER BY n LIMIT 100000` | 485.092 ms | 501.630 ms | 1.03x |

The last row is the guard: a page covering the whole table declines
(`want >= visible`), so both columns measure the same row path and the 1.03x is
noise.

## What it refuses

A second order key, an order expression rather than a column, the key column or
the vector column, no `LIMIT`, a `LIMIT` at or above the row count, a
case-insensitive text column (MySQL and SQLite keep their collation sort), a
mixed number/string column, a table with a key prefix or a key separator, an
unloaded payload index, a filter the payload index cannot answer exactly, and a
transaction overlay, whose staged rows the store index cannot see.

## Evidence

- `tests/test_sql_order_limit.py`: 58 cases and 2 dialect skips. Eighteen
  statements run on three dialects against the shortcut-disabled row path and
  must agree, including the refused shapes; the rest pin tie order in both
  directions, the dialect null defaults, an unindexed store, an unknown column,
  a staged overlay, and that the page reads no more rows than it returns.
- The differential fuzz toggles `_order_index_rows`: 1,350 statements across
  three dialects, 0 differences.
- `experiments/sql_order_limit.py`; receipt `labs/data/sql_order_limit_t309.json`.
  Reproduce with `python -m experiments.sql_order_limit --count 100000 --out labs/data/sql_order_limit_t309.json`.
- Full suite: 3,010 passed, 55 skipped.
