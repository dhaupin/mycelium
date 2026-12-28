### Fixed

- Hardened HTTP SQL read paths, request parsing, and the MySQL wire binary protocol against concurrency, smuggling, and malformed input.
- Fixed SQL session temporary objects, cross-session plan invalidation, INSERT parameter bounds, row membership and precedence rules, JSON subscripts, ORDER BY handling, row caps, and MySQL temporary-table drops.
- Fixed storage and format edges: sharded vector writes, cache increments, manifest and symlink checks, portable codec selection, colony merge validation, deep JSON handling, and pool ID matching.
- Fixed Node payload-index integer and key handling, snapshot validation before allocation, edge lane validation, task-ID canonicalization, issue-workflow checks, and base-aware delta merging.
