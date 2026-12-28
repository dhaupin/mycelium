### Fixed

- `ORDER BY` written as a position now resolves against a `VALUES` list's generated columns, on the list itself and on a set operation whose leftmost operand is a `VALUES` list. `VALUES (1), (2) ORDER BY 1 DESC` answers `2, 1` where it raised `42P10`; a position past the row width still raises `42P10`.
- MySQL names a `VALUES` list's generated columns `column_0`, `column_1`, and so on, matching MySQL 8.0.19+, where earlier releases of this engine started at `column_1`.
