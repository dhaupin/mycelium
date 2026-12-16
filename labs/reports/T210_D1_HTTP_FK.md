# T210 - D1/HTTP multi-table foreign keys

Status: done. Tests: `tests/test_sqlite_http.py` (13 cases),
`tests/test_sqlite_foreign_keys.py` (26 cases), D1 receipt 16/16.

## Problem

SQLite foreign keys worked through a direct `Engine`, but the D1 HTTP surface
had no multi-table FK test. A D1 batch runs on
`api.d1_engine.fork()`, and `Engine.fork()` created a fresh engine with default
connection settings. After `PRAGMA foreign_keys = ON` on the D1 connection, a
batch still ran with `foreign_keys = 0`: an orphan child insert succeeded, and
a parent delete skipped `ON DELETE CASCADE`.

## Fix

`Engine.fork()` now copies the connection-local `_synchronous` and
`_foreign_keys` values and reapplies the matching fsync policy. The base
database and catalog stay shared. A D1 batch
therefore keeps the server connection's FK enforcement inside its transaction,
including deferred `COMMIT` checks. Wire connections still start from default
settings because they fork from the default server engine.

## Tests

- `tests/test_sqlite_http.py::test_d1_multi_table_foreign_keys` creates
  `parents` and `children` through `/execute`, sets `PRAGMA foreign_keys = ON`,
  checks single-statement orphan rejection (`23503`), checks that a batch with
  a valid child then an orphan child is rejected and rolls back, deletes the
  parent and confirms the cascade, and confirms `PRAGMA foreign_key_check` is
  empty.
- `tests/test_sqlite_foreign_keys.py::test_fork_copies_connection_local_pragmas`
  pins `Engine.fork()` copying `foreign_keys` and `synchronous` and rejecting
  an orphan through the fork.
- `experiments/sqlite_http_receipt.py` adds five checks: `foreign-key-reject`,
  `foreign-key-batch`, `foreign-key-rollback`, `foreign-key-cascade`, and
  `foreign-key-check`. The receipt is now 16/16.

## Verification

```bash
.venv/bin/python -m experiments.sqlite_http_receipt
# sqlite D1 HTTP: 16/16 passed, 0 failed
.venv/bin/python -m pytest -q tests/test_sqlite_http.py \
  tests/test_sqlite_foreign_keys.py tests/test_sqlite_pragmas.py \
  tests/test_sql_dialects.py tests/test_sqlite_composite_keys.py
# 73 passed
.venv/bin/python -m experiments.sql_corpus --dialect sqlite --no-write
# sqlite corpus: 48/48 passed, 0 failed
```

> **Update 2026-12-16:** T221 and T230 later grow the corpora to PostgreSQL
> 87/87, MySQL 85/85, and SQLite 55/55. The commands and counts above are the
> T210 evidence snapshot.

## Files

- `mycelium_ext/adapters/sql/executor.py`: `Engine.fork()` copies
  connection-local PRAGMA values.
- `tests/test_sqlite_http.py`: D1 multi-table FK test.
- `tests/test_sqlite_foreign_keys.py`: fork PRAGMA test.
- `experiments/sqlite_http_receipt.py`, `labs/data/sqlite_http_receipt.json`:
  16-check D1 receipt.
- `docs/SQL.md`, `labs/PRD_SQLITE.md`, `labs/PRD_SQLITE_PRAGMAS.md`,
  `labs/PRD_COMPATIBILITY.md`, `labs/PRD_CONNECTORS.md`, `labs/PRD_REPO.md`,
  `labs/PRD_INDEX.md`: receipt count and D1 batch FK note.
- `labs/TASKS.md`: T210 record and handoff.

## Known limits

- At T210, `INSERT OR REPLACE` did not run parent-side delete actions for the
  replaced row, and `PRAGMA legacy_alter_table` was not handled. SQ21 later
  adds both (`labs/reports/SQ21_REPLACE_FK.md`).
- The full Python suite was not rerun in this session; the focused SQL suite
  and the D1 receipt pass.
