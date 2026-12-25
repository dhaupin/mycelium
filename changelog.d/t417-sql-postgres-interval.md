### Added

- PostgreSQL `INTERVAL` literals: `INTERVAL '1 day'`, the qualifier form `INTERVAL '2' DAY`, the year-month form `'1-2'`, multi-unit text (`'2 hours 30 minutes'`), negative values, and fractional units that carry into time (`'1.25 days'` is `1 day 06:00:00`).
- `date`/`timestamp` `+`/`-` interval arithmetic, and `interval ± interval`. Month steps clamp through `calendar.monthrange`, a date-only operand stays a date unless the result carries a time, and `interval * n` is refused with `42883`.

### Changed

- The `INTERVAL` unit vocabulary lives in `dialect.INTERVAL_UNITS`, so the parser only consumes a real unit word and a following `AS` or `FROM` is never mistaken for a qualifier.
