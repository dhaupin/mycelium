### Changed

- Count compound payload filters directly from payload-index postings and ordered slices without materializing candidate key sets, preserving exact fallback behavior for unsupported shapes (T462-PERF-56D3A).
