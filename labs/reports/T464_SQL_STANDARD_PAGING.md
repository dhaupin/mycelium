# T464-SQL-YEAPR: standard paging

`SELECT ... LIMIT ALL` was `42703 column does not exist: all`, and
`FETCH FIRST 2 ROWS ONLY` was `42601 unexpected trailing input: FETCH`. Both
spellings are ordinary PostgreSQL, and the second is what JDBC-family drivers
and ORMs emit when their dialect is set to PostgreSQL.

## What changed

- `Dialect.limit_all` and `Dialect.fetch_clause` carry the decision
  (PostgreSQL only), next to `row_subquery`/`row_assignment`.
- One `_parse_limit_offset()` helper now parses every paging shape and both
  select paths share it (the plain `SELECT` path and the `VALUES` set-operation
  path). It handles:
  - `LIMIT <expr>` and MySQL/SQLite `LIMIT offset, count` (unchanged);
  - `LIMIT ALL` (PostgreSQL);
  - `OFFSET <expr> [ROW|ROWS]`, with `OFFSET ... LIMIT ...` accepted in that
    order as PostgreSQL allows;
  - `FETCH FIRST|NEXT [<expr>|ALL] ROW|ROWS ONLY`, where a missing count means
    one row.
- `FETCH`/`FIRST`/`NEXT`/`ONLY`/`TIES` are matched by word, not added to the
  reserved keyword set, so they stay usable as identifiers: `SELECT 1 AS only`
  and `SELECT count(*) AS ties FROM t` still parse.
- `FETCH ... WITH TIES` raises `0A000`. The tie extension has to read the sort
  key of the last returned row, and the executor's set-operation, `DISTINCT`,
  and vector-order plans do not expose one; refusing it is honest, and the
  reason is recorded in `sql/corpus/postgres/unsupported.json`
  (`fetch-with-ties`, `later`).

Nothing is stored differently; the change is grammar and planning only, so no
snapshot, WAL, payload-index, schema, or `MYCS3`/`MYCS4` byte changed.

## Evidence

`tests/test_sql_paging.py` (45 tests):

- 18 clause shapes, including `LIMIT ALL OFFSET 1`, `OFFSET 1 ROW|ROWS`,
  `FETCH FIRST|NEXT`, the implicit one-row `FETCH FIRST ROW ONLY`,
  `FETCH FIRST ALL ROWS ONLY`, `OFFSET 1 ROWS FETCH NEXT 2 ROWS ONLY`,
  `OFFSET 3 FETCH FIRST 2 ROWS ONLY`, `LIMIT 2 OFFSET 1 ROWS`, `OFFSET 1
  LIMIT 2`, a page past the end, and `FETCH FIRST 0 ROWS ONLY`;
- paging inside a subquery, after `UNION ALL`, after `GROUP BY`, over a
  `VALUES` list, and over a vector `ORDER BY v <-> ...` at `LIMIT` and at
  `OFFSET`/`FETCH`;
- `WITH TIES` `0A000`; five malformed `FETCH` forms as `42601`; a bound count
  without parameters still raising;
- MySQL and SQLite rejecting `LIMIT ALL`, `FETCH`, and `OFFSET 1 ROWS` while
  the plain `LIMIT 2 OFFSET 1` forms keep working, and the comma form staying
  MySQL-only;
- `only`/`next`/`first`/`ties` staying usable as aliases.

Corpora: new `postgres-paging` (9 steps) → PostgreSQL 120/120; new
`mysql-paging` and `sqlite-paging` → 106/106 and 68/68 (200 steps). Shared
conformance stays 15/15. `tests/test_sql_dialect_census.py` records the parser
branch budget at 51 (the two new sites are message text; the decisions are the
two new dialect fields).

## Divergences

- `FETCH ... WITH TIES` is `0A000` rather than a tie-extended page.
- `FETCH FIRST -1 ROWS ONLY` is `42601 LIMIT must not be negative` from the
  shared limit check, which matches the existing `LIMIT -1` handling outside
  SQLite.
- `FETCH` is not reserved, so the implicit-alias rule had to learn the paging
  words: `SELECT n FROM t FETCH FIRST 1 ROWS ONLY` used to read `FETCH` as a
  table alias and then fail on `FIRST`. `CLAUSE_KEYWORDS` now carries
  `FETCH`/`FIRST`/`NEXT`/`ONLY`/`TIES`, and explicit aliases such as
  `AS fetch` still parse.

## Repro

```bash
python -m pytest -q tests/test_sql_paging.py
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
python -m experiments.sql_conformance --write
```
