### Changed

- Use exact base payload-index candidates and the staged overlay for filtered and paged transaction scans, avoiding a full records dictionary and vector copies for every base row (T459-PERF-3A8K7).
