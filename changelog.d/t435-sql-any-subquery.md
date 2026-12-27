### Added

- PostgreSQL `x op ANY (SELECT ...)` and `x op ALL (SELECT ...)`: the subquery runs with the outer row in scope, folds a single column, and shares the `IN (SELECT ...)` column check, so a two-column subquery is `42601` for both forms. `=`/`<>`/`<`/`<=`/`>`/`>=` with `ANY`, `ALL`, and `SOME` are covered, and a correlated form such as `WHERE price = ANY(SELECT price FROM documents WHERE tenant = documents.tenant)` works.

### Fixed

- A quantified comparison over an empty set now decides on the set alone: `NULL = ANY (ARRAY[]::int[])` is `FALSE` and `NULL = ALL (ARRAY[]::int[])` is `TRUE`, matching PostgreSQL and `IN`, instead of returning `NULL` because the scalar was `NULL`.
