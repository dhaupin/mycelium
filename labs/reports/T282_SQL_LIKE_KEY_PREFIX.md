# T282-SQL: a leading `LIKE 'literal%'` reads a key range

A primary key is the storage key, so `WHERE id LIKE 's001%'` had no way to use
it: `LIKE` went to the payload scan and compared every row. The pattern's
literal head is a byte prefix of the key, so a case-sensitive `LIKE` can seek it
exactly as T281 seeks a leading key equality.

## What changed

`_primary_key_rows()` now reads `LIKE` conjuncts on a key column:

- `_like_prefix_literal(pattern, escape)` splits the pattern into the literal it
  starts with. `literal%` is a prefix, a pattern with no wildcard is an exact
  key, and anything else (`%literal`, `literal%d`, `_`, a backslash escape) is
  `None`, which keeps the scan.
- A wildcard-free pattern joins `equal_expressions`, so it reuses T280's exact
  key read instead of a range.
- A prefix pattern reaches `_key_like_rows()`, which reads `db.scan(prefix=...)`
  for a single-column key, or `_encode_composite_like_prefix()` inside an
  encoded composite key. Exact leading columns (`=`, `IN`) multiply the ranges,
  the same way T281 builds them.
- The pattern is only used when the key column is text, the dialect's `LIKE` is
  case-sensitive (`like_case_insensitive` is false), the adapter does not fold
  text (`plain_compare`), and the statement has no `ESCAPE` clause. SQLite and
  MySQL fold `LIKE`, so both keep the scan.

`_encode_composite_like_prefix()` ends inside the text component: it emits
`\x1e[["s","s001` (the component's opening quote stays, its closing quote does
not), which is a prefix of every key whose leading component starts with
`s001` and of no other key. A literal that `json.dumps` escapes is escaped
before the closing quote is dropped, so the prefix still matches exactly.

## The coverage guard

A key equality has a bounded width: one leading value can only match the rows
that carry it. A `LIKE` pattern has no such bound - `LIKE 's%'` can name the
whole table - and at full coverage the probe's paging costs slightly more than
the scan it replaces (measured 0.87x). `_key_like_rows()` therefore counts each
range with `db.count(prefix=...)` (0.003 ms, a bisect) and declines once the
ranges cover more than half the table (`MAX_KEY_LIKE_COVERAGE = 2`). The scan
then answers at its own cost.

## Measurements

`python -m experiments.sql_key_probe --out labs/data/sql_key_probe_t282.json`.
The composite table is 36,000 rows, 10 regions, 3,600 leading values; the single
table is 12,000 rows. The `LIKE` cases run on a PostgreSQL engine over the same
store, because that is the dialect whose `LIKE` is case-sensitive. Both columns
come from one build: the scan column forces `_primary_key_rows()` to return
`None` for the same statement, and every case asserts that both variants return
the same row count.

| case | rows | probe | scan | speedup |
| --- | --- | --- | --- | --- |
| `like_prefix_narrow` | 10 | 0.26 ms | 151.25 ms | 582x |
| `like_prefix_wide` | 10,000 | 50.22 ms | 155.59 ms | 3.1x |
| `like_exact` | 1 | 0.29 ms | 146.39 ms | 500x |
| `like_wildcard_scan` (control) | 11,111 | 155.51 ms | 156.28 ms | 1.0x |
| `like_cover_scan` (control) | 36,000 | 159.15 ms | 159.73 ms | 1.0x |
| `like_trailing_scan` (control) | 3,600 | 154.56 ms | 156.44 ms | 1.01x |
| `single_like_prefix` | 100 | 0.32 ms | 14.02 ms | 44x |
| `single_like_exact` | 1 | 0.09 ms | 11.32 ms | 124x |
| `single_like_cover_scan` (control) | 12,000 | 14.62 ms | 14.80 ms | 1.01x |

The T280 and T281 cases are unchanged in the same run: `pk_eq` 672x,
`pk_prefix_eq` 557x, and the `pk_partial_scan`, `pk_trailing_scan`,
`pk_prefix_dense`, and `single_in_11k` controls at 0.98-1.01x.

## Tests

`tests/test_sql_key_probe.py` (34 tests) adds the `LIKE` shapes: a leading
prefix reads the range and reports the leading column, a wildcard-free pattern
does not call the range path, `%literal`, `literal%d`, `_`, and an escape keep
the scan, SQLite folding keeps the scan and still matches case-insensitively, a
table-covering prefix declines, a leading equality plus a trailing `LIKE`
composes, and a `LIKE` on a trailing key column keeps the scan.

Gates: full Python suite, corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56,
shared conformance 15/15 per dialect.

## What still scans

- `LIKE` on a key column under a folding dialect (SQLite, MySQL). `GLOB` would
  be the case-sensitive SQLite spelling and is not supported.
- `ILIKE` and `LIKE ... ESCAPE`, which change the comparison or the parse.
- A pattern whose literal head is empty (`'%abc'`), which matches everything.
- A `LIKE` on a non-key column: the payload index has no prefix structure.
