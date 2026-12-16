# T184 - MySQL grammar adapter

> **Update 2026-12-16:** AC13 moved the SQL modules to
> `mycelium_ext/adapters/sql/`; the `mycelium/sql/...` paths and the
> `python -m mycelium.sql` example below are historical. Current dialect
> commands are documented in `docs/SQL.md`.

Status: done.
Branch: `hypha/sql-dialect-adapters`.
Base: `staging` after `ceaf907` (T183 `RETURNING`).

## Scope

C7 asked for the next dialect adapter without forking the SQL engine. This
slice adds a MySQL grammar door over the existing tokenizer, parser, catalog,
planner, executor, WAL, and snapshots. It does not add a MySQL wire server or
claim MySQL SQLSTATE parity.

## Contract

`mycelium/sql/dialect.py` defines a `Dialect` and resolves names through
`get_dialect()`:

| Name | Aliases |
| --- | --- |
| `postgres` | `postgres`, `postgresql`, `pg` |
| `mysql` | `mysql`, `mariadb` |

The default is `postgres`, so existing callers keep their grammar.

A dialect changes:

- identifier quotes: `"..."` for Postgres, backticks or `"..."` for MySQL;
- parameter markers: `$1` for Postgres, `?` for MySQL;
- comments: `--` for both, `#` for MySQL;
- string escapes: MySQL backslash escapes and `''`;
- `LIMIT offset, count` for MySQL;
- `SHOW TABLES` for MySQL;
- the `CONCAT`, `IFNULL`, and `NULLIF` functions.

The `Engine`, catalog, planner, result types, SQLSTATEs, and storage stay
shared.

## Threading

- `Engine(db, catalog, dialect=...)` stores the resolved dialect.
- `Engine.fork()` keeps the dialect for pgwire connections.
- `python -m mycelium.sql --dialect postgres|mysql` selects the grammar.
- `mycelium serve-http --sql-dialect postgres|mysql` selects the `/v1/query`
  grammar.
- `HttpReplicaCluster` carries the dialect into read-only workers.
- `split_statements()` and `tokenize()` accept the dialect, so comments and
  quoted semicolons split correctly.
- `experiments/sql_corpus.py` reads the corpus dialect, builds the engine with
  it, and writes a per-dialect receipt.

## Corpus

`sql/corpus/mysql/corpus.json` has 15 cases over the same fixture as the
Postgres corpus:

- backtick identifiers in projections, joins, grouping, updates, and deletes;
- `LIMIT offset, count`, including `?` parameters;
- `?` parameters in reads, inserts, updates, and deletes;
- `#` comments;
- backslash string escapes;
- `CONCAT`, `IFNULL`, and `NULLIF`;
- `SHOW TABLES`;
- an expected unknown-column failure.

```bash
python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 15/15 passed, 0 failed
```

Receipt: `labs/data/sql_corpus_mysql_receipt.json`.

Corpus SHA-256:
`744f4a67231f47224cef7f1cdd0712535e60e331d9c2e84bf4d228d5468de04b`.

The Postgres corpus still passes:

```bash
python -m experiments.sql_corpus
# postgres corpus: 75/75 passed, 0 failed
```

## Tests

- `tests/test_sql_dialects.py`: dialect lookup, tokenizer/parser differences,
  Postgres rejection of MySQL grammar, engine reads/writes, `SHOW TABLES`, and
  `describe()`.
- `tests/test_sql_corpus.py`: MySQL corpus validity, coverage, pass count, and
  dialect mismatch rejection.
- `tests/test_http_api.py`: `/v1/query` uses the engine dialect.
- Existing SQL, pgwire, HTTP, and corpus suites pass.

## Limits

- The wire is PostgreSQL v3. A MySQL client cannot connect.
- Error codes remain the shared PostgreSQL-style SQLSTATEs. For example an
  unknown column is `42703`, not MySQL's `42S22`.
- At T184, `ON DUPLICATE KEY UPDATE`, `REPLACE`, `INSERT ... SELECT`,
  MySQL-specific vector functions, and MySQL type coercion were not
  implemented; T197 adds the upserts and `INSERT IGNORE`, and T230 adds
  `INSERT ... SELECT` and views.
- ANSI double-quoted identifiers are accepted, but MySQL's default
  double-quoted-string mode is not.
- `SHOW TABLES` lists the local catalog; it is not a MySQL metadata protocol.

## Next

Pick the next C7 door and add its corpus first:

1. another Postgres-family grammar (for example a Redshift/Athena read slice),
   or
2. the separate MySQL wire protocol, with authentication, prepared statements,
   type mapping, and its own conformance gate.

> **Update 2026-12-16:** the MySQL wire protocol landed in T186 and hardened
> in T187; the SQLite/D1 corpus lane runs SQ0-SQ22, T221 expands the MySQL
> grammar corpus, T230 closes shared SQL gaps, and T231 tunes the shared
> executor. The 24-hour soak gate is T228 (in progress). See `docs/SQL.md`.
