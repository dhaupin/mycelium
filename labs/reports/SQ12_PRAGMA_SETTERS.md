# SQ12 - Durable SQLite `PRAGMA` setters

Status: done. The SQLite dialect records the documented write-side `PRAGMA`
values. `user_version`, `application_id`, and `journal_mode` persist across a
reopen; `synchronous` and `foreign_keys` are connection-local.

> **Update 2026-12-16:** SQ13 made `synchronous`, `journal_mode`, and
> `foreign_keys` functional instead of metadata-only. SQ17-SQ20 later add
> composite keys, deferred checks, `ON UPDATE`, and attached DML/DDL; the
> follow-up limits below are the SQ12 snapshot. See
> `labs/reports/SQ13_PRAGMA_SEMANTICS.md` and `docs/SQL.md`.

## What changed

- `mycelium_ext/adapters/sql/parser.py` accepts `PRAGMA name = value` and
  keeps `PRAGMA table_info = table` as the table-target form.
- `mycelium_ext/adapters/sql/catalog.py` stores `user_version`,
  `application_id`, and `journal_mode` in `<database>.pragma.json` with an
  atomic replace. `synchronous` and `foreign_keys` stay connection-local.
  The schema sidecar is unchanged.
- `mycelium_ext/adapters/sql/executor.py` validates setter values, returns the
  new `journal_mode` as a row, and rejects read-only stores, transactions, and
  attached schemas.
- D1 `/execute` and `/v1/query` classify a `PRAGMA` setter as a write, so a
  read-only scope or a read-only store cannot change metadata. A D1 batch
  rejects a setter with `0A000` because the batch transaction cannot roll back a
  sidecar write.
- The SQLite corpus gains `pragma-setters` (48 cases, 129 steps). The plan now
  has 0 planned, 16 implemented, and 5 non-goal features.

## Contract

```sql
PRAGMA user_version = 7;
PRAGMA application_id = 12345;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;

PRAGMA user_version;    -- 7
PRAGMA journal_mode;    -- wal
```

The setters return no rows, except `journal_mode`, which returns the new mode.
`PRAGMA main.user_version` reads the primary database. `PRAGMA
other.user_version` reads an attached database, but a setter against an attached
schema fails with `0A000`.

## Failure cases

- Non-integer `user_version` / `application_id`: SQLSTATE `22023`.
- `user_version` / `application_id` outside signed 32-bit range: SQLSTATE
  `22003`.
- Unknown `journal_mode`, `synchronous` mode, or `foreign_keys` value:
  SQLSTATE `22023`.
- Read-only store: SQLSTATE `25006`.
- Setter inside a transaction: SQLSTATE `0A000`.
- Setter against an attached schema: SQLSTATE `0A000`.
- `schema_version`, `page_size`, and other catalog-only PRAGMAs: SQLSTATE
  `0A000`.
- A malformed `<database>.pragma.json` fails closed when the catalog opens.

## Semantics

SQ12 records the values and makes them durable. SQ13-SQ16 then make
`journal_mode`, `synchronous`, and `foreign_keys` functional: the first two
control the WAL/snapshot policy and `store.fsync`, and the third parses and
enforces single-column foreign keys. See
[SQ13_PRAGMA_SEMANTICS.md](SQ13_PRAGMA_SEMANTICS.md) and
[PRD_SQLITE_PRAGMAS.md](../PRD_SQLITE_PRAGMAS.md). Full `PRAGMA` parity is
still not claimed.

## Evidence

```bash
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 48/48 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 48 cases, 129 steps, 0 planned, 16 implemented, 5 unsupported

python -m pytest -q tests/test_sqlite_pragmas.py tests/test_sqlite_http.py \
  tests/test_http_api.py tests/test_sql_embedded.py
```

Receipts: `labs/data/sql_corpus_sqlite_receipt.json`,
`labs/data/sqlite_corpus_plan.json`, and
`labs/data/sqlite_http_receipt.json` (11/11 unchanged).

## Limits

- Full `PRAGMA` parity is a non-goal.
- Setter writes are not part of the snapshot or the WAL. Copy
  `<database>.pragma.json` with the snapshot when moving a SQLite-schema
  database.
- A setter is not transactional. The engine rejects it inside a transaction
  rather than implying rollback support.
- `synchronous` and `foreign_keys` are connection-local; only
  `user_version`, `application_id`, and `journal_mode` persist.
- `journal_mode` selects Mycelium's WAL/snapshot policy; it is not a byte-level
  SQLite rollback journal.
- Foreign keys are single-column, immediate, and must target the parent primary
  key. Composite, deferred, and `ON UPDATE` behavior are follow-ups.
