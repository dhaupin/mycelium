# T232: SQL scalar and MySQL collation parity

Date: 2026-12-16

Update 2026-12-16 (T233): MySQL comparison now also folds accents and trailing
spaces, and `LIKE` folds accents while keeping trailing spaces significant. See
`labs/reports/T233_SQL_EDGE_PERF.md`.

## Scope

Close the gaps found by differential runs against real PostgreSQL 16, MySQL 8,
and SQLite. The shared surface stays inside the documented SQL subset; the
dialects keep their own grammar, NULL, and type rules.

## Changes

- Shared scalar functions across PostgreSQL, MySQL, and SQLite: `abs`, `ceil`,
  `ceiling`, `floor`, `round`, `sqrt`, `power`/`pow`, `mod`, `sign`, `substr`,
  `substring`, `trim`, `ltrim`, `rtrim`, `replace`, `concat`, `concat_ws`,
  `length`, `octet_length`, `lower`, and `upper`. Dialect functions add
  `char_length` and `greatest`/`least` on PostgreSQL and MySQL, `strpos` on
  PostgreSQL, `instr` on MySQL and SQLite, and `if` on MySQL.
- MySQL string comparison, grouping, `DISTINCT`, set operations, joins, window
  partitioning, and ordering use a case-insensitive collation; T233 later adds
  accent folding and PAD SPACE comparison. The payload index is byte-ordered,
  so MySQL string predicates record `where_not_pushable` and run through the
  exact adapter predicate instead.
- MySQL sorts NULL first ascending and last descending; `NULLS FIRST` and
  `NULLS LAST` are rejected. PostgreSQL and SQLite keep the standard explicit
  `NULLS` syntax and their own defaults.
- MySQL `AVG` over exact integer inputs rounds to four decimals, matching the
  `DECIMAL` result type. Approximate inputs keep float precision.

## Differential evidence

The local harness opened a real `documents` table in each engine, inserted the
same rows, and compared result rows for 30+ queries. Drivers were test-only:
`pg8000`, `pymysql`, and stdlib `sqlite3`.

Observed before the fix and now:

| Query | Real MySQL | Mycelium before | Mycelium now |
| --- | --- | --- | --- |
| `SELECT avg(n) FROM documents` (1, 2, 2) | `1.6667` | `1.6666666666666667` | `1.6667` |
| `SELECT id FROM documents ORDER BY s` (`A`, `a`, `B`, `b`) | `A`, `a`, `B`, `b` | `A`, `B`, `a`, `b` | `A`, `a`, `B`, `b` |
| `SELECT s, count(*) FROM documents GROUP BY s` | `A 2`, `B 2` | four groups | `A 2`, `B 2` |
| `SELECT DISTINCT s FROM documents` | `A`, `B` | `A`, `a`, `B`, `b` | `A`, `B` |
| `SELECT id FROM documents ORDER BY tag` (one NULL) | NULL first | NULL last | NULL first |
| `SELECT id FROM documents WHERE title = 'DELTA'` | row `d` | no row | row `d` |

## Verification

```bash
python -m experiments.sql_conformance --write
python -m experiments.sql_corpus --dialect postgres --no-write
python -m experiments.sql_corpus --dialect mysql --no-write
python -m experiments.sql_corpus --dialect sqlite --no-write
python -m pytest -q
```

Results:

- Shared cross-dialect conformance: PostgreSQL 15/15, MySQL 15/15, SQLite
  15/15.
- Corpora: PostgreSQL 87/87, MySQL 85/85, SQLite 55/55.
- Python suite: 1443 passed, 1 skipped.
- Docs and release checks: `scripts/check_docs.py` and
  `scripts/check_release.py` pass.

## Known limits

- MySQL collation is modeled with Unicode NFD folding plus `casefold`, not a
  full ICU collation. T233 adds accent folding and PAD SPACE comparison.
  Language-specific collation weights, Turkish dotless `i`, and contractions
  beyond `ß` remain out of scope.
- MySQL `AVG` over `DECIMAL` payloads is returned as a float; only integer
  inputs get the four-decimal rounding.
- The payload index stays byte-ordered for PostgreSQL and SQLite. MySQL string
  predicates pay a full scan.
