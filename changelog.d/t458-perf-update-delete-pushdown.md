### Changed

- Push exact SQL payload filters into non-point UPDATE and DELETE candidate scans, using selective payload-index key sets so equality, OR, and range writes skip full-table row scans while the compiled predicate still guards every row (T458-PERF-FB6D3).
