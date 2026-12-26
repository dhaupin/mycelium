# T426-SQL ((expr).* row expansion)

D3's last gap: `(expr).*` expands a row into columns. It is the same intuition as
T424's `(expr).field`, one level up.

## The change

The parser rewrites the form in the select-item parser, so no executor path sees
a new node:

- `(ROW(1, 'a')).*` becomes two target items, `(ROW(1, 'a')).f1` and `.f2`. The
  fields are statically known, so the expansion is free.
- `(p).*` becomes `p.*` (a `Star` with the alias as qualifier), which every
  projection path already handles. A new `Star.composite` flag records the
  parenthesised origin, so `_star_sources` can answer PostgreSQL's
  `42809 not a composite type` when the name is a scalar column instead of the
  `42P01 missing FROM entry` a bare `a.*` gives.
- `AS` cannot rename an expansion (`42601`), and `(ROW()).*` is rejected.

Nothing else changed: `_projection_items`, `_projection_columns`, `DISTINCT`,
`ORDER BY`, subquery schemas, and `*` mixing all keep their existing code
because the rewrite happens before any of them run.

## Behaviour

| query | result |
| --- | --- |
| `SELECT (ROW(1, 'a')).*` | columns `f1`, `f2`; `(1, 'a')` |
| `SELECT (ROW(1, 2)).f2, (ROW(3, 4)).*` | `(2, 3, 4)`, columns `f2`, `f1`, `f2` |
| `SELECT (pairs).* FROM pairs` | identical to `pairs.*` |
| `SELECT * FROM (SELECT (ROW(1,2)).*) s` | `(1, 2)` |
| `SELECT (title).* FROM documents` | `42809` |
| `SELECT (missing).* FROM pairs` | `42P01` |
| `SELECT (ROW(1,2)).* AS pair` | `42601` |

MySQL and SQLite keep rejecting `(expr).*` at parse time, since the whole
parenthesised indirection form is PostgreSQL-only.

## Gates

PostgreSQL corpus 103/103 (`postgres-row-field-star`); MySQL and SQLite
unchanged. `tests/test_sql_row_values.py` is 29 tests. Full suite green.
