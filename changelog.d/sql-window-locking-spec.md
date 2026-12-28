### Fixed

- Named `WINDOW` definitions can now build on an earlier window name, inheriting its partition and adding `ORDER BY` or a frame when the base lacks them; unknown, forward, and self names fail with `42P20`.
- MySQL now rejects the PostgreSQL-only `FOR NO KEY UPDATE` and `FOR KEY SHARE` locking strengths with `42601`, matching the documented dialect matrix.
