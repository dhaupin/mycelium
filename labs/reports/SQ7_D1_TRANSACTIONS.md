# SQ7 - D1 batch transactions

> **Update 2026-12-16:** the current SQLite/D1 HTTP receipt passes 16/16 after
> T210 adds the multi-table foreign-key checks, and SQ8-SQ22/T230 complete the
> lane. The 11/11 count and tests below are the SQ7 snapshot.

Status: done.

## What changed

`mycelium_ext/connectors/sql/d1_http.py` now executes a D1 JSON array body as
one engine transaction:

- every statement in the batch runs against a forked `Engine` bound to a
  `MyceliumDB.transaction()`;
- a successful batch commits once;
- any failure rolls back every statement, including writes that ran before the
  failure;
- later statements in the batch see earlier writes;
- DDL is accepted only as a single statement, because schema changes are not
  transactional;
- a batch containing DDL fails with SQLSTATE `0A000` instead of making a false
  atomicity claim;
- transaction statements (`BEGIN`, `COMMIT`, `SAVEPOINT`) remain rejected on
  the D1 endpoint.

Single-statement D1 requests keep their existing behavior. `CREATE INDEX`,
`ALTER TABLE ADD COLUMN`, and other single-statement DDL now pass through the
same D1 write gate.

## Evidence

```bash
python -m experiments.sqlite_http_receipt
# sqlite D1 HTTP: 11/11 passed, 0 failed

python -m pytest -q tests/test_sqlite_http.py
# 10 passed
```

The receipt adds three checks:

- `batch-atomic-rollback`: a batch with a duplicate key returns 400;
- `batch-rollback-readback`: the earlier insert from the failed batch is absent;
- `batch-ddl-rejected`: a batch containing `CREATE INDEX` returns `0A000`.

The existing `batch-write-read` check still proves read-your-writes inside a
successful batch.

## Scope

This closes the D1 transaction item that was previously listed as "later" in
`labs/PRD_SQLITE.md`. It does not make DDL transactional, does not implement
SQLite file compatibility, and does not add client-held transaction state to
the HTTP endpoint.
