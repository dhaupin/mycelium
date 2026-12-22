# G7 receipt - the Godot 4.7.2 demo (2026-12-21)

`examples/godot/` was run against a real pack on Godot
`4.7.2.stable.official.ed1daf0bf`, headless, over HTTP Range.

Pack: `make_pack.py --ticks 300` (world `synmergia`, 601 keys, head tick 299,
165,320 bytes, `MYCS4`). Server: `examples/godot/serve.py` (HTTP/1.1, 206 per
range).

| run | ranges | bytes read | of pack | chain | head record | branches |
|---|---|---|---|---|---|---|
| `--chain=64 --playtests=3` | 146 | 62,787 | 38.0% | 64 ticks, 0 failures | 356 B | 3/3 restored |
| `--chain=1 --playtests=1` | 12 | 36,791 | 22.3% | 1 tick, 0 failures | 356 B | 1/1 restored |

What the numbers mean:

- **A record is ~350 bytes, not 165 KB.** The 22.3% floor of the minimal run is
  the DIRECTORY (record index + key blob: 601 keys), which a client reads once
  and caches. Every tick after that is one range.
- **The 38.0% of the full run is the chain check doing real work**: 64 tick
  records plus 3 branch writes and 3 restores. Reading the whole pack would be
  100%.
- **The chain verifies outside the writer.** The demo recomputes
  `sha256(canonical({actions_digest, prev_hash, state_hash, tick}))` per tick
  and walks `prev_hash` links; 64/64 matched, and the earlier inverted-link
  reading failed loudly (tick 298) before it was fixed, so the leg is not
  vacuous.
- **A branch is a save.** Each `branch-<n>.json` names a tick, its hash and its
  state hash; the restore fetched that tick's record over a range and matched
  both, 4/4.

Reproduce:

```bash
python examples/godot/make_pack.py --out /tmp/snapshot.mycs --ticks 300
python examples/godot/serve.py --file /tmp/snapshot.mycs --port 8768 &
godot --headless --path examples/godot --script res://demo.gd -- \
  --pack=http://127.0.0.1:8768/snapshot.mycs --world=synmergia \
  --playtests=3 --chain=64 --out=/tmp/receipt.json
```

`tests/test_examples_godot_demo.py` is the gate where a Godot binary exists
(`MYCELIUM_GODOT_BIN` or `godot` on PATH); it also flips one payload byte and
requires the demo to refuse.
