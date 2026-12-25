### Changed

- Six dialect decisions moved out of executor branches and into `Dialect` fields: `length_counts_bytes`, `greatest_nulls`, `ceil_floor_returns_integer`, `concat_nulls_propagate`, `pipe_operator`, and `pipe_requires_text`. The executor's `dialect.name` branches fall from 40 to 33, and `tests/test_sql_dialect_census.py` makes that count an exact ratchet so a new branch has to be a deliberate, reviewable change.
