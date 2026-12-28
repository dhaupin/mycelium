# T465-SQL-9F19F: PostgreSQL ordered-set aggregates

Task: T465-SQL-9F19F. Branch `sql/within-group-t465`. Base `staging`.

## What changed

`percentile_cont`, `percentile_disc`, and `mode` take their input through
`WITHIN GROUP (ORDER BY ...)`. Before this change the clause did not parse
(`SQLSyntaxError: expected ), found BY`), so the p50/p95 and
most-frequent-value queries that dashboards send could not run at all.

- `Dialect.within_group` is the gate. PostgreSQL sets it; MySQL and SQLite keep
  the default and answer `42601` for the shape.
- `Function.within_group` carries the order items. The parser reads
  `aggregate(args) WITHIN GROUP (ORDER BY ...) [FILTER (WHERE ...)]` before the
  `FILTER` clause, and `parse_order_items()` keeps its own `ORDER`/`BY`
  handling.
- `_ordered_set_aggregate()` evaluates the ordering expression once per row,
  drops nulls, sorts with the existing null ordering, and then applies the
  percentile or mode rule. `percentile_cont` interpolates between neighbours
  and returns a float; `percentile_disc` returns the `ceil(p * n)`-th input
  value; `mode` returns the most frequent value and the first one in sort order
  on a tie.
- A direct argument may be a scalar fraction or an array of fractions. A null
  fraction, an empty group, and an all-null input answer null.
- `_validate_within_group()` runs in `_select_impl` before plan selection. The
  grouped and counted fast paths never reach `_aggregate`, so without this check
  `SELECT count(*) WITHIN GROUP (ORDER BY price)` would have answered a number.
  It also rejects the reverse mistake: an ordered-set name without the clause.
- The window path rejects an ordered-set aggregate with `0A000`; a window frame
  is not evaluated here.

## Error codes

| shape | code |
| --- | --- |
| ordered-set aggregate without `WITHIN GROUP` | `42883` |
| `WITHIN GROUP` on another aggregate | `42809` |
| column reference in the direct argument | `42803` |
| `DISTINCT` with `WITHIN GROUP` | `0A000` |
| more than one ordering expression | `42883` |
| fraction outside `[0, 1]` | `22003` |
| non-numeric fraction or `percentile_cont` over text | `42883` |
| `OVER (...)` on an ordered-set aggregate | `0A000` |
| MySQL and SQLite | `42601` |

## Evidence

- `tests/test_sql_within_group.py`: 11 tests over interpolation, boundaries,
  discrete picks, mode ties, nulls, `DESC`, `FILTER`, `GROUP BY`, `HAVING`,
  parameters, every error code, and both non-PostgreSQL dialects.
- Corpora: PostgreSQL 121/121, MySQL 107/107, SQLite 69/69; shared conformance
  15/15. New cases are `postgres-within-group`, `mysql-within-group`, and
  `sqlite-within-group`.
- Manifests: PostgreSQL records `within-group-window`,
  `within-group-distinct`, `percentile-non-numeric`, and
  `hypothetical-set-aggregates` as `later`; MySQL and SQLite record
  `within-group` as `never`.
- `tests/test_sql_dialect_census.py`: the parser dialect-site budget moves from
  51 to 52; the new site is the rejection message for the two closed lanes.
- SQL subset (`pytest -k sql`): 2678 passed, 10 skipped, 2178 deselected.

## Not done

- Hypothetical-set aggregates (`rank`, `dense_rank`, `percent_rank`,
  `cume_dist` in `WITHIN GROUP` form) are recorded as `later`.
- Ordered-set aggregates over a window frame are `0A000`.
- `percentile_cont` over `interval` input is `42883`; PostgreSQL accepts it.
