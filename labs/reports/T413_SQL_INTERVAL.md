# T413-SQL-5411P (SL6): MySQL INTERVAL arithmetic

## Why this came next

T412 left `DATE_ADD`/`DATE_SUB` unbuilt because the function call alone cannot
express them: MySQL writes the step as `INTERVAL 1 MONTH`, a grammar form rather
than an argument. It is also the most common remaining MySQL idiom, so it was
the highest-value of the four recorded gaps.

## Grammar

The parser recognises `INTERVAL <expr> <unit>` only inside
`DATE_ADD`/`DATE_SUB`/`ADDDATE`/`SUBDATE`, flattening it to a unit literal
argument. Anywhere else it raises a syntax error that names those functions,
which is what MySQL does with `SELECT INTERVAL 1 DAY` and keeps a half-built
interval value from reaching the projection.

`ADDDATE(d, 7)` and `SUBDATE(d, 7)` take a day count, matching MySQL's
two-argument aliases; the three-argument forms take an interval like
`DATE_ADD`.

## Semantics

| rule | example |
| --- | --- |
| every unit from `SECOND` to `YEAR` | `+ INTERVAL 90 MINUTE` |
| month steps clamp | `2024-01-31 + 1 MONTH` is `2024-02-29` |
| year steps clamp | `2024-02-29 + 1 YEAR` is `2025-02-28` |
| date in, date out | `'2026-01-01' + 1 DAY` is `2026-01-02`, not a timestamp |
| null in, null out | `DATE_ADD(NULL, INTERVAL 1 DAY)` |
| unknown unit | `42000` |
| wrong dialect | `42883`, because the allowlist decides |

The clamp lives in `_add_months` in `mysql.py` and uses `calendar.monthrange`,
so February and leap years are handled by the standard library rather than a
hand-rolled table.

## Gates

MySQL corpus 95 -> 96 cases (`mysql-date-arithmetic`). `tests/test_sql_interval.py`
adds 9 tests, including the dialect-rejection and syntax-error paths.
`DOCUMENTED_MISSING` for MySQL is down to the three JSON mutators. PostgreSQL
and SQLite corpora are unchanged because `INTERVAL` is MySQL-only here;
PostgreSQL's `interval '1 day'` literal form is still absent and stays recorded
as a non-goal of this slice.
