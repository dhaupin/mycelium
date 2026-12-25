### Changed

- A batch insert skips the affinity ladder when a value already has the column's class, so a 100k-row load makes 1.1 million fewer calls and runs 3.6% faster through the multi-row lane and 2% through row-at-a-time. The write lanes are bound by per-row Python work, not by payload encoding or the WAL, so no frame format changed.
