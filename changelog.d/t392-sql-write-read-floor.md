### Changed

- The SQL write path commits a put-only transaction as owned `(key, vector, payload)` triples instead of building and re-validating a mapping per row: `bulk_insert` 64.3k to 72.5k rows/s and `bulk_insert_batch` 91.5k to 114k rows/s, every lane digest unchanged.
- An `ORDER BY ... LIMIT` page and a typed primary-key read project straight from the stored payload: `order_limit` 9.9k to 15.3k ops/s and `point_get` 69.1k to 88.4k ops/s. Report: `labs/reports/T392_SQL_WRITE_READ_FLOOR.md`.
