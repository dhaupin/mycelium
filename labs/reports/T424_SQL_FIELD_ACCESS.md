# T424-SQL (row field access on table rows)

## The gap

`labs/PRD_SQL_ROW_VALUES.md` D3 promised that a table row is a row value and
that `(d).t` reads a field. SL9b delivered `(expr).field` for row constructors
only, so the table form did not parse:

```
SELECT (d).a  FROM d   -> 42601 unexpected trailing input: .
SELECT d      FROM d   -> OK, (p1,1)          (SL9c)
```

## The change

The parser accepts field access after a row constructor *or* a column
reference, which is PostgreSQL's `opt_indirection` grammar for the forms this
engine can represent. `(a).f1` on a scalar now answers `42809`
(`column notation .f1 applied to type integer, which is not a composite type`),
and the result column is named after the field instead of `?column?`.

Working forms: `(d).id`, `(p).a` for an alias, `(t).b` over a CTE, and
`(s).b` over a derived table. Errors: unknown field `42703`, scalar operand
`42809`.

## Deliberate divergences

- `(expr).*` is not implemented. It needs static field expansion, and `d.*`
  already covers the table case.
- `(1 + 1).f1` stops at parse time with `42601`; PostgreSQL parses it and
  answers `42809`. Retaining "this primary was parenthesised" would need a new
  AST node for a case nobody writes.

## Gates

`tests/test_sql_row_values.py` is 24 tests. PostgreSQL corpus 100 -> 101
(`postgres-row-field-access`); MySQL and SQLite unchanged, since the syntax is
PostgreSQL only.
