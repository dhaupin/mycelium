# T418-SQL-5BQ6Q (SL8, third slice): typed literals, casts, temporal subtraction

## Added

| form | result |
| --- | --- |
| `DATE '2026-01-31'` | `2026-01-31` |
| `TIMESTAMP '2026-01-31 10:11:12'` | `2026-01-31 10:11:12` |
| `'2026-01-31'::date` | `2026-01-31` |
| `'42'::int`, `'true'::boolean` | `42`, `true` |
| `'{"a": 1}'::jsonb` | a parsed mapping |
| `'{1,2,3}'::int[]`, `ARRAY[1,2]::text[]` | `[1, 2, 3]`, `['1', '2']` |
| `DATE '2026-03-15' - DATE '2026-01-01'` | `2 mons 14 days` |
| `TIMESTAMP ... - TIMESTAMP ...` | `02:30:00` |

## The two decisions

`cast_type()` is a new adapter hook that defaults to `column_type()`. The cast
path used to resolve its target through `column_type()`, which folds `date`,
`timestamp`, and every array type into `text` because that is how a *column* is
stored. Casting is a different question, so PostgreSQL overrides `cast_type()`
and keeps the real type while DDL storage mapping stays exactly as it was.

`Temporal` is a `str` subclass carrying the parsed `stamp` and the `kind`. Dates
travel as text throughout the engine, so subtraction needs a marker to know that
`'2026-03-15' - '2026-01-01'` is a duration and `'a' - 'b'` is not. Casting is
where that marker is created, and the result is an `Interval`, so
`DATE '2026-01-31' + INTERVAL '1 mon'` and `AGE()` keep working through the same
representation.

## Dialect gating

`DATE '...'`, `TIMESTAMP '...'`, and `::` are PostgreSQL grammar. The first
version applied them everywhere, and the probe showed MySQL silently accepting
`DATE '2026-01-01'` (it fell through to a text cast) where the real server
rejects it. Both are now gated on the dialect and raise `42601` elsewhere, which
is why the parser dialect-site budget moved 41 -> 43.

## Refusals

`array + array` and `date + date` raise `42883` rather than coercing: array
concatenation has no defined result here, and adding two instants is not a
thing. A malformed array literal (`'{1,2'`) raises `22P02`, and a bad temporal
text raises `22007`.

## Still absent

`ROW_TO_JSON` needs a row or composite value the engine does not model.
`interval * n` is still refused, and `timestamp with time zone` normalizes to a
naive timestamp rather than tracking offsets.

Correction (2026-12-20, T419): this report first said `GENERATE_SERIES` was also
missing. It is not. `FROM generate_series(...)` works, along with `unnest`,
`json_array_elements`, `jsonb_object_keys`, and `regexp_split_to_table`; only
the target-list call shape is open, which is a row-multiplication semantic, not
a missing value type. See `labs/PRD_SQL_ROW_VALUES.md`.

## Gates

PostgreSQL corpus 96 -> 97 (`postgres-typed-literals`). MySQL 97, SQLite 60,
conformance 15/15. Full suite 4203 passed, 82 skipped.
`tests/test_sql_postgres_casts.py` adds 10 tests, including the MySQL and SQLite
rejections.
