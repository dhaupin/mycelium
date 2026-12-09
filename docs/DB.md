# Database contract

Mycelium is a local vector database, not a benchmark wrapper. The installed
object is `MyceliumDB`; the public surface must behave predictably under normal
database use and failure.

## What is guaranteed now

- **One writer per path.** Opening a database acquires an exclusive
  `<path>.lock`; a second writer raises `DatabaseLockedError`.
- **Context manager.** `with MyceliumDB.open(...) as db:` closes and flushes on
  exit, including when the body raises.
- **Closed means closed.** Reads and writes after `close()` raise `RuntimeError`.
- **Keys and iteration.** `keys()`, `__iter__`, `__contains__`, `__len__`,
  `items()`, and `__getitem__` are available on the package facade.
- **Durability.** Writes append to the WAL with the configured fsync policy;
  flush uses a temporary snapshot and atomic replace; portable export is
  checksummed.
- **Recovery.** The WAL is replayed on open; a deleted key is not resurrected.

## Not guaranteed yet

- Multi-writer concurrency or read replicas.
- Cross-process transactions.
- Range queries, secondary indexes, or SQL.
- Online rebalancing across shards.
- Automatic stale-lock cleanup: the OS lock is authoritative, so a stale
  `.lock` file is harmless but remains on disk.

## Minimal use

```python
from mycelium import DatabaseLockedError, MyceliumDB

with MyceliumDB.open("demo.npz", dim=64, compact=True, auto_flush=False) as db:
    db.put("doc-1", vector, {"source": "example"})
    vector_out, payload = db["doc-1"]
    hits = db.search(query, k=5)
    db.export_portable("demo.mycs")
```

## T46 checks

Tests cover the context manager, iteration/items, reopen after close, second
writer rejection, lock release, and closed-state errors. The current scope is
one local writer; distributed semantics are not claimed.
