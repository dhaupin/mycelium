# T186 - MySQL wire first slice

> **Update 2026-12-16:** AC13 moved the wire modules to
> `mycelium_ext/connectors/sql/`; the `mycelium/sql/...` paths below are
> historical. T187 later hardens the wire, and SQ0-SQ22/T230 complete the
> SQLite/D1 and shared SQL lanes.

**Status:** done
**Date:** 2026-12-12
**Branch:** `hypha/mysql-wire`
**Base:** `staging`
**Related:** T184 MySQL grammar adapter, T185 dialect capability contract

## Goal

Add a MySQL protocol door over the shared SQL engine. The door must accept a
real MySQL client, run the documented MySQL grammar, return MySQL error numbers,
and keep the PostgreSQL wire and both grammar corpora green. It must not become
a second SQL engine.

## What shipped

`mycelium/sql/mysql_wire.py`:

- handshake v10 with server version `8.0.36-mycelium`;
- `mysql_native_password` with trust authentication, including auth switch;
- capability negotiation for protocol 4.1, secure connection, plugin auth,
  multi-statements, and multi-results;
- `COM_QUERY` with text result sets: column count, column definitions, EOF,
  rows, and EOF;
- OK, ERR, and EOF packets with correct sequence ids;
- `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`, `COM_RESET_CONNECTION`,
  `COM_SET_OPTION`, and `COM_QUIT`;
- `COM_STMT_PREPARE` / `COM_STMT_EXECUTE` fail closed with error `1235`;
- SQLSTATE-to-MySQL error mapping, for example `42703` to `1054` and parser
  errors to `1064`;
- `SERVER_MORE_RESULTS_EXISTS` for multi-statement queries.

`mycelium/sql/dialect.py` now carries `returning`, a function allowlist, and
`error_code()`. MySQL rejects `RETURNING` and PostgreSQL-only functions.
PostgreSQL rejects MySQL-only functions. `VERSION()` is dialect-aware.
`SET NAMES`, `SET CHARACTER SET`, and `SET SESSION/GLOBAL` are accepted as
no-ops so client startup probes succeed.

`mycelium/sql/__main__.py` adds `--wire postgres|mysql`; the MySQL door defaults
to port 3306. `--dialect` still overrides the grammar.

`pyproject.toml` adds `pymysql>=1.1` to the dev extra.

## Evidence

```bash
python -m pytest -q tests/test_mysql_wire.py tests/test_mysql_pymysql.py
python -m pytest -q tests/test_sql_dialects.py tests/test_sql_corpus.py \
  tests/test_sql_pgwire.py tests/test_pgwire_pg8000.py tests/test_http_api.py
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect mysql
python -m experiments.mysql_wire_receipt
```

Results:

- `tests/test_mysql_wire.py`: raw packet sequence, handshake, text result set,
  `SHOW TABLES`, DML, unknown-column error `1054`, `RETURNING` error `1064`,
  `COM_PING`, and the receipt runner.
- `tests/test_mysql_pymysql.py`: real PyMySQL client startup,
  `SELECT VERSION()`, parameterized reads and writes, `SHOW TABLES`,
  transaction rollback, `ping()`, and error `1054`.
- PostgreSQL grammar corpus: 75/75 passed.
- MySQL grammar corpus: 15/15 passed.
- MySQL wire receipt: 9/9 passed at `labs/data/mysql_wire_receipt.json`.

The receipt covers version, backtick reads, `LIMIT offset, count`,
`SHOW TABLES`, multi-statement queries, writes, transaction rollback,
unknown-column error, and `RETURNING` rejection.

> **Update 2026-12-16:** T187 later adds prepared statements, `COM_FIELD_LIST`,
> and the `SHOW VARIABLES` / `information_schema` slice. T221 expands the
> MySQL grammar corpus, T230 closes shared SQL gaps, T231 tunes the shared
> executor, and SQ0-SQ22 complete SQLite/D1. The limits and next gate below
> are the T186 snapshot; see `docs/SQL.md`.

## Limits and no-gos

- Trust authentication only. Do not expose the port to an untrusted network.
- No TLS and no compression. The server does not advertise either.
- No prepared statements. A client that requires them fails closed.
- No `COM_FIELD_LIST`; `SHOW COLUMNS` is not part of the first slice.
- No full MySQL `information_schema` or `SHOW VARIABLES` surface, and no
  `@@session` variables. The `mysql` CLI startup probe is not certified;
  PyMySQL is.
- Binary protocol, `LOAD DATA`, replication commands, and stored procedures
  are out of scope.
- This is not a claim of MySQL server parity. The evidence is the wire receipt
  and the named tests, not the parser.

## Next gate

C7b MySQL wire hardening:

1. decide whether prepared statements are required before SQLite SQ0;
2. add `COM_STMT_PREPARE` / `COM_STMT_EXECUTE` with typed parameters, or record
   a deliberate no-go with the client impact;
3. decide the TLS policy (terminate at a proxy, or implement TLS);
4. add `COM_FIELD_LIST` and a small `information_schema` / `SHOW VARIABLES`
   surface;
5. keep the PostgreSQL wire, both grammar corpora, and the MySQL wire receipt
   green.

SQLite/D1 starts at SQ0 only after this gate is reviewed. MySQL first, SQLite
second.
