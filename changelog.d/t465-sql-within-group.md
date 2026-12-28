### Added

- PostgreSQL ordered-set aggregates: `percentile_cont(fraction)`, `percentile_disc(fraction)`, and `mode()` with `WITHIN GROUP (ORDER BY expr [ASC|DESC] [NULLS FIRST|NULLS LAST])`, so the p50/p95 and most-frequent-value queries monitoring dashboards emit now run. `percentile_cont` interpolates between neighbouring values, `percentile_disc` returns an input value, and `mode` returns the most frequent value. Null inputs are ignored, an empty group or null fraction answers null, and an array fraction such as `percentile_cont(ARRAY[0.5, 0.9])` answers one value per element. Aggregate `FILTER`, `GROUP BY`, and `HAVING` apply.

### Changed

- MySQL and SQLite reject `WITHIN GROUP` with `42601` (`Dialect.within_group`). In PostgreSQL, `WITHIN GROUP` on any other aggregate raises `42809`, the three aggregates without the clause raise `42883`, a column in the direct argument raises `42803`, `DISTINCT` raises `0A000`, more than one ordering expression raises `42883`, a fraction outside `[0, 1]` raises `22003`, and a window frame (`OVER`) raises `0A000`. A statement-level check runs before plan selection, so the aggregate fast paths cannot answer a `WITHIN GROUP` query without the ordered input.
