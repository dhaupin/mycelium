# T398-SQL-KRMX1: a text key literal follows each dialect's own rule

T397 converted a text operand to the key's numeric class, but gated the step on
the SQLite dialect because the other rules were unmeasured. Measuring them
through `Engine(dialect=...)` on the same table shows three different answers,
so the gate has to go: the step now calls `adapter.cast_value`, which is the
adapter's own literal coercion.

| statement | sqlite3 | PostgreSQL | MySQL | before (all) | after |
| --- | --- | --- | --- | --- | --- |
| `id = '2'` | row 2 | row 2 | row 2 | row 2 | unchanged |
| `id = '2.0'` | row 2 | `22P02` | row 2 | row 2 | per dialect |
| `id = 'abc'` | none | `22P02` | none | none | per dialect |
| `id = ' 2 '` | row 2 | row 2 | row 2 | row 2 | unchanged |

`sqlite` keeps `apply_sqlite_affinity` semantics through its `cast_value`,
`postgres` rejects a literal that is not an integer with `22P02`, and `mysql`
coerces the text to a number. The error surfaces from the key shortcut and the
statement fails, which is what PostgreSQL does.

Full suite and dialect corpus are the gate; `tests/test_sql_key_affinity.py`
gains one parametrized case per dialect.
