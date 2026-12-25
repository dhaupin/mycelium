### Added

- `GREATEST` and `LEAST` are evaluated per dialect: PostgreSQL ignores null arguments and returns null only when every argument is null, MySQL propagates a null from any argument, and SQLite rejects both names as it has no such function. The PostgreSQL and MySQL corpora cover both rules and SQLite covers the rejection.
