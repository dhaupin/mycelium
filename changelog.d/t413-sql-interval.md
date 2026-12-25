### Added

- MySQL date arithmetic: `DATE_ADD`/`DATE_SUB` with `INTERVAL <expr> <unit>` (`SECOND` through `YEAR`), plus the two-argument `ADDDATE`/`SUBDATE` day forms. Month, quarter, and year steps clamp to the end of the month, so `2024-01-31 + INTERVAL 1 MONTH` is `2024-02-29`, and a date-only argument stays a date.
- `INTERVAL` outside those calls is a syntax error naming the supported functions, and an unknown unit is `42000`.
