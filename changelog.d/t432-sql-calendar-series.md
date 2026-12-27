### Added

- PostgreSQL `generate_series(start, stop, interval)` over `date`, `timestamp`, and `timestamptz`-style values: month-end clamping, descending steps, `now()` and timestamp arithmetic as arguments, `22023 step size cannot equal zero`, and the existing 1,000,000-row cap. A `date` step renders as a midnight timestamp.

### Fixed

- A negative `generate_series` step was negated twice and walked forwards into the row cap.
- `interval '1 day -2 hours'` was parsed as a year-month token, and `Interval` printed `-1 day 02:00:00` for the value `22:00:00`. Days and time now normalize to one sign at construction, matching PostgreSQL: `'1 day -2 hours'` is `22:00:00`, `'26 hours'` is `1 day 02:00:00`.
