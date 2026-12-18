# T233: SQL edge and performance pass

Date: 2026-12-16

## Scope

A differential pass over the PostgreSQL, MySQL, and SQLite adapters for
correctness edges, stability, and scan cost. The live comparison used
PostgreSQL 17.12, MariaDB 11.8.9, and Python's SQLite module against the
Mycelium executor. No dialect surface was removed.

## Fixed differences

| Area | Before | After |
| --- | --- | --- |
| MySQL trailing spaces | `'a ' = 'a'` was false | PAD SPACE comparison folds trailing spaces |
| MySQL accents | `'a' = 'á'` was false | NFD folding removes combining marks |
| MySQL `LIKE` accents | `'Alpha' LIKE 'älpha'` was false | `LIKE` folds case and accents |
| MySQL `LIKE` `ß` | Not distinguished from `ss` in a fold | `LIKE` uses lower, not `casefold`, so `'ß' LIKE 'ss'` stays false |
| MySQL string cast | `CAST('1.5' AS SIGNED)` rounded to 2 | Truncates to 1; numeric input still rounds |
| MySQL cast type | `SIGNED`/`UNSIGNED` rejected | Accepted as integer types |
| PostgreSQL string cast | `CAST('1.5' AS INTEGER)` rounded to 2 | Raises SQLSTATE `22P02`; numeric input still rounds |
| PostgreSQL truth | `WHERE 1` and `TRUE = 1` were accepted | Raise `42804`/`42883` |
| `substr` zero/negative | MySQL and PostgreSQL negative offsets were collapsed to empty | Each engine's offset and length rules |
| `substr` negative length | All dialects raised | PostgreSQL raises; MySQL and SQLite return empty |
| `round` large values | `decimal.InvalidOperation` escaped | Finite huge values round; SQLite ignores negative precision |
| `power` overflow | `OverflowError` escaped | PostgreSQL/SQLite return infinity; MySQL raises `22003` |
| Non-finite `ceil`/`floor` | Python `OverflowError`/`ValueError` escaped | Return the non-finite value |
| JSON depth | `RecursionError` could escape | Invalid/deep JSON becomes null or SQLSTATE `22023` |
| `LIKE` scan | Every pattern used the token matcher | Literal and `%`-only patterns use `str.startswith`/`find` |
| Scan vectors | Every scan read vectors | Vectors are read only when an expression references the column |

## Performance

`python -m experiments.sql_bench --rows 50000 --repeats 3 --out labs/data/sql_bench_t233.json`
on the same sandbox:

| Query | Before (ms) | After best of 3 (ms) |
| --- | ---: | ---: |
| `LIKE 'name1%'` count | ~324 | 255.1 |
| ordered top-10 | ~233 | 180.5 |
| expression count | ~436 | 388.9 |
| range count | ~74 | 70.2 |
| group by tenant | ~80 | 79.1 |
| join count | ~337 | 248.2 |
| equality count (warm index) | ~4.3 | 2.6 |

The before column comes from the same 50k d8 probe before the changes in this
session. The after column is the best of three repeats from
`labs/data/sql_bench_t233.json`, which also stores the medians. The machine is
shared, so treat the numbers as directional. The two changes with a clear
mechanism are the `LIKE` fast path and skipping vector payload reads when no
expression needs the vector.

## Verification

```bash
python -m pytest -q
# 1452 passed, 1 skipped at the T233 commit; 1453 after the PR merge

python -m experiments.sql_conformance
# postgres 15/15, mysql 15/15, sqlite 15/15

python -m experiments.sql_corpus --dialect postgres --no-write
python -m experiments.sql_corpus --dialect mysql --no-write
python -m experiments.sql_corpus --dialect sqlite --no-write
# 87/87, 85/85, 55/55

python -m pytest -q tests/test_mysql_pymysql.py tests/test_sql_pgwire.py tests/test_sqlite_http.py
# 17 passed
```

## Limits

- MySQL folding is Unicode NFD plus case folding. It is not a full ICU
  collation: language-specific weights, Turkish dotless `i`, and contractions
  beyond `ß` are out of scope.
- MySQL `LIKE` deliberately uses lower rather than casefold; MariaDB does not
  expand `ß` to `ss` in `LIKE` even though its comparison collation does.
- PostgreSQL `ILIKE` remains the existing matcher. The live comparison did not
  establish a locale-independent Unicode rule, so this pass did not change it.
- The benchmark is a local executor probe, not a scale claim. It does not
  replace the S0/S1 corpus gates.
