# SQ10 - in-process SQLite connector

> **Update 2026-12-16:** SQ17-SQ19 later make attached schemas writable, and
> T230 adds shared SQL features. Current SQLite corpus: 55/55 (161 steps), 0
> planned, 21 implemented, 5 unsupported. The 46-case snapshot below is
> historical.

Status: done.

## What changed

- `sql.embedded` is a registered `Connector` with `transport: in-process`,
  `default_port: null`, and `default_adapter: sql.sqlite`.
- `connect(path, dim=..., table=..., key=..., vector=..., readonly=...)` opens
  a `MyceliumDB`, builds the shared `Catalog` and `Engine`, and returns an
  `EmbeddedSqlSession`.
- The session exposes `execute`, `query`, `begin`, `commit`, `rollback`,
  `transaction()`, `describe()`, `close()`, and context-managed use.
- The session owns the database handle. It uses the same one-writer-per-path
  lock, read-only behavior, schema sidecar, views, triggers, and transaction
  path as the rest of the SQL surface.
- `sqlite` now aliases `sql.embedded`; `d1` remains the Cloudflare D1 HTTP
  connector.
- `create_server()` fails clearly because the connector has no network server.
- It does not read or write a `.sqlite` / `.sqlite3` file and does not import
  the SQLite library.

## Evidence

```bash
python -m pytest -q tests/test_sql_embedded.py
# 6 passed

python -m experiments.connector_matrix
# 7 supported, 8 not supported

python -m experiments.sqlite_corpus
# sqlite SQ0: 46 cases, 115 steps, 2 planned, 10 implemented, 5 unsupported
```

Covered cases:

- create, insert, update, query, close, and reopen;
- read-only sessions and closed-session `08003` errors;
- explicit and context-managed transactions with commit and rollback;
- views and triggers through the in-process path;
- one-writer lock enforcement and context-managed close;
- connector health, `in-process` transport, and matrix evidence;
- PostgreSQL dialect rejection and clear `create_server()` failure.

## Scope

`sql.embedded` is a local connector, not a SQLite implementation. It shares
the SQLite dialect adapter and Mycelium storage. SQ11 and SQ12 later add
`ATTACH DATABASE` and the documented write-side `PRAGMA` setters; SQ17-SQ19
later make attached schemas writable. See `docs/SQL.md`.
