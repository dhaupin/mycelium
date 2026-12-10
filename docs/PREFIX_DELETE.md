# Prefix deletion and clear

`delete_prefix` removes a contiguous group of keys without listing every key
at the call site.

```python
db.delete_prefix("doc-")
db.delete_prefix("doc-", limit=100)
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

## CLI

```bash
python -m mycelium delete-prefix demo.npz --prefix doc-
python -m mycelium delete-prefix demo.npz --prefix doc- --limit 100 --json
python -m mycelium clear demo.npz --json
```

`delete-prefix` reports `prefix`, `deleted`, and `count`. `clear` reports
`deleted` and `count`. Invalid limits exit `2`.

## Node

```bash
node integrations/vant/bin/mycelium-db.js delete-prefix demo.mycs --prefix doc-
node integrations/vant/bin/mycelium-db.js clear demo.mycs --json
```

Node uses the same key order and limit rules, writes a full `MYCS3` snapshot,
and remains limited to single `packed-residual-e8` files.
