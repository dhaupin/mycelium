# T396-SQL-ND2DC: an unqualified key column keeps its declared affinity

## What was wrong

Every `MyceliumDB` carries an implicit `documents` table whose columns have no
declared type, so its `id` maps to TEXT affinity. The executor's affinity cache
keys columns by bare name across the whole catalog and drops a name when two
tables disagree, so `items.id` (INTEGER) versus `documents.id` (TEXT) marked
`id` ambiguous and `_column_affinity("id")` returned `None`.

With no affinity on either side, `sqlite_compare` compares by storage class, and
a number never equals text. `WHERE id = '2'` on an INTEGER primary key therefore
returned no rows, while SQLite applies the column's numeric affinity to the text
operand and returns row 2. The write path inherited the same hole, so
`UPDATE items SET name = 'z' WHERE id = '2'` reported `UPDATE 0`.

The bug was invisible for payload columns because only a declared-table
collision makes them ambiguous, and it never showed up for `id = 2` because both
sides were already numbers.

## What changed

`_build_affinity_cache()` now records whether an affinity came from a declared
type. A declared claim wins over an implicit one; two claims of equal weight that
disagree still leave the bare name ambiguous, which is what an unqualified
reference across two declared tables means. Qualified keys (`items.id`) were
never ambiguous and are unchanged.

## Agreement

Checked against the stdlib `sqlite3` module on the same schema:

| statement | sqlite3 | before | after |
| --- | --- | --- | --- |
| `WHERE id = '2'` | `(2,)` | `()` | `(2,)` |
| `WHERE id IN ('10')` | `(10,)` | `()` | `(10,)` |
| `WHERE id > '1'` | `(2,), (10,)` | `()` | `(2,), (10,)` |
| `WHERE id = 'abc'` | `()` | `()` | `()` |
| `UPDATE ... WHERE id = '2'` | `UPDATE 1` | `UPDATE 0` | `UPDATE 1` |
| `WHERE id = 2` | `(2,)` | `(2,)` | `(2,)` |

`tests/test_sql_key_affinity.py` pins the resolved affinity per table, the text
cases above, the write path, the `documents` control, and that two declared
affinities that disagree stay ambiguous.

## Left open

`WHERE id = '2.0'` still returns no rows where SQLite returns row 2: applying
INTEGER affinity to the text `'2.0'` should give the real number `2.0`, and
SQLite then compares INTEGER and REAL numerically. `apply_sqlite_affinity` keeps
`'2.0'` as text, so the case never reaches the numeric comparison. That is a
separate fix in `mycelium_ext/adapters/sql/sqlite/affinity.py`.

The connector used for these probes is `sql.embedded`, which pins the SQLite
adapter; the PostgreSQL and MySQL dialect doors need `Engine(dialect=...)` or a
wire connection to exercise their own literal rules, and were not measured here.
