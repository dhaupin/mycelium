### Changed

- Read ordered pages directly from the payload-index base list plus pending deltas, so the first ordered read after bulk updates no longer rebuilds the full sorted list while writes stay deferred (T455-PERF-77FYF).
