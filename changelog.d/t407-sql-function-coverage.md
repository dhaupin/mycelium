### Added

- MySQL `DATE_FORMAT` with the documented token set (including the unpadded `%c`/`%e`/`%k`/`%l` and `%D` ordinals), `DATEDIFF`, and the `YEAR`/`MONTH`/`DAY`/`DAYOFMONTH`/`HOUR`/`MINUTE`/`SECOND` extractors. An unknown `DATE_FORMAT` specifier is `22007` rather than a silent literal.
- `tests/test_sql_function_coverage.py` sweeps every name in the PostgreSQL and MySQL allowlists and fails if any name is entirely undefined, then holds a curated client-name list to "supported or recorded as missing". The second half names the gaps that remain instead of leaving them to be discovered by a user.
