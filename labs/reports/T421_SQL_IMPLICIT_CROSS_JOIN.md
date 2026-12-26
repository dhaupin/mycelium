# T421-SQL (SL9a): implicit cross join and the missing JSON table functions

## What the slice was supposed to be

The SL9 PRD called this "the comma join with a table function" and listed it as
mechanical. It was mechanical, but it was not small: **`FROM a, b` had never
parsed in `SELECT`**. Every comma in a `FROM` list was `42601`, so the most
common way to write a cross join in SQL was unavailable, with or without a
function involved.

## The fix

`parse_select` took one `parse_from_item()` and never consumed a comma.
`UPDATE ... FROM` and `DELETE ... USING` already had the right loop, so
`parse_select` now does the same: collect items, fold them left into
`Join(..., "cross")`. Four lines, shared grammar, so all three dialects gain it.

One bug on the way: naming the local `items` shadowed the select list, and a
comma-joined query then projected the `FROM` items instead of the columns. The
test for `SELECT a.id, b.id FROM authors a, authors b` caught it immediately;
the local is now `from_items`.

`json_each`, `json_each_text`, and `json_object_keys` were three alias entries
away from the existing `jsonb_` branches, which already handled `key`/`value`
pairs and text coercion.

## What the probe found that the PRD got wrong

Writing the PRD, I filled the "what already exists" table by probing every row
except two, which I inferred: LATERAL, and the comma join. Both inferences were
wrong, in opposite directions.

- `LATERAL` is **supported**, not a non-goal. `JOIN LATERAL (SELECT ...) s` and
  `LATERAL` table functions already worked; the comma forms work now too.
- The comma join was broken for tables, not just for functions.

The PRD now records both corrections in place, and D6 is rewritten: the real
divergence is that a PostgreSQL table function is always evaluated per outer
row, so `FROM t, f(t.n)` succeeds where PostgreSQL demands the keyword. That is
a superset. It is documented in `docs/SQL.md` and tracked as a follow-up, not
silently accepted.

Lesson for the next slice: in a section headed "measured", infer nothing.

## Gates

PostgreSQL corpus 97 -> 98 (`postgres-implicit-cross-join`). MySQL 97, SQLite
60, shared conformance 15/15. `tests/test_sql_table_functions.py` grows from 6
to 14 tests: cross joins between tables, three-item chains, joins with a table
function, `ORDER BY`/`LIMIT`, the `54000` generator cap through a cross join,
the three JSON spellings, and MySQL/SQLite keeping the shared grammar while
table functions stay PostgreSQL-only.
