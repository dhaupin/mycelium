# T432-SQL (`generate_series` over calendar values)

The last shape where a calendar query written for PostgreSQL failed here: a
series over `date`/`timestamp` with an `INTERVAL` step.

## The change

`_generate_series_temporal` runs when any argument is an `Interval` or parses as
a temporal value, so `now()`, `date '...'`, `timestamp '...'`, and timestamp
arithmetic all reach it. It walks `start` with `shift_temporal`, so month steps
clamp month ends exactly like `date + interval` already did, and it stops by
comparison in the direction the step points:

| query | result |
| --- | --- |
| `(timestamp '2024-01-01', timestamp '2024-01-05', '1 day')` | five days, inclusive |
| `(timestamp '2024-01-31', timestamp '2024-05-31', '1 month')` | `01-31`, `02-29`, `03-29`, `04-29`, `05-29` |
| `(date '2024-01-01', date '2024-01-08', '1 week')` | `01-01`, `01-08` |
| `(timestamp '2024-01-05', timestamp '2024-01-01', '-1 day')` | five days, descending |
| `(timestamp '2024-03-10', timestamp '2024-03-07', '1 day')` | zero rows |
| `(timestamp '2024-01-01', timestamp '2024-01-02', '0 second')` | `22023 step size cannot equal zero` |
| `(timestamp, timestamp)` with no step | `42883` |
| `NULL` start or stop | zero rows |

A `date` step renders as a midnight timestamp, which is what PostgreSQL returns.
There is no zone model, so `timestamptz` renders as a naive timestamp and the
column keeps the text OID every other temporal value uses. The 1,000,000-row
cap and `LIMIT` pushdown apply unchanged, and the series works in a `FROM`
item, `WITH ORDINALITY`, `ROWS FROM`, a derived table, and a CTE.

## Two latent bugs the work exposed

Both were found by probing, not by reading:

1. **A negative step ran away.** `shift_temporal(current, step, sign)` was called
   with a sign derived from the loop direction, so `interval '-1 day'` was
   negated twice and walked *forwards* into the 1,000,000-row cap. The interval
   already carries its direction; the loop comparison is the only thing that
   needs it.
2. **A signed interval component parsed as year-month.** `interval '1 day -2
   hours'` matched the `1-2` year-month branch (`token.replace("-", "").isdigit()`
   is true for `-24`) and then failed on `int("")`. The branch now requires both
   parts to be digits.

That second fix made the formatting bug visible: `Interval` printed
`-1 day 02:00:00` for the value `22:00:00`, because it took the absolute value of
each component and prefixed one sign. `_justify_days` now normalizes days and
time to one sign with the time under a day at construction, which is what
PostgreSQL does at input: `'1 day -2 hours'` is `22:00:00`, `'1 day -24 hours'`
is `00:00:00`, `'26 hours'` is `1 day 02:00:00`, and `'-2 hours'` is
`-02:00:00`. Arithmetic is value-preserving: `shift_temporal` moves by
`days * 86400 + seconds` either way.

## Gates

PostgreSQL corpus 106/106 (`postgres-generate-series-calendar`);
`tests/test_sql_table_functions.py` is 47 tests. Interval, date arithmetic,
MySQL/MySQL-wire, SQLite, and shared conformance suites unchanged and green.
