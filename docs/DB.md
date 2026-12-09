# Database contract

Mycelium is a local vector database, not a benchmark wrapper. The installed
object is `MyceliumDB`; the public surface must behave predictably under normal
database use and failure.

## What is guaranteed now

- **One writer per path.** Opening a writable database acquires an exclusive
  `<path>.lock`; a second writer raises `DatabaseLockedError`.
- **Shared readers.** `MyceliumDB.open(path, readonly=True)` takes a shared
  lock. Multiple readers can coexist; a writable open is blocked while they
  hold it, and readers are blocked while a writer holds the exclusive lock.
  A reader only flocks the lock sidecar, so it needs read access, not write
  access: a readonly open works when the sidecar is not writable (for example
  on a read-only mount). If the sidecar is absent it is still created, so the
  directory must be writable for a first-ever readonly open.
- **Read-only means read-only.** A readonly handle supports reads and search;
  `put`, `put_many`, `delete`, `flush`, and `export_portable` raise
  `PermissionError`.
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

- Multi-writer concurrency or network read replicas.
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

with MyceliumDB.open("demo.npz", readonly=True) as reader:
    hits = reader.search(query, k=5)
```

## T46 / T50 checks

Tests cover the context manager, iteration/items, reopen after close, second
writer rejection, lock release, and closed-state errors. T50 adds shared
read-only readers, writer/reader exclusion, and read-only mutation rejection.
The current scope is one local writer plus local shared readers; distributed
semantics are not claimed.
