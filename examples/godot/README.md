# G7 - the Godot 4.7.2 demo

A Godot client that reads a `MYCS4` world ledger over HTTP **byte ranges**: it
never downloads the pack. It reads the fixed header, the section directory, the
manifest, the record index and the key blob (a directory, not the data), then
fetches one tick record per read, recomputes each tick's chain hash in
GDScript, and saves and restores a branch per playtest.

## Run it

```bash
# 1. build a demo pack (a 300-tick world ledger exported as MYCS4)
python examples/godot/make_pack.py --out /tmp/snapshot.mycs --ticks 300

# 2. serve it over HTTP Range
python examples/godot/serve.py --file /tmp/snapshot.mycs --port 8768 &

# 3. read it from Godot 4.7.2
godot --headless --path examples/godot --script res://demo.gd -- \
  --pack=http://127.0.0.1:8768/snapshot.mycs --world=synmergia \
  --playtests=3 --out=/tmp/receipt.json
```

`--chain=N` sets how many ticks the chain check walks (default 64).
`make_pack.py` and `serve.py` need `mycelium` importable (run from a mycelium
checkout, or set `PYTHONPATH` to it).

## What the receipt says

`--out` writes a JSON receipt and one `branch-<n>.json` per playtest next to
it: the file size, the keys, the head tick, the head record's byte size, the
chain leg (ticks checked, failures), the branches (tick, restored), and the
range count and bytes actually read.

## The law it demonstrates

- A `MYCS4` pack is random-access: a client needs the directory (record index +
  key blob) once, then one small range per record. On the 300-tick demo pack a
  tick record is ~350 bytes against a 165 KB pack.
- A tick's chain hash is reproducible OUTSIDE the engine that wrote it:
  `sha256(canonical({actions_digest, prev_hash, state_hash, tick}))`, with
  `canonical` = compact JSON, sorted keys. The demo recomputes every hash it
  reads and walks the links.
- A save is a branch: a small file naming a tick, its hash and its state hash.
  Restoring means fetching that tick's record over one range and matching both
  hashes - no full pack, no server round trip beyond the record.
