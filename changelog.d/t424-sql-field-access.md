### Added

- `(expr).field` reads a field of any row value, not only a row constructor: `(d).id` reads the primary key of a table row, including aliases, CTEs, and derived tables, and the result column takes the field name.
- A scalar operand raises `42809` with PostgreSQL's wording instead of `42804`.
