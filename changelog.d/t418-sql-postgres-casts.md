### Added

- PostgreSQL typed literals `DATE '...'` and `TIMESTAMP '...'`, and the `::` cast operator, which the lexer now tokenizes as one punctuation token instead of failing on the first colon.
- Casts to `date`, `timestamp`, `int`, `boolean`, and `json`/`jsonb`, with `22007`/`22P02` on bad input instead of passing the text through.
- Array casts: `'{1,2,3}'::int[]` and `ARRAY[1,2]::text[]` through a PostgreSQL array-literal reader.
- `timestamp - timestamp` and `date - date` return an interval; `Temporal` remembers that a value is temporal so subtraction does not have to guess.

### Changed

- `Adapter.cast_type()` is a new hook defaulting to `column_type()`. PostgreSQL overrides it so a cast keeps `date`/`timestamp`/`[]` instead of folding them to `text`, while DDL storage mapping is unchanged.
