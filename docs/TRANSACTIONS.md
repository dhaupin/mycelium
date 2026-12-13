---
permalink: transactions
layout: default
title: "Transactions"
description: "MyceliumDB.transaction() stages puts and deletes, makes those changes visible to its own get, and commits them as one write_batch WAL frame."
---

# Transactions

`MyceliumDB.transaction()` stages puts and deletes, makes those changes visible
to its own `get`, and commits them as one `write_batch` WAL frame. A rollback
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
  `KeyError`.
- Repeating an operation for a key is last-write-wins inside the transaction.
- `commit()` calls `db.write_batch()`, so the whole transaction is one atomic
  WAL frame. It returns the usual `BatchResult`.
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
- `scan`, `search`, and SQL statements do not see uncommitted staged writes.
  Only `Transaction.get()` does.
- The transaction holds staged vectors in memory until commit. Keep batches
  bounded.

## Tests

```bash
python -m pytest -q tests/test_transactions.py
```

The tests cover staged reads, commit counts, rollback, context-manager
behavior, last-write-wins, validation, and read-only rejection.
