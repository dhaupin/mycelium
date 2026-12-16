# T187 - MySQL wire hardening (C7b)

**Status:** done
**Date:** 2026-12-12
**Branch:** `hypha/mysql-c7b`
**Base:** `staging`
**Related:** T186 MySQL wire first slice, ADR-57, ADR-58, `PRD_SQLITE.md` SQ0

## Goal

Close the C7b gate: decide whether prepared statements are required, add them
with typed parameters, set a TLS policy, add `COM_FIELD_LIST`, and add a small
`information_schema` / `SHOW VARIABLES` surface without creating a second SQL
engine.

## Decisions

- **Prepared statements: in.** `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`,
  `COM_STMT_CLOSE`, and `COM_STMT_RESET` are implemented over the shared
  `Engine`. Integer, float, decimal, string, blob, bit, and null parameters are
  decoded; result sets use the binary row protocol.
- **TLS: at the proxy.** The door does not advertise or terminate TLS. A client
  SSL request fails closed with SQLSTATE `08S01`. Deploy behind a trusted TLS
  proxy or on a trusted local network with TLS disabled.
- **Cursors and long data: no-go.** `COM_STMT_FETCH`, `COM_STMT_SEND_LONG_DATA`,
  and non-zero execute flags fail with `1235`. They are not needed for the
  documented subset.
- **Metadata: small surface.** `COM_FIELD_LIST` with `%`/`_` wildcards,
  `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS FROM table [LIKE ...]`,
  `SHOW WARNINGS|ERRORS`, `@@variable` / `@@session.variable` reads, and
  `information_schema.schemata`.

## What shipped

- `mycelium/sql/mysql_wire.py`: prepared-statement handlers, typed parameter
  decoding, binary result rows, field-list handler, and the metadata commands.
- `mycelium/sql/parser.py`: `VariableRef`, `SHOW VARIABLES|COLUMNS|FIELDS|
  WARNINGS|ERRORS`, `SET @@...`, `SET NAMES ... COLLATE ...`, and
  `SET SESSION TRANSACTION ...`.
- `mycelium/sql/executor.py`: MySQL variable map, `field_list()`,
  `SHOW` metadata rows, `information_schema.schemata`, and `DATABASE()` /
  `USER()` / `CURRENT_USER()` / `CONNECTION_ID()`.
- `mycelium/sql/catalog.py`: `information_schema_schemata()`.
- `pyproject.toml`: `mysql-connector-python>=9.0` in the dev extra.

## Evidence

```bash
python -m pytest -q tests/test_mysql_wire.py tests/test_mysql_connector.py \
  tests/test_mysql_pymysql.py tests/test_sql_dialects.py
python -m experiments.mysql_wire_receipt
python -m experiments.mysql_prepared_receipt
```

Results:

- `tests/test_mysql_wire.py`: raw field-list, `SHOW VARIABLES`,
  `SHOW COLUMNS`, `@@variable`, `information_schema.schemata`, prepared
  metadata, binary rows, close, unknown-handler error, and the `CLIENT_SSL`
  rejection.
- `tests/test_mysql_connector.py`: MySQL Connector/Python `prepared=True`
  select, zero-parameter select, insert/update/select/delete, `SHOW VARIABLES`,
  `SHOW COLUMNS`, system variables, and schema count.
- `tests/test_mysql_pymysql.py`: text-protocol client remains green.
- `tests/test_sql_dialects.py`: parser and engine metadata cases.
- Text wire receipt: 9/9 passed at `labs/data/mysql_wire_receipt.json`.
- Prepared/metadata receipt: 6/6 passed at
  `labs/data/mysql_prepared_receipt.json`.

## Limits

- Trust authentication only. Do not expose the port to an untrusted network.
- No in-process TLS and no compression.
- No server-side cursors or `COM_STMT_SEND_LONG_DATA`.
- No full MySQL `information_schema` or `SHOW VARIABLES` parity, and no
  `mysql` CLI startup certification.
- Prepared statements are certified by MySQL Connector/Python. PyMySQL is a
  text-protocol client and does not use them.
- This is not a claim of MySQL server parity. The evidence is the named tests
  and receipts.

## Next gate

SQLite/D1 SQ0: collect the SQLite/D1 query corpus and the unsupported-feature
list. Do not start SQ1 until that corpus exists. MySQL first, SQLite second.

> **Update 2026-12-16:** SQ0-SQ22 later complete the SQLite/D1 lane, T221
> expands the MySQL grammar corpus, T230 closes shared SQL gaps, and T231
> tunes the shared executor; source paths moved to `mycelium_ext/` (AC13).
> The 24-hour soak gate is T228 (in progress). See `docs/SQL.md`.
