### Added

- PostgreSQL target-list set-returning functions: `SELECT generate_series(1, 3)` and the same family (including `unnest`) expand one input row into several output rows, expand in lockstep with `NULL` padding, honour `LIMIT`/`OFFSET` on expanded rows, and deduplicate under `DISTINCT`.
- `Dialect.select_srf` records the capability, so the executor's dialect-site ratchet does not grow.

### Fixed

- `generate_series` clamps to the rows still wanted when the projection has a limit, so `LIMIT 5` over a million-element series costs five elements instead of a million.
