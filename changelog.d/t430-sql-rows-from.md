### Added

- PostgreSQL `ROWS FROM (f(...), g(...))`: the functions are zipped row by row and a shorter one is padded with `NULL`. `AS (a, b)` labels and `WITH ORDINALITY` are supported. Two functions of one name raise `42702` (label them), which is stricter than PostgreSQL's positional disambiguation because a row is read by name here.
