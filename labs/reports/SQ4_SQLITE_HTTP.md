# SQ4 - D1-style SQLite HTTP endpoints

> **Update 2026-12-16:** this is the SQ4 snapshot. SQ5-SQ22 and T230 later
> complete the SQLite/D1 lane and shared SQL features; source paths moved to
> `mycelium_ext/connectors/http_api_server.py`,
> `mycelium_ext/adapters/sql/executor.py`, and `mycelium_ext/connectors/sql/`
> (AC13). Current corpora pass PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55
> (161 steps). The next gate below is historical; see `docs/SQL.md` and
> `labs/TASKS.md`.

## Verdict

SQ4 passes and is merged. PR #99 squash-merged to `staging` as `1853e61`;
18 CI checks passed; the docs deploy job skipped. `mycelium/http_api.py` now exposes `POST /query` and
`POST /execute` with the D1 response envelope over the shared SQL engine. The
endpoints always use the SQLite grammar, return column-keyed result objects and
query metadata, and reuse the same `Engine` and `Catalog` as `/v1/query`.
There is no second parser and no second storage path.

The SQLite corpus stays at 33 cases and 78 steps and passes 33/33. The D1
receipt passes 7/7 endpoint checks.

## What changed

- Added a dedicated SQLite `Engine` to `HttpApiServer`. It is the configured
  engine when that engine already uses SQLite, otherwise a second engine over
  the same database and catalog. This keeps `/v1/query` dialect configuration
  independent from the D1 door.
- Added `POST /query` and `POST /execute`. Aliases are `/d1/query`,
  `/d1/execute`, `/v1/d1/query`, and `/v1/d1/execute`.
- Added the D1 envelope:

  ```json
  {
    "success": true,
    "errors": [],
    "messages": [],
    "result": [
      {
        "success": true,
        "results": [{"id": "a"}],
        "meta": {
          "changed_db": false,
          "changes": 0,
          "duration": 0.0002,
          "last_row_id": 0,
          "rows_read": 1,
          "rows_written": 0,
          "size_after": 4096,
          "timings": {"sql_duration_ms": 0.2}
        }
      }
    ]
  }
  ```

- `results` is a list of column-keyed objects, not positional arrays.
- `meta.changes` and `meta.rows_written` report the affected-row count.
  `meta.changed_db` is true for an applied write or DDL. `meta.last_row_id`
  is the written text key for an insert and `0` when no insert applied.
  `meta.rows_read` is the number of returned rows; it is not an index-read
  counter. `meta.size_after` is the snapshot plus WAL bytes on disk.
  `meta.duration` is seconds and `timings.sql_duration_ms` repeats it in
  milliseconds.
- `Engine.last_insert_rowid` and `Engine.changes` expose the connection state
  used by `meta`.
- D1 writes require `write` or `admin` scope and a writable database. A
  read-only server answers `403` with `success: false`.
- Batch bodies, transactions, `SHOW`, `SET`, `DISCARD`, and `EXPLAIN` are
  rejected with the D1 error shape. Batch stays in SQ5.
- `_jsonable` now turns bytes into a JSON list, so a selected BLOB remains
  serializable.

## Deliberate differences from Cloudflare D1

- Mycelium keys are text, so `last_row_id` is a string for an insert. SQLite's
  integer `rowid` does not exist as a separate hidden integer.
- `rows_read` is the returned-row count, not a storage-engine counter.
- `size_after` is the local snapshot plus WAL size. A database that has not
  flushed yet reports `0`.
- SQL errors use Mycelium SQLSTATE strings in `errors[].code`.

## Verification

- Python: 1,119 passed.
- Node: 247 passed.
- `tests/test_sqlite_http.py`: 8 passed.
- `python -m experiments.sqlite_http_receipt`: 7/7 passed.
- `python -m experiments.sql_corpus --dialect sqlite`: 33/33.
- `python -m experiments.sql_corpus`: 75/75.
- `python -m experiments.sql_corpus --dialect mysql`: 15/15.
- `python -m experiments.sqlite_corpus`: 33 cases, 78 steps, 3 planned,
  15 unsupported; `next_gate: SQ5`.
- `python scripts/check_docs.py`: 192 markdown files, 0 missing links.
- `python scripts/check_release.py`: version 0.3.0 agrees.
- `npm run check`: 27 coreforge gates passed, 10 skipped.

## Files

- `mycelium/http_api.py` - D1 routes, SQLite engine, envelope, meta, errors.
- `mycelium/sql/executor.py` - `last_insert_rowid` and `changes` properties.
- `mycelium/cli.py` - `serve-http` help names the D1 surface.
- `tests/test_sqlite_http.py` - endpoint, auth, read-only, dialect, catalog,
  batch, error, and receipt tests.
- `experiments/sqlite_http_receipt.py` - repeatable 7-check receipt.
- `labs/data/sqlite_http_receipt.json` - receipt.
- `sql/corpus/sqlite/planned.json` - SQ4 features removed; 3 SQ5 features
  remain.
- `docs/HTTP_API.md`, `docs/SQL.md`, `labs/PRD_SQLITE.md`, `AGENTS.md`,
  `labs/TASKS.md`, `CHANGELOG.md`.

## Next

SQ5: dynamic type affinity and the remaining planned features. Add a corpus
case before implementing each planned feature. Do not add batch semantics
without an atomicity decision.
