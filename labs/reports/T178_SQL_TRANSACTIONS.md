# T178: SQL transactions and savepoints

> **Update 2026-12-16:** AC13 moved the SQL modules to
> `mycelium_ext/adapters/sql/` and `mycelium_ext/connectors/sql/`; the
> `mycelium/sql/...` paths below are historical. T230 later adds shared SQL
> features, T231 tunes the shared executor, and the corpora now pass
> PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55.

Date: 2026-12-14
Branch: `hypha/sql-transactions`
Scope: C5 in `labs/PRD_COMPATIBILITY.md`. The parser accepted `BEGIN`,
`COMMIT`, and `ROLLBACK`, but the executor returned their tags without staging
anything. Writes autocommitted, rollback did nothing, and savepoints were not
parsed.

## Why

A PostgreSQL client sends transaction statements during normal startup and
ORM use. Returning a success tag for a no-op is worse than rejecting the
statement: the client believes the block is real, and a later `ROLLBACK` silently
keeps the writes. C5 needed real behavior before the SQL surface could be
called a transaction-capable subset.

## Changes

- `mycelium/sql/parser.py`: parses `START TRANSACTION`, optional
  `WORK`/`TRANSACTION` suffixes, `SAVEPOINT`, `RELEASE [SAVEPOINT]`, and
  `ROLLBACK TO [SAVEPOINT]`.
- `mycelium/sql/executor.py`: `Engine` owns an optional transaction and a
  failed-transaction flag. `BEGIN` opens one, `COMMIT` applies it, `ROLLBACK`
  discards it, and savepoints delegate to the transaction. `ReadyForQuery`
  status is `I` outside a block, `T` inside, and `E` after an error.
- `mycelium/transactions.py`: `Transaction` now exposes the database-like read
  surface SQL needs: `in`, `len`, `scan`, and `search_with_budget`. Staged puts
  and deletes overlay the committed rows. Search inside a transaction scans
  exact staged vectors and reports `fallback: "transaction_scan"`.
  `savepoint`, `release_savepoint`, and `rollback_to_savepoint` snapshot and
  restore the staged operation set. `delete_many` keeps its chainable return;
  `delete_many_count` returns the number removed.
- `mycelium/sql/pgwire.py`: each connection forks a connection-local `Engine`,
  so transaction state cannot leak between clients. An error marks the block
  aborted; `ROLLBACK TO SAVEPOINT` recovers, and `COMMIT` in an aborted block
  rolls back and returns the `ROLLBACK` tag. Closing the connection rolls back
  an open block.
- `mycelium/http_api.py`: the stateless `/v1/query` endpoint rejects transaction
  and savepoint statements with 400. Use
  `/v1/collections/{name}/transaction` for one bounded write batch.
- `docs/SQL.md` and `docs/TRANSACTIONS.md` carry the contract.

## Evidence

```bash
python -m pytest -q tests/test_sql_engine.py tests/test_sql_pgwire.py \
  tests/test_transactions.py tests/test_http_api.py
# 57 passed

python -m pytest -q
# 987 passed, 23 skipped

python scripts/check_docs.py
# checked 174 markdown files; local links: 0 missing; release-version drift: 0
```

The engine tests cover rollback, commit, savepoints, staged vector search,
nested `BEGIN`, savepoint-outside-transaction, aborted-transaction rejection,
and savepoint recovery. The pgwire test checks `I`/`T`/`E` status bytes, a
duplicate-key abort, and recovery after rollback.

## Limits

- This is one local shard and one writer. There is no multi-process coordinator,
  cross-shard transaction, or isolation from a second writer.
- A transaction materializes the committed rows it reads. Keep blocks bounded;
  search inside a block is exact and does not use the payload index or an
  approximate lane.
- The HTTP query endpoint remains stateless. Multi-statement transactions are
  a pgwire feature.
