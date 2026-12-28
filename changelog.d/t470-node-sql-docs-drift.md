### Added

- Node/JS API drift tests in `tests/test_node_api_docs.py` compare package exports, method names, constructor options, and README/docs examples with the real `mycelium-db` modules and run the documented snapshot append options. Deliberate break: renaming `searchBatch` and `compact_records` failed the checks; restored.
- SQL support drift tests in `tests/test_sql_docs.py` compare documented scalar and JSON functions with dialect allowlists and the engine, exercise documented operators and clauses across PostgreSQL, MySQL, and SQLite, and probe the unsupported markers.

### Changed

- MySQL now rejects grouping sets, `ROLLUP`, `CUBE`, and `GROUPING()` with `42601` (PostgreSQL-only); corrected `docs/SQL.md` to limit aggregate `FILTER` to PostgreSQL and SQLite, clarify locking forms and error codes, and updated the MySQL unsupported marker.
- Fixed Node doc drift: package README `snapshot.append`, API docs `search()`, FINDINGS, and adapter append receiver.
- Merged duplicated docs text to one home with links: install quickstart to README, docs intro to README, Node codec rewrite sentence to CLI, publish steps to COMMUNITY, T52 status to VOTES, manifest validation rules to EXTENSIONS, and vector fanout to VECTOR_SHARDS.
- Trimmed the next five longest docs pages: `docs/SRV.md` 206 -> 182, `docs/SHARDING.md` 206 -> 186, `docs/BENCHMARK.md` 205 -> 185, `docs/BROWSER_COMPUTE.md` 201 -> 182, and `docs/AUDIT.md` 201 -> 185; updated their coverage ledger rows.
