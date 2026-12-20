# T277-SQL-BNCFT: primary-key `IN` lists and literal-heavy statement parsing

## Question

A 1,000-key `WHERE id IN (...)` over a 36,000-row table took 42 seconds, and a
12,000-row `INSERT ... VALUES` spent more than half its time in the parser.
Neither is a rare shape: key-list reads are what an app does after a page of
search results, and bulk `VALUES` is how data gets in.

Three costs were measured on the same 12,000-row table:

| Query | Before |
| --- | ---: |
| `WHERE id IN (1,000 keys)` | 41,993 ms |
| `WHERE grp IN (1,000 values)` (payload index) | 65 ms |
| `WHERE id = 'k'` | 0.31 ms |

The primary key is the storage key, so the payload index cannot serve it, and
`_primary_key_rows()` only understood `key = value`. The scan that remained
evaluated the whole `IN` list for every row: 36,000 x 1,000 comparisons.

## Result

- `_primary_key_rows()` accepts `key IN (<list>)` and reads the named storage
  keys with one `get_many()`, deduplicated and in key order. A list over
  `MAX_IN_KEY_VALUES` (10,000), a `NULL` candidate, or a non-constant value
  falls back to the exact scan. `UPDATE` and `DELETE` get the same path.
- A constant `IN` list is folded once per statement into a closure instead of
  being re-evaluated per row. A same-typed list becomes a `frozenset` lookup;
  mixed types, row-dependent candidates, and adapters that fold text keep the
  per-candidate comparison. `SqlAdapter.plain_compare` (False for MySQL) marks
  adapters whose comparison is not plain equality.
- `_parse_expression()` reads a bare literal followed by `,` or `)` directly.
  A 1,000-row `VALUES` clause no longer runs the full precedence ladder for
  each of its 5,000 literals.
- `_ast_is_immutable()` walks an explicit stack, caches each dataclass's frozen
  flag and field names, and short-circuits scalar leaves. The parse-cache
  safety check no longer costs 12% of a bulk insert.

## Measurements

12,000 rows, 12 statements of 1,000 rows, SQLite dialect, best of 3. The key
list is measured against 36,000 rows (three insert rounds).

| Query | Before | After | Change |
| --- | ---: | ---: | ---: |
| `WHERE id IN (1,000 keys)` | 41,993 ms | 5.863 ms | 7,163x |
| bulk `INSERT`, 12k rows | 860.653 ms | 694.007 ms | 1.24x |
| parse only, same 12 statements | 473.968 ms | 336.662 ms | 1.41x |
| 1,000 single-row inserts | 1,380.206 ms | 1,316.546 ms | 1.05x |

Receipt: `labs/data/sql_bulk_insert_t277.json`.

Reproduce:

```bash
python -m experiments.sql_bulk_insert --rows 12000 --chunk 1000 \
  --out labs/data/sql_bulk_insert_t277.json
```

## What changed

- `_primary_key_rows()` collects the first `=` and the first `IN` conjunct on a
  single-column primary key, prefers `=`, and reads keys with `db.get_many()`.
  Rows are sorted by storage key, which is the order the scan path returns.
- `_is_key_reference()` and `_coerce_key_value()` are shared by both forms; the
  coercion keeps the boolean and text type guards the `=` path already had.
- `_in_scalar()` folds a constant `IN` list once; `plain_compare` on the adapter
  decides whether a set is exact.
- `Parser._bare_literal()` short-circuits a literal that ends an argument list.
- `_ast_is_immutable()` uses a stack and a per-type field cache.

## Correctness

- `tests/test_sql_in_list.py` (31) compares every primary-key list shape against
  the subquery path, which cannot probe: order, duplicates, missing keys,
  parameters, an extra conjunct, the value bound, a `NULL` candidate, `NOT IN`,
  `UPDATE`, `DELETE`, composite primary keys, mixed numeric/string candidates,
  row-dependent candidates, and vector return values. It also pins the literal
  fast path against the full ladder and the stack walk against the recursive
  check.
- MySQL collation `IN` (`tests/test_sql_dialects.py`) and SQLite affinity
  `IN` keep their folding through `plain_compare` and the type guard.
- Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; shared conformance
  15/15 per dialect. Full suite: 1,827 passed, 38 skipped.

## Limits

- `IN` over a composite primary key still scans; only a single-column key is a
  storage key.
- `NOT IN` cannot be probed, because the answer is the complement.
- A list over 10,000 values falls back on purpose; a `get_many` of that size is
  already a large statement.
- The tokenizer is untouched. It is now the largest single parse cost, at about
  40% of the parse-only time.
