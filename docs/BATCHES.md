---
permalink: batches
layout: default
title: "Atomic write batches"
description: "write_batch applies several puts and deletes as one durable WAL frame, with ordered operations and one replay unit."
---

# Atomic write batches

`write_batch` applies several puts and deletes as one durable write. It is for
callers that need a mixed change to land together, not for cross-process
transactions.

## API

```python
from mycelium import MyceliumDB

with MyceliumDB.open("demo.npz", dim=64, auto_flush=False) as db:
    result = db.write_batch(
        [
            {"op": "put", "key": "doc-1", "vector": vector, "payload": {"state": "ready"}},
            {"op": "delete", "key": "doc-old"},
        ]
    )
    assert result.written == 1
    assert result.deleted == 1
```

`write_batch` returns `BatchResult(written, deleted, count)`.

Operations run in list order. A later put can replace an earlier put, and a
delete can remove a key added earlier in the same batch. A delete of a missing
key is a no-op and is not counted. An empty list writes no WAL frame.

## Durability

All operations are encoded into one `batch` WAL frame. Replay applies the
operations in order, so a reopen sees the same result. The frame is written
before the in-memory state changes; invalid operations fail before either the
WAL or memory changes.

The frame costs one write and at most one fsync. With `compact=True`, puts use
`put_code` records once the codec has been fitted, so replay keeps the exact
codes.

## Limits

- One writer and one process, matching the rest of `MyceliumDB`.
- No conditional operations inside the batch. Use `compare_and_set` or
  `delete_if` for compare-and-set semantics.
- No rollback of an already-written batch after a crash. Replay is the recovery
  path.
- Node applies the same operation list to a single writable `MYCS3` snapshot
  (`packed-residual-e8` or `packed-e8`) with one full save. It does not write a
  Python WAL.

## CLI

```bash
python -m mycelium batch demo.npz --file ops.json --json
python -m mycelium batch demo.npz \
  --ops '[{"op":"put","key":"a","vector":[0.1,0.2,0.3,0.4]},{"op":"delete","key":"b"}]'
```

`--file` and `--ops` are mutually exclusive. The JSON may be a list or an
object with an `items` list. Each operation is:

```json
{"op": "put", "key": "a", "vector": [0.1, 0.2], "payload": {"source": "x"}}
{"op": "delete", "key": "b"}
```

The result contains `written`, `deleted`, and `count`. Validation errors exit
`2`.

The Node CLI accepts the same file shape:

```bash
node integrations/vant/bin/mycelium-db.js batch demo.mycs --file ops.json --json
```

The receipt is `python -m experiments.write_batch_receipt`, which writes
`labs/data/write_batch_receipt.json` and checks Python WAL replay, Node batch
parity, and a Python import of the Node result.
