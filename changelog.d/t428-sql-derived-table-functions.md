### Added

- A table function works in a derived table or CTE `FROM`, so `SELECT (SELECT count(*) FROM generate_series(1, 3))` and a CTE over `json_each` are valid. The result shape comes from a static table-function schema, which is what lets the arguments reference outer rows.
- A derived table may name its columns: `FROM (SELECT 1, 2) s(a, b)`. A mismatch raises `42P10`.
