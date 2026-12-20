# T283-SQL: SQLite `GLOB` and the key range its literal head names

`GLOB` is SQLite's case-sensitive pattern operator. T282 taught the executor to
read a case-sensitive `LIKE 'literal%'` as a key range, but SQLite's `LIKE`
folds case, so the primary dialect could not use it. `GLOB` has no such
problem: `*`, `?`, and `[...]` are matched byte for byte, which is exactly what
the storage key compares.

## Grammar

`GLOB` is a keyword at comparison precedence, so it parses wherever `LIKE`
does, including `NOT GLOB` and a parameterized pattern. `supports_glob()` on the
adapter gates it: SQLite returns true; PostgreSQL and MySQL raise
`syntax error: GLOB is not supported by the <dialect> dialect`. There is no
`ESCAPE` clause because SQLite has none.

## Matching

`_glob_tokens()` turns a pattern into literal, `?`, `*`, and class tokens; a
class carries its ranges and its `^` negation, keeps a leading `]` literal,
treats a trailing `-` as a literal, and makes an unterminated class match
nothing. `_glob_match_tokens()` is the same greedy backtracking walk the `LIKE`
matcher uses, so a `*` never costs exponential time. `_compile_glob_match()`
collapses the two common shapes into `==` and `startswith`, which is the path a
filtered scan takes.

`GLOB` ignores collations: `_glob3()` unwraps a `_Collated` value to its raw
text instead of using the folded `like_key`.

## The key range

`_glob_prefix_literal()` splits the pattern the way `_like_prefix_literal()`
does: `literal*` is a prefix, a pattern with no wildcard is an exact key, and a
`?`, a `[`, or a `*` before the end returns `None`, which keeps the scan. The
prefix reaches the same `_key_like_rows()` reader, so a single-column key reads
`db.scan(prefix=...)` and a composite key reads
`_encode_composite_like_prefix()`, multiplied by its exact leading columns. The
same coverage guard applies: a pattern covering more than half the table keeps
the scan.

`_pattern_key_column()` is the gate, now shared by both operators: a text key
column, a non-folding adapter, and - for `LIKE` only - a dialect whose `LIKE` is
case-sensitive. `GLOB` skips that last test, which is what makes it work on
SQLite.

## Measurements

`python -m experiments.sql_key_probe --out labs/data/sql_key_probe_t283.json`.
The composite table is 36,000 rows, 10 regions, 3,600 leading values; the single
table is 12,000 rows. The `GLOB` cases run on the SQLite engine, the dialect
that owns the operator. Both columns come from one build: the scan column forces
`_primary_key_rows()` to return `None` for the same statement, and every case
asserts that both variants return the same row count.

| case | rows | probe | scan | speedup |
| --- | --- | --- | --- | --- |
| `glob_prefix_narrow` | 10 | 0.29 ms | 153.67 ms | 528x |
| `glob_prefix_wide` | 10,000 | 51.39 ms | 158.49 ms | 3.1x |
| `glob_exact` | 1 | 0.29 ms | 153.07 ms | 535x |
| `glob_class_scan` (control) | 10 | 186.30 ms | 189.04 ms | 1.01x |
| `glob_cover_scan` (control) | 36,000 | 158.18 ms | 157.26 ms | 0.99x |
| `glob_trailing_scan` (control) | 3,600 | 156.90 ms | 156.97 ms | 1.0x |
| `single_glob_prefix` | 100 | 0.33 ms | 14.83 ms | 45.5x |
| `single_glob_exact` | 1 | 0.11 ms | 13.86 ms | 127x |
| `single_glob_cover_scan` (control) | 12,000 | 15.34 ms | 15.02 ms | 0.98x |

`glob_class_scan` is slower than the other controls because the class forces
the general matcher over every row; it is a scan on both sides, which is the
point. The T280/T281/T282 cases are unchanged in the same run.

## Corpus and tests

`sql/corpus/sqlite/corpus.json` gains a `glob-pattern` case (five steps:
`'a*'`, `'A*'` for case sensitivity, `'?e*'`, `'[ab]*'`, and `NOT GLOB`), so the
SQLite corpus is 57/57 and 169 steps. `sql/corpus/sqlite/implemented.json`
records `glob-pattern` as an implemented feature, which moves the plan receipt
to 22 implemented and 0 planned.

`tests/test_sqlite_glob.py` (41 tests) covers the matcher (`*`, `?`, classes,
ranges, `^`, a literal `]`, a trailing `-`, an unterminated class, empty
values), the prefix splitter, case sensitivity against `LIKE` folding, `NOT
GLOB`, a parameterized pattern, the key range for a composite and a single key,
the coverage guard, a `GLOB` on a trailing key column, a leading equality that
composes, and the rejection in PostgreSQL and MySQL.

Gates: full Python suite, corpora PostgreSQL 88/88, MySQL 88/88, SQLite 57/57,
shared conformance 15/15 per dialect.

## What still scans

- A `GLOB` whose literal head is empty (`'*abc'`) or whose first wildcard is not
  a trailing `*`.
- `GLOB` on a non-key column: the payload index has no prefix structure.
- `GLOB` under MySQL, whose adapter folds text, is unreachable because the
  parser rejects the operator there.
