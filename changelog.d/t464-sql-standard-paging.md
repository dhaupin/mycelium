### Added

- PostgreSQL standard paging: `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`, and `OFFSET` before `LIMIT`, so the statements JDBC and ORM dialects emit now parse. `OFFSET` keeps working without the `ROW`/`ROWS` unit, `FETCH` without a count means one row, and the paging clauses apply to plain selects, `VALUES` lists, set operations, grouped queries, subqueries, and vector ordering alike. MySQL's `LIMIT offset, count` is unchanged.

### Changed

- MySQL and SQLite reject `LIMIT ALL` and `FETCH` with `42601` (`Dialect.limit_all` and `Dialect.fetch_clause`), and keep the plain `LIMIT`/`OFFSET` forms. `FETCH ... WITH TIES` answers `0A000` in every dialect: the tie extension needs the last returned row's sort key, which the set-operation, `DISTINCT`, and vector plans do not carry. The words `FETCH`, `FIRST`, `NEXT`, `ONLY`, and `TIES` are not reserved, so they remain usable as identifiers and aliases.
