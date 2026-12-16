---
permalink: prefix-delete
layout: default
title: "Prefix deletion and clear"
description: "delete_prefix removes a contiguous group of keys without listing every key at the call site."
---

# Prefix deletion and clear

`delete_prefix` removes a contiguous group of keys without listing every key
at the call site. `delete_range` removes a half-open key interval.

```python
db.delete_prefix("doc-")
db.delete_prefix("doc-", limit=100)
db.delete_range("doc-0010", "doc-0020")
db.delete_range("doc-0010")
db.delete_range(None, "doc-0010")
db.clear()
```

- Keys are selected by `str.startswith(prefix)` and deleted in key order.
- `limit` deletes at most that many keys, starting with the smallest key.
  It must be a positive integer.
- An empty prefix selects every key. `clear()` is equivalent to
  `delete_prefix("")`.
- The selected keys are deleted through one `delete_many` WAL frame. Replay
  and reopen therefore see the whole deletion, or none of it.
- A prefix with no matches returns `0` and writes no WAL frame.
- `delete_prefix` requires the writer lock and rejects read-only handles.

## Key ranges

`delete_range(start=None, end=None)` selects keys in `[start, end)`: `start` is
inclusive and `end` is exclusive. Either bound may be omitted. Both omitted is
an error; use `clear()` to delete everything. A non-string bound is an error.
The selected keys are deleted through one `delete_many` WAL frame. No matches
writes no frame.

`scan` uses the same exclusive upper bound through its `before` argument; see
[SCAN.md](/mycelium/scan).

## CLI

```bash
python -m mycelium delete-prefix demo.npz --prefix doc-
python -m mycelium delete-prefix demo.npz --prefix doc- --limit 100 --json
python -m mycelium delete-range demo.npz --start doc-0010 --end doc-0020 --json
python -m mycelium delete-range demo.npz --start doc-0010 --json
python -m mycelium clear demo.npz --json
```

`delete-prefix` reports `prefix`, `deleted`, and `count`. `delete-range` reports
`start`, `end`, `deleted`, and `count`. `clear` reports `deleted` and `count`.
Invalid limits or a range with no bounds exit `2`.

## Node

```bash
node integrations/vant/bin/mycelium-db.js delete-prefix demo.mycs --prefix doc-
node integrations/vant/bin/mycelium-db.js delete-range demo.mycs --start doc-0010 --end doc-0020 --json
node integrations/vant/bin/mycelium-db.js clear demo.mycs --json
```

Node uses the same key order and limit rules and writes a full `MYCS3` snapshot
for single-file `packed-residual-e8` or `packed-e8` files; D4 is read-only there.
