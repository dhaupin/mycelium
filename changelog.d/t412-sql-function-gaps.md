### Added

- MySQL scalar functions: `STR_TO_DATE`, `TIMESTAMPDIFF` (complete-unit semantics, bare unit keyword), `UNIX_TIMESTAMP`, `FROM_UNIXTIME`, `SUBSTRING_INDEX`, `FIND_IN_SET`, `ISNULL`, `TRUNCATE`, `BIN`, `CONV`, `BIT_LENGTH`, `DAYOFWEEK`, `DAYOFYEAR`, and `LAST_DAY`.
- PostgreSQL scalar functions: `TO_CHAR` (documented pattern subset with `FM` fill mode and quoted literals), `TO_TIMESTAMP`, `PG_TYPEOF`, `GEN_RANDOM_UUID`, `CLOCK_TIMESTAMP`, and the `JSONB_EXTRACT_PATH` pair.
- `json_extract_path_text` and `jsonb_extract_path_text` return text, matching PostgreSQL.

### Changed

- MySQL and PostgreSQL scalar helpers live in `mysql.py` and `postgres.py`; the executor keeps thin branches and the duplicate date-format table is gone.
