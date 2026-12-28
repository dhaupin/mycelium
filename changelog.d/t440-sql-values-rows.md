### Added

- `VALUES (1, 'a'), (2, 'b')` is a query: it answers its rows directly, names the columns by dialect (`column1`/`column2` in PostgreSQL and SQLite, `column_0`/`column_1` in MySQL), and accepts `ORDER BY`, `LIMIT`, `OFFSET`, and set operations. MySQL spells each row `ROW(...)`, and a bare `(1, 'a')` there is `42601`.
- `FROM (VALUES ...) AS t(a, b)` is a table source, so a `VALUES` list works with `WHERE`, `JOIN`, a CTE body, and `INSERT ... SELECT`. Without the alias column list the generated names stand. Rows of different widths and an empty row are `42601`, and more alias columns than values is `42P10`. `EXPLAIN` reports `strategy: "values"`.

### Changed

- `Dialect` carries `values_rows` and `values_columns`, so the row spelling and the generated column names are table data rather than executor branches; the parser dialect-site census stays at 48.
