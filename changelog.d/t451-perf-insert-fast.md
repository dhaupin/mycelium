### Changed

- Speed up the SQL INSERT fast path with SQLite affinity coercer passthrough for exact scalar types, precomputed plan fields, and a per-target single-row plan cache (T451-PERF-S5FCQ).
