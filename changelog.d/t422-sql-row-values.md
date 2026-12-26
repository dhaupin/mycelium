### Added

- PostgreSQL row values. `ROW(a, b)` and `(a, b)` build a transient row value, `(expr).f1` reads a field, comparison is lexicographic with SQL null semantics, `IN` accepts rows, and `::text` renders record text such as `(1,a)`.

### Fixed

- A row value can no longer reach storage. The insert key, typed column, payload column, and update paths each let one through, so a row could be persisted as its record text; all now fail with `42804`.
