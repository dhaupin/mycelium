# T417-SQL-6CHQH (SL8, second slice): PostgreSQL INTERVAL

## Added

`INTERVAL '<text>'` with the PostgreSQL renderings, the `INTERVAL '<n>' <unit>`
qualifier form, and `+`/`-` between a temporal and an interval, plus interval to
interval. `'1-2'` is the year-month spelling, `'02:30:00'` is time, and negative
texts work.

## Representation

`Interval` subclasses `str` and carries `months`, `days`, and `seconds` slots.
The text is the PostgreSQL rendering, so `SELECT INTERVAL '1 day'` serializes
without a new output path, while arithmetic reads the attributes instead of
re-parsing text. Months and days are kept apart rather than folded into seconds
because a month is not a fixed length: `2026-01-31 + 1 mon` is `2026-02-28`, and
folding to 30-day seconds would produce `2026-03-03`.

## Bugs the corpus found

The first version treated any identifier after the string as a unit qualifier,
so `INTERVAL '1 day' AS one` swallowed `AS` and then failed to parse `1 day` as
an integer. The vocabulary now lives in `dialect.INTERVAL_UNITS` and the parser
only consumes a token that is really a unit.

Fractional units were truncated: `INTERVAL '1.5 hours'` was `01:00:00`. Hours and
minutes now round through seconds, and `'0.5 weeks'` becomes `3 days 12:00:00`
rather than `84:00:00`, because weeks convert to days before the time part.

A date-only operand keeps the date rendering only when the result carries no
time: `'2026-01-31' + INTERVAL '1 mon'` is `2026-02-28`, but
`'2026-01-31' + INTERVAL '1 mon 12:00:00'` is `2026-02-28 12:00:00`.

## Still absent

| form | blocker |
| --- | --- |
| `interval * n`, `interval / n` | needs a scaling rule; refused with `42883` rather than guessed |
| `timestamp - timestamp` | needs real temporal typing; strings cannot be told from text |
| `DATE '...'` / `TIMESTAMP '...'` literals | typed-literal grammar, the same machinery `::text[]` needs |
| `::text[]` array casts | the cast parser has no `[]` suffix |

## Gates

PostgreSQL corpus 95 -> 96 (`postgres-interval-arithmetic`, six steps).
`tests/test_sql_postgres_interval.py` adds 10 tests, including the MySQL
contrast: MySQL still rejects `INTERVAL '1 day'` and keeps
`DATE_ADD(d, INTERVAL 1 MONTH)`.
