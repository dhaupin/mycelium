### Added

- PostgreSQL arrays: `ARRAY[...]` literals (the lexer now emits `[` and `]`), `STRING_TO_ARRAY` (including the NULL-string form), `ARRAY_LENGTH`, and `ARRAY_TO_JSON`.
- PostgreSQL `ARRAY_AGG` joins the aggregate path with `DISTINCT`, `ORDER BY`, and `FILTER`; unlike the other aggregates it keeps NULL elements, as PostgreSQL does.
- PostgreSQL `POSITION(x IN y)` through the grammar, lowered to the existing `strpos`; a plain `position('a')` call is a syntax error rather than a missing function, and the coverage test records that distinction in `SYNTAX_ONLY`.
- PostgreSQL `TO_DATE` (inverse of the documented `TO_CHAR` subset, including `Mon`/`MONTH`, `HH12`/`AM`, and quoted literals) and `AGE` with PostgreSQL's `1 year 2 mons 14 days` interval text.
