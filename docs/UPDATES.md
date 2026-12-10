# Partial updates

`MyceliumDB.update` changes part of a record without requiring a full
read-modify-write in the caller.

```python
db.update("doc-1", vector=new_vector)
db.update("doc-1", payload={"state": "ready"})
db.update("doc-1", merge_payload={"state": "ready", "attempts": 2})
```

- `vector` replaces the stored vector.
- `payload` replaces the payload.
- `merge_payload` shallow-merges an object into the current payload. Nested
  objects are replaced, not recursively merged; `None` values are stored as
  null.
- At least one of `vector`, `payload`, or `merge_payload` is required.
  `payload` and `merge_payload` are mutually exclusive.
- A missing key returns `False`. With `create=True`, a vector is required; the
  initial payload is `{}` plus any `merge_payload`, or the given `payload`.
- Merging into a non-object payload raises `TypeError`.
- The check and write run under the database writer lock. The write is a normal
  `put` WAL record, so replay and reopen see the final record.

`update` is not a compare-and-set. Use `compare_and_set` when the write must
depend on the previous state.

## CLI

```bash
python -m mycelium update demo.npz --key doc-1 --vector '[0.1, 0.2, 0.3, 0.4]'
python -m mycelium update demo.npz --key doc-1 \
  --merge-payload '{"state":"ready","attempts":2}' --json
python -m mycelium update demo.npz --key doc-2 --vector '[0.4, 0.3, 0.2, 0.1]' \
  --merge-payload '{"state":"new"}' --create --json
```

A missing key without `--create` is a successful command with
`updated: false`. Invalid combinations, a bad merge object, or a create without
`--vector` exit `2`.

## Node

```bash
node integrations/vant/bin/mycelium-db.js update demo.mycs --key doc-1 \
  --merge-payload '{"state":"ready"}' --json
node integrations/vant/bin/mycelium-db.js update demo.mycs --key doc-2 \
  --vector '[0.4,0.3,0.2,0.1]' --create --json
```

Node follows the same merge, create, and miss rules and writes a full `MYCS3`
snapshot. It stays limited to single `packed-residual-e8` files.
