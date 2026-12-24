# T395-SQL-MCEJ0: the ordered page stops translating a filter it does not use

## What was wrong

`_run_order_limit_select` translated the `WHERE` clause into the payload filter
language on every execution, and `_order_index_rows` then walked that filter a
second time to read the bounds of the ordering column. When the predicate is
nothing but bounds on that column, both steps are pure overhead: the walk only
needs `low` and `high`, which the SQL tree already holds.

The page walk had a second cost. `_ordered_page_keys` built a list for every
run of equal values and handed it to an inner generator that sorted it, picked
from it, and reversed it. On a high-cardinality column every run is one key, so
a ten-row page paid ten generator calls, ten sorts, and ten reversals to hand
back ten keys unchanged.

Measured on the 1v1 `order_limit` shape at 100k rows, the split was 5.4 us
translating the filter, 3.4 us proving the range safe, 27.5 us inside
`_order_index_rows` (9.7 us of it the run walk), and the rest in the page
projection and the statement dispatch.

## What changed

- `_ordered_bounds_from_sql()` reduces an `AND` tree of comparisons on the
  ordering column against a literal or a bound parameter to the same
  `(low, low_inclusive, high, high_inclusive)` tuple `_ordered_range_bounds()`
  produces from the translated filter. It applies the kind rule
  `range_pushdown_allowed()` applies (a text column takes text bounds, a numeric
  column takes numeric ones), so it accepts exactly what the translated path
  would have accepted. Anything else - a residual conjunct, an `OR`, another
  column, a bound of the wrong kind, a non-literal right side, a flipped
  comparison - returns `None` and the translated path runs as before.
- `_run_order_limit_select` no longer translates eagerly. The page asks for the
  bounds first and only translates when the SQL tree cannot answer them.
- `_ordered_page_keys` yields a run of one key directly. Every branch of the run
  helper answered a singleton with that same key, so the sort, the bounded pick,
  and the reversal were all dead work for it.

## Measurement

`python -m experiments.sql_order_page_cost` builds one 100k-row table and runs every
shape in round-robin order inside one process, so host noise cannot pick the
winner. Medians of 40 rounds, microseconds:

| shape | before | after | |
| --- | --- | --- | --- |
| `price >= ? ORDER BY price DESC, id ASC LIMIT 10` | 85.0 | 55.7 | 1.53x |
| same, `LIMIT 1` | 96.5 | 77.6 | 1.24x |
| same, `LIMIT 10 OFFSET 100` | 141.3 | 59.0 | 2.39x |
| `price >= ? AND price < ?`, ascending | 73.6 | 42.2 | 1.74x |
| no predicate, same page | 42.0 | 33.0 | 1.27x |
| range plus a residual `qty = 3` | 1807.8 | 1791.0 | 1.01x |
| low-cardinality ties, `ORDER BY qty DESC` | 4448.1 | 4432.8 | 1.00x |

The offset page gains most because the walk skips more keys, and every skipped
key was paying for a run helper it did not need. The residual and tie shapes are
unchanged on purpose: neither reaches the bounds path.

The 1v1 lane resolves the same move (`python -m experiments.sql_1v1 --rows 100000
--queries 200 --engines mycelium sqlite`): `order_limit` 0.052 to 0.040 ms per
query against sqlite's 0.027 ms, so the lane closes from 2.9x behind to 1.5x.
`point_get` reads 0.009 ms against 0.008, and `txn_100` stays where T394 left
it; neither shape changed on purpose. Receipt:
`labs/data/sql_1v1_t395_after.json`.

## Agreement

`tests/test_sql_order_page_plan.py` runs 19 statement shapes twice on identical
databases, once through the compiled page and once with `_order_limit_select`
stubbed out so the general machinery answers, and compares the command tag and
every row. The shapes cover inclusive and strict bounds, `BETWEEN`, a residual
conjunct, an `OR`, text and numeric ordering, both directions, a reversed tie
direction, `OFFSET`, a limit past the end, `LIMIT 0`, `SELECT *`, and a string
bound against a numeric column. Two further tests pin that the shapes the
agreement list relies on really compile, and that the SQL-tree bounds walk
declines everything it cannot prove.

## Left open

The low-cardinality tie page is still 4.4 ms: `ORDER BY qty DESC, id ASC LIMIT
10` with seven distinct values walks a 14,000-key tie run and sorts it to find
ten keys. The payload index stores ties in key-text order, so the answer is the
first ten keys of the run in key order, and a numeric key order could come from
the key index instead of a sort. That is a separate task.
