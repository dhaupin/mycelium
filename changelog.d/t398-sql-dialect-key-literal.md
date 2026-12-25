### Fixed

- A text literal compared with a numeric key now follows the dialect's own rule instead of the SQLite one everywhere: PostgreSQL raises `22P02` for `id = '2.0'` and `id = 'abc'`, MySQL reads `'2.0'` as the number 2, and SQLite keeps its numeric affinity, all through `adapter.cast_value`.
