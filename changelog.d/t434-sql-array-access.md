### Added

- PostgreSQL array element access and slicing: `arr[1]` (1-based, `NULL` outside), `arr[2][1]` for nested arrays, and `arr[1:2]` / `arr[:2]` / `arr[2:]` / `arr[:]` with clamped bounds.
- `x op ANY (array)` and `x op ALL (array)` with `SOME` as an alias, using PostgreSQL's three-valued logic, over array literals, typed array literals, and payload JSON arrays.
- `||` array concatenation on either side (`ARRAY[1] || 2` is `{1,2}`).
- `unnest(a, b)` zips several arrays, padding the shorter ones with `NULL`, and keeps `WITH ORDINALITY`, derived tables, and CTEs working.

### Notes

- `ANY` over a subquery is rejected and recorded as a `later` item in the PostgreSQL unsupported manifest; array lower-bound metadata is recorded as `never`.
