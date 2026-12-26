### Added

- PostgreSQL `(expr).*` row expansion: `SELECT (ROW(1, 'a')).*` yields columns `f1`/`f2`, and a parenthesised table row expands like `t.*`. A scalar operand raises `42809` and an unknown name `42P01`; `AS` cannot rename an expansion.
