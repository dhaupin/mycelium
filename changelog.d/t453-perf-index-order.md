### Changed

- Defer and coalesce payload-index ordered-view updates for bulk write batches, materializing one merged sorted replacement when an ordered read needs it (T453-PERF-X9GND).
