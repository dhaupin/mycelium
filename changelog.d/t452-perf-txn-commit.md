### Changed

- Commit all-put transactions through a staged mapping path with one apply loop, one cache invalidation, one payload-index batch update, and a cached key checker; compact and mixed transactions keep their existing path (T452-PERF-GCFV8).
