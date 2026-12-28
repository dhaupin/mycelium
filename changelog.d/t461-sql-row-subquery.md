### Added

- A multi-column subquery is a row value in the PostgreSQL dialect: `(a, b) = (SELECT x, y ...)`, `SELECT (SELECT 1, 2)`, `IS [NOT] DISTINCT FROM`, and `x op ANY|ALL (SELECT ...)` all compare whole rows, with the scalar-subquery rules kept (one row at most, `21000`; an empty result compares as unknown; a mismatched column count is `42601`). MySQL and SQLite stay scalar-only.

### Fixed

- `ROW(...) IS NULL` is true when every field is null and `IS NOT NULL` is true when every field is non-null, so `ROW(1, NULL)` answers false to both, as PostgreSQL does. Before this release both answered from the row's text form, so `ROW(NULL, NULL) IS NULL` was false.
- `row_to_json` keeps duplicate field names, so `ROW_TO_JSON((SELECT 1, 2))` answers `{"?column?":1,"?column?":2}` instead of collapsing to one key. Arithmetic on a row value is `42883 operator does not exist: record op value` rather than a numeric parse error.
