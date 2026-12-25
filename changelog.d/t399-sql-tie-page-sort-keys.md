### Changed

- An ordered page no longer decorates every key of a tie run on every execution. The payload index keeps one precomputed tie sort key per ordered entry, dropped whenever the index mutates, so `ORDER BY qty DESC, id ASC LIMIT 10` on a low-cardinality column falls from 4.47 ms to 2.36 ms (1.89x) with identical rows; a unique ordering key and a limit larger than the run improve too (1.07x and 1.20x), so nothing regresses.
