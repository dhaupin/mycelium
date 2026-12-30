### Added
- SQL `to_json`/`to_jsonb` render one value as JSON text (a scalar, `NULL`, an array, a `ROW(...)` value, a column, or a table alias) on the PostgreSQL dialect; MySQL and SQLite answer `42883`.
- SQLite `json_group_array` and `json_group_object` aggregate values into a JSON array or object with `DISTINCT`, `FILTER`, aggregate `ORDER BY`, and `GROUP BY`; the array form also works as a window aggregate. PostgreSQL and MySQL answer `42883`.
- `ROWS FROM (f(...), g(...))` accepts a duplicate function name when the alias column list renames the columns; an unaliased duplicate still raises `42702`. Corpora: PostgreSQL 123/123, MySQL 107/107, SQLite 70/70.
