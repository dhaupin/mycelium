# T397-SQL-19473: a real-literal text operand reaches an integer key

T396 gave the comparison the column's affinity, so the predicate path already
answered `WHERE id = '2.0'` with row 2. The point-read shortcut did not: it read
the operand as text, built the storage key `t\x1f2.0`, found nothing, and
returned an empty result without ever running the predicate. The write path took
the same shortcut, so `UPDATE items SET name = 'z' WHERE id = '2.0'` reported
`UPDATE 0`.

`_key_text_value()` now gives a text operand the numeric class its key column
declares, using the same `apply_sqlite_affinity` the predicate uses, before the
storage key is built. A text operand that the affinity leaves as text keeps its
own text, and a value the affinity widens to a bool or float declines the
shortcut so the general path decides.

| statement | sqlite3 | before | after |
| --- | --- | --- | --- |
| `WHERE id = '2.0'` | `(2,)` | `()` | `(2,)` |
| `WHERE id = ' 2 '` | `(2,)` | `()` | `(2,)` |
| `WHERE id = 2.0` | `(2,)` | `(2,)` | `(2,)` |
| `WHERE id = 'abc'` | `()` | `()` | `()` |
| `UPDATE ... WHERE id = '2.0'` | `UPDATE 1` | `UPDATE 0` | `UPDATE 1` |

`tests/test_sql_key_affinity.py` covers the four statements and the write path.
Full suite: 4109 passed, 79 skipped.

Left open: the coercion is gated on the SQLite dialect. PostgreSQL should reject
`id = '2.0'` with `22P02` and MySQL should coerce it to a number with a warning;
neither rule is measured yet because `sql.embedded` pins the SQLite adapter.
