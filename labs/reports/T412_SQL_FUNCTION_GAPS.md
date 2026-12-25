# T412-SQL-9W1PE: fill the named function gaps

## Where this list came from

T407 named 19 MySQL and 16 PostgreSQL client functions that were absent. This
task fills the ones that need no grammar work, and records the rest with the
reason they wait.

## Implemented

MySQL, 15 names:

| function | note |
| --- | --- |
| `STR_TO_DATE(text, pattern)` | the reverse of `DATE_FORMAT`; an unparseable value is `NULL`, an unknown specifier is `22007` |
| `TIMESTAMPDIFF(unit, a, b)` | complete units, so Jan 15 to Mar 14 is one month; the unit is a bare keyword, which the parser now accepts in this position |
| `UNIX_TIMESTAMP([ts])` / `FROM_UNIXTIME(n[, fmt])` | epoch seconds both ways; the second argument formats through `DATE_FORMAT` |
| `SUBSTRING_INDEX`, `FIND_IN_SET`, `ISNULL`, `TRUNCATE`, `BIN`, `CONV`, `BIT_LENGTH` | plain string and number helpers, `NULL` in `NULL` out |
| `DAYOFWEEK`, `DAYOFYEAR`, `LAST_DAY` | Sunday is 1, as MySQL counts it |

PostgreSQL, 5 names plus a fix:

| function | note |
| --- | --- |
| `TO_CHAR(stamp, pattern)` | documented pattern subset, `FM` fill mode, `"quoted"` literals, `MS`/`US`/`Q`/`CC`/`D` computed directly |
| `TO_TIMESTAMP` | numeric argument is epoch seconds, text is parsed as a temporal |
| `PG_TYPEOF` | documented type-name mapping |
| `GEN_RANDOM_UUID` | `uuid4` |
| `CLOCK_TIMESTAMP` | the current UTC timestamp |
| `JSONB_EXTRACT_PATH` / `_TEXT` | the `_text` variants now return text, as PostgreSQL does, which also fixes the pre-existing `json_extract_path_text` |

## Structure

The helpers live in `mysql.py` and `postgres.py` next to the adapter that owns
the dialect, and the executor keeps thin branches. Moving `DATE_FORMAT` there
deleted the duplicate token table the T407 patch had added to the executor, so
the token set now exists once. The executor's `dialect.name` count stays at 33:
capability is expressed by the allowlist, not by asking which dialect is running.

## What still waits, and why

| name | blocked by |
| --- | --- |
| `DATE_ADD`, `DATE_SUB` | `INTERVAL n DAY` needs grammar; the function call alone cannot express it |
| `JSON_SET`, `JSON_REMOVE`, `JSON_KEYS` | the JSON path setter/remover is a separate helper, not a formatting rule |
| `TO_DATE`, `AGE` | parsing and interval formatting are a different job from `TO_CHAR` |
| `STRING_TO_ARRAY`, `ARRAY_LENGTH`, `ARRAY_AGG`, `ARRAY_TO_JSON`, `ROW_TO_JSON`, `GENERATE_SERIES`, `POSITION` | arrays and set-returning functions are a type-system change |

## Gates

Corpora: PostgreSQL 94/94, MySQL 95/95 (from 93), SQLite 60/60. Shared
conformance 15/15 on each dialect. `tests/test_sql_function_coverage.py` is 16
tests and its `DOCUMENTED_MISSING` sets shrank to 5 MySQL and 9 PostgreSQL
names. Full suite 4151 passed, 79 skipped; docs 457 files, 0 missing; docs style
passes.
