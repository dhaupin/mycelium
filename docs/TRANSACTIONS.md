---
permalink: transactions
layout: default
title: "Transactions"
description: "MyceliumDB.transaction() stages puts and deletes, makes those changes visible to its own reads, and commits them as one write_batch WAL frame."
---

# Transactions

`MyceliumDB.transaction()` stages puts and deletes, makes those changes visible
to its own reads, and commits them as one `write_batch` WAL frame. A rollback
discards the staged operations.

```python
with db.transaction() as tx:
    tx.put("a", vector_a, {"title": "alpha"})
    tx.delete("b")
    assert tx.get("a")[1] == {"title": "alpha"}
# commit happens here; an exception rolls back
```

## Semantics

- `put`, `put_many`, `delete`, and `delete_many` only stage changes.
- `get` checks staged changes first, then the database. A staged delete raises
  `KeyError`. `in`, `len`, `scan`, and `search_with_budget` use the same staged
  view.
- Repeating an operation for a key is last-write-wins inside the transaction.
- `savepoint(name)`, `release_savepoint(name)`, and
  `rollback_to_savepoint(name)` snapshot and restore the staged operation set.
  Rolling back to a savepoint keeps that savepoint and discards later ones.
- Search inside a transaction stays exact over staged and stored vectors. It
  never uses an approximate lane. It can use an already-loaded payload index to
  narrow exact `where` candidates, and otherwise scans the staged view. Its
  explain record reports `fallback: "transaction_scan"`.
- `commit()` writes the staged operations through the database's batch WAL
  path, so the whole transaction is one atomic WAL frame. It returns the usual
  `BatchResult`.
- `rollback()` closes the transaction and discards every staged change.
- A context manager commits on a clean exit and rolls back when an exception
  leaves the block.
- A closed transaction rejects further calls with `RuntimeError`.
- A read-only database can build a transaction, but `commit()` fails with
  `PermissionError`.

## What it is not

- There is no isolation from another writer. Mycelium still has one writer and
  one process-level writer lock.
- There are no read snapshots or repeatable-read guarantees outside the
  transaction's staged view.
- There is no multi-process transaction coordinator.
- Other connections and readers do not see uncommitted staged writes.
- The transaction holds staged vectors in memory until commit. Keep batches
  bounded.

## Tests

```bash
python -m pytest -q tests/test_transactions.py
```

The tests cover staged reads, commit counts, rollback, context-manager
behavior, last-write-wins, validation, read-only rejection, scan/search
overlays, and savepoints.
