# E1: Node writes packed-e8 portable snapshots

```text
AGENT: mycelium-vant-bridge
BRANCH: vant/e1-node-base-write-20261211
PR: see branch
CONTRACT: snapshot
HYPOTHESIS: Node can load a Python-exported packed-e8 MYCS3, put/delete, and
  save it; Python reloads the result with identical keys, payloads, codec,
  code_nbytes, code bytes, and decoded vectors. packed-residual-e8 stays the
  default writer.
FIXTURE: labs/data/packed_e8_node/ (fixture.json, six Python MYCS3 files,
  node/ six Node-written MYCS3 files)
COMMAND: python -m experiments.packed_e8_node_write
  node --test tests/packed_e8_write.test.mjs
  python -m pytest -q tests/test_packed_e8_node_write.py
PYTHON: 6 cases (24/64/72 x 6/7), 8 records each, code_nbytes 19/22/49/57/56/65,
  48/48 receipt checks green
NODE: same 6 cases; count, keys, payloads, codec, code_nbytes, code sha256, and
  decoded float32 bytes equal Python after put/delete, delta append+tombstone,
  and CLI put/delete
VERDICT: parity
FILES: integrations/vant/lib/mycelium-snapshot.js,
  integrations/vant/bin/mycelium-db.js, integrations/vant/README.md,
  experiments/packed_e8_node_write.py, tests/packed_e8_write.test.mjs,
  tests/test_packed_e8_node_write.py, labs/data/packed_e8_node/,
  labs/data/packed_e8_node_write_receipt.json
NEXT: enable packed-e8 index publishing, or let the Node CLI init select
  packed-e8 explicitly without changing the default lane
```

## What changed

`MyceliumSnapshot` now encodes writes through one codec dispatcher. A
`packed-e8` manifest uses `encodeE8Base` with the manifest `bits`, `n_blocks`,
`center`, `scale`, `offset`, `mask`, and `code_nbytes`; a residual manifest keeps
the existing base+residual encoder. `save`, `addMany`, `append`, `deleteBulk`,
and delta replay accept both E8 lanes. `packed-d4` and unknown codecs still fail
closed, and `MyceliumSnapshot.create` still produces `packed-residual-e8`, so
new snapshots and the default lane are unchanged.

The Node CLI `writeSnapshot` uses the same `writableCodec` predicate, so `put`,
`put-many`, `delete`, `delete-many`, `update`, conditional writes, and `compact`
work on a packed-e8 file and report `codec: packed-e8` afterward.

## Evidence

`python -m experiments.packed_e8_node_write` exports one packed-e8 `MYCS3` per
case and records the Python reference. It then runs the Node CLI `delete` and
`put` on a copy and re-reads it with `mycelium.portable_reader`. The receipt
compares count, keys, payloads, codec, `code_nbytes`, code sha256, decoded
float32 sha256, and the Node `inspect` view:

| case | dim | bits | code_nbytes | Python file B | Node file B |
| --- | --- | --- | --- | --- | --- |
| d24_q6 | 24 | 6 | 19 | 790 | 822 |
| d24_q7 | 24 | 7 | 22 | 825 | 853 |
| d64_q6 | 64 | 6 | 49 | 1484 | 1483 |
| d64_q7 | 64 | 7 | 57 | 1556 | 1553 |
| d72_q6 | 72 | 6 | 56 | 1637 | 1621 |
| d72_q7 | 72 | 7 | 65 | 1719 | 1700 |

Each case deletes one record and appends one new record, so the file holds 8
records before and after; the byte delta is the recompressed manifest and
checksum, not a layout change.

`tests/packed_e8_write.test.mjs` is the Node side. It checks the Python fixture
first (exact decoded float32 bytes, not a tolerance), then mutates and saves,
then reloads and compares the expected Python codes byte for byte. It also
covers the delta journal (`append` + `deleteBulk` replay), the CLI path, a
flipped-checksum rejection, and the unchanged default codec.

`tests/test_packed_e8_node_write.py` re-reads the committed Node-written files
with Python, so the reverse direction is proven by plain `pytest` without Node
on the machine. It also reproduces the receipt and fixture byte for byte when
`node` is available.

## Broken case

Flipping the final SHA-256 byte of a packed-e8 snapshot is rejected with
`mycelium portable snapshot checksum mismatch`. Truncation and shard tamper
cases remain covered by the existing portable tests.

## Test runs

- `node --test tests/*.test.mjs`: 161 pass, 0 fail.
- `python -m pytest -q`: 489 passed, 9 skipped.
- `python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py`:
  6 tests OK.
