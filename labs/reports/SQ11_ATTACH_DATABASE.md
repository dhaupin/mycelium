# SQ11 - SQLite `ATTACH DATABASE`

Status: done at SQ11. The SQLite dialect could attach another Mycelium snapshot
read-only under a schema name and query it alongside the primary snapshot;
SQ17-SQ19 later make attached schemas writable.

> **Update 2026-12-16:** SQ17-SQ19 later make attached SQLite schemas writable
> (DML and DDL; writes inside a transaction still fail closed) and add deferred
> FK checks. The read-only limits below are the SQ11 snapshot; see
> `labs/reports/SQ17_SQ19_SQLITE_SEMANTICS.md` and `docs/SQL.md`.

## What changed

- `mycelium_ext/adapters/sql/parser.py` adds `ATTACH [DATABASE] <path> AS
  <schema>` and `DETACH [DATABASE] <schema>` statements, gated to the SQLite
  dialect. PostgreSQL and MySQL reject both at parse time.
- `mycelium_ext/adapters/sql/catalog.py` tracks attached databases. An
  `AttachedDatabase` holds the schema, path, read-only `MyceliumDB`, and its
  `Catalog`. The main catalog resolves `schema.table`; `main` and `public` keep
  resolving to the primary catalog.
- `mycelium_ext/adapters/sql/executor.py` opens the attached snapshot with
  `readonly=True`, registers its tables, dispatches `DETACH`, and rejects
  writes/DDL to an attached schema with SQLSTATE `0A000`.
- `sqlite_master` / `sqlite_schema`, `PRAGMA table_info`, and `PRAGMA
  database_list` resolve inside an attached schema. The main `sqlite_master`
  still excludes extra read-only collections.
- `mycelium_ext/connectors/sql/embedded.py` closes attached handles when the
  session closes. D1 and the stateless HTTP query endpoint reject `ATTACH`.
- The SQLite corpus gains `attach-database` (47 cases, 119 steps). Corpus steps
  may use `{extra:<name>}` to resolve the temporary file for an `extra_tables`
  entry.

## Contract

```sql
ATTACH DATABASE 'other.npz' AS other;
SELECT d.id, o.name
FROM documents AS d
JOIN other.documents AS o ON d.id = o.id;
PRAGMA database_list;
SELECT type, name FROM other.sqlite_master;
DETACH DATABASE other;
```

At SQ11, reads and joins were supported, and writes, DDL, and `PRAGMA` setters
against an attached schema failed closed. The attached database was opened
read-only, so it could share the file with a read-only reader; SQ17-SQ19 later
make attached schemas writable.

## Failure cases

- `.sqlite` / `.sqlite3` paths: `0A000`; this lane never opens a SQLite file.
- The primary database path: SQLSTATE `1`.
- Reserved schema names (`main`, `temp`, `local`, `public`, `sqlite_*`) and
  duplicate schema names: SQLSTATE `1`.
- Missing or invalid snapshots: SQLSTATE `58030`.
- `ATTACH` or `DETACH` inside a transaction: SQLSTATE `0A000`.
- D1 and `/v1/query`: rejected with a 400 error.

## Evidence

```bash
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 47/47 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 47 cases, 119 steps, 1 planned, 11 implemented, 5 unsupported

python -m pytest -q tests/test_sqlite_attach.py tests/test_sqlite_http.py \
  tests/test_http_api.py tests/test_sqlite_corpus.py
```

Receipts: `labs/data/sql_corpus_sqlite_receipt.json`,
`labs/data/sqlite_corpus_plan.json`.

## Limits

- At SQ11, attached snapshots were read-only; SQ17-SQ19 later add writable
  attached schemas. There is still no writable cross-database transaction and
  no multi-database commit.
- `ATTACH` is local to the connection; it is not a global catalog change.
- The path is a Mycelium snapshot, not a SQLite file. File-format compatibility
  remains a non-goal.
- Attached views and triggers remain unsupported and fail closed with `0A000`.
- Attached tables use the schema inferred by `Catalog.from_store`; a snapshot
  without a schema sidecar exposes the default `documents` table.
