### Changed

- Serve small-limit transaction scan pages from the cached ordered key list or bounded selection over exact candidates instead of copying and sorting every key, while preserving cursors, prefixes, reverse order, staged overlay, and exact fallback semantics (T461-PERF-4CAAA).
