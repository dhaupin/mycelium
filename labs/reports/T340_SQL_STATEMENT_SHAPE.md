# T340-SQL-SRG0E: one parse per statement shape, and a range that builds its index

Two throughput fixes on the SQL path, both measured against `sqlite3` on the
same 50,000-row table.

## 1. A statement issued with its values inline parses once

`Engine._parse_cached()` keyed its cache on the exact statement text. Bound
parameters reuse one text, so they always hit; inline literals never do, because
every value makes a new string. A client that writes `INSERT ... VALUES (1, 'a')`
and then `VALUES (2, 'b')` paid a full tokenize and parse for every row, about
47 us on this table.

`literal_shape()` in `mycelium_ext/adapters/sql/parser.py` scans a statement once
with a single regex pass and returns a literal-free shape key plus the literal
values in order. `Engine._shape_cache` holds one parsed tree per key, and
`rebind_literals()` rebuilds that tree with the new values by replacing only the
nodes on the path to each literal, so most of the tree is shared.

The shape cache is guarded by construction rather than by trust:

- Text the scanner cannot read exactly as the tokenizer would is refused up
  front: comments, quoted identifiers, dollar quotes, named parameters, and
  backslash escapes return no shape.
- A shape is only stored when the parser's literal order and types agree with
  the text scan, so a parser that folds, reorders, or drops a literal keeps the
  exact-text path instead of caching a shape that would rebind wrongly.
- A sign is an operator, not part of a literal. `= 5` and `= -5` are different
  shapes, which is why the scanner does not absorb a leading `-` into a number.
- `Engine._select_shape()` and `Engine._insert_plan()` now key on the shape
  instead of the statement object, so both memos keep hitting across a rebind.

Measured in one process with the shape cache turned off and on:

| Workload | before | after | |
| --- | --- | --- | --- |
| 20,000 inline single-row inserts | 87.3 us/row | 42.9 us/row | 2.04x |
| varying-text point read | 175.0 us | 85.7 us | 2.04x |

Inline inserts go from 11.5k to 23.3k rows/s. Bound parameters are unchanged,
because they already hit the exact-text cache.

## 2. A range on a fresh store builds the index it needs

`range_pushdown_allowed()` reads `store._payload_index` directly to prove a
column holds one storage class, and returned False when the index was absent. So
the first range query on a fresh store fell back to a row scan, and the row scan
never builds the index, so every later range query took the same slow path.

The gate now builds the index the way `payload_candidates()` does, but only after
it finds an ordered comparison, so a primary-key lookup or an ordered page does
not pay for an index it never uses.

`count(*) FROM items WHERE category = ? AND qty > ?`, 20,000 rows, fresh store:

| | before | after |
| --- | --- | --- |
| first call | 46 ms | 280 ms index build, then 1.26 ms |
| every later call | 46 ms | 1.26 ms |

At 50,000 rows the same query is 1.26-1.32 ms in steady state against `sqlite3`'s
1.86-1.89 ms, so mycelium now leads on this shape by 1.4x. The one-time build is
the trade: it costs about 2.4 full scans, and it is paid once per store rather
than once per query. `build_payload_index()` (or `CREATE INDEX`) persists it, so
a reopened store starts warm and skips the build.

## 3. Where the 1v1 lane stands

`experiments/sql_1v1.py` binds every value as a parameter, so fix 1 does not move
it and fix 2 only moves it after the payload index exists. Re-running the 100k
lane after both changes:

| op | before | after | sqlite |
| --- | --- | --- | --- |
| point_get | 0.062 ms | 0.063 ms | 0.008 ms |
| range_count | 2.151 ms | 2.198 ms | 0.288 ms |
| filter_agg | 0.328 ms | 0.331 ms | 3.241 ms |
| group_by | 0.940 ms | 0.951 ms | 63.830 ms |
| join | 0.778 ms | 0.546 ms | 3.672 ms |
| order_limit | 0.282 ms | 0.177 ms | 0.018 ms |
| bulk insert | 29,235 rows/s | 29,861 rows/s | 426,313 rows/s |

Digests are unchanged on every op. The remaining gaps on this lane are not
parsing: a parameterized single-row insert is 17.9 us, of which about 3 us is
the store's zero-vector path, 3 us a payload deep copy, and 5 us the five
per-column coercions; a point read is 55 us of generic select machinery
(`_select_impl` self time, adapter resolution, projection rebuild per query).
Both want their own task and their own before/after.

## What changed

- `mycelium_ext/adapters/sql/parser.py`: `literal_shape()`, `walk_literals()`,
  `rebind_literals()`, `_shape_fields()`.
- `mycelium_ext/adapters/sql/executor.py`: `_shape_cache`, the shape path in
  `_parse_cached()`, `_shape_matches()`, and shape-keyed `_select_shape()` and
  `_insert_plan()`.
- `mycelium_ext/adapters/sql/planner.py`: `range_pushdown_allowed()` builds the
  payload index for its kind check, after the ordered-comparison test.
- `experiments/sql_statement_shape.py`: literal vs parameterized, mycelium vs
  `sqlite3`, including the cold first filtered count.
- Tests: `tests/test_sql_statement_shape.py` (18), `tests/test_sql_planner.py`
  (13, three reworked for the new contract),
  `tests/test_rd_p2_sql_bounds.py` (the parse-cache contract test now clears and
  asserts the shape cache too).

## Gates

- Full Python suite: 3,657 passed, 18 skipped (before the last planner test was
  added); the SQL, planner, corpus, payload-index, and statement-shape suites
  pass after it.
- Corpora: PostgreSQL 90/90, MySQL 90/90, SQLite 59/59; shared conformance 15/15.
- Receipt: `labs/data/sql_statement_shape_t340.json`.
