### Changed

- Stop simple single-table filtered `SELECT ... LIMIT` scans after `OFFSET + LIMIT` matching rows when the filter cannot be pushed into the store, preserving key order and exact SQL predicate results (T463-PERF-Y5D3C).
