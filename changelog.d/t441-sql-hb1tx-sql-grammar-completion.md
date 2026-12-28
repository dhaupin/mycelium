### Added

- Named windows: `WINDOW name AS (spec) [, ...]` defines a window that `OVER name` reuses, and a definition can build on another name (`w AS (base PARTITION BY ...)`). An unknown name is `42P20`, a duplicate name is `42710`, and an unused definition is accepted, as PostgreSQL accepts it. Works in every dialect that has window functions.
- Grouping sets: `GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP (a, b)`, and `CUBE (a, b)` expand to one grouped pass per set, with `NULL` standing in for a column outside the current set and `GROUPING(column)` answering 1 for those rows. PostgreSQL only; MySQL keeps `WITH ROLLUP`, and both MySQL and SQLite reject the forms with `42601` and record it in `unsupported.json`.
- `CREATE TEMPORARY TABLE` / `CREATE TEMP TABLE`, with `DROP [TEMPORARY] TABLE`. A temporary table is a normal table for the session: it reads, writes, and shows up in the catalog, is never written to `<database>.schema.json`, and closing the session deletes its rows and its entry, so a reopen does not see it. `DROP TEMPORARY TABLE` is the MySQL spelling.
- `VALUES` as an expression: `SELECT (VALUES (1))` is a scalar subquery over a `VALUES` list, and `(a, b) IN (VALUES (1, 2))` compares whole rows. More than one row in the scalar form is `21000`, a width mismatch is `42601`, a `NULL` member keeps SQL null semantics, and an empty list answers false. MySQL spells both with `ROW(...)`.

### Changed

- `SELECT ... FOR UPDATE`, `FOR NO KEY UPDATE`, `FOR SHARE`, and `FOR KEY SHARE` parse and are accepted after `ORDER BY`/`LIMIT`, with `NOWAIT`, `SKIP LOCKED`, and PostgreSQL `OF table`. The engine keeps one writer per path and has no row locks, so the clause is accepted and locks nothing. SQLite and set operations reject it with `42601`.
- `DEFAULT` inside `INSERT ... VALUES` and `UPDATE ... SET` is covered by tests and by all three corpora. It already resolved through the column default; the coverage pins it.
