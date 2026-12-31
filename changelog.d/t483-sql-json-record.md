### Added

- SQL `json_to_record`/`jsonb_to_record` and `json_to_recordset`/`jsonb_to_recordset` read a JSON object into a record typed by the column definition list (`AS t(a int, b text)`): a missing key and a JSON `null` are SQL `NULL`, a JSON string converts through the target type, and a value that cannot convert raises that type's SQLSTATE (`22P02`, `22003`). PostgreSQL only; MySQL and SQLite answer `42883`.
- SQL `json_object`/`jsonb_object` on PostgreSQL take their pairs as one alternating array (`json_object(ARRAY['a','1'])`) or two parallel arrays (`json_object(ARRAY['a','b'], ARRAY['1','2'])`), with `22023` for an odd or mismatched pair list and `22004` for a `NULL` key. MySQL and SQLite keep the variadic key/value form.

### Changed

- The SQL type-name parser accepts `character varying`, `bit varying`, and `timestamp`/`time [with|without] time zone` after any precision modifier, so those spellings work in a column definition list and in `CREATE TABLE`.
- PostgreSQL corpus is 127/127 cases; the four new cases cover typed record reads, the array `json_object` forms, and their refusals.
