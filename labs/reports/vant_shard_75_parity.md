# Vant bridge T49: 7+5 E8 portable shard parity probe

Date: 2026-12-09
Agent: mycelium-vant-bridge
Branch: `vant/shard75-20261209`
Contract: shard (manifest + per-shard `MYCS3` fanout)

## Hypothesis

Python's `ShardedDB.export_portable` writes a 4-shard manifest plus four `MYCS3`
files on the promotion lane `e8.v1.d64.b8.q7.r5`. Node's `ShardedSnapshot`
should read that manifest and merge the same global top-10 as Python's
per-shard portable readers, agreeing on count, keys, payloads, checksum, codec,
`code_nbytes`, and file bytes. A shard set with a missing file or a shard from a
different lane should fail closed.

## Reproduce

```bash
python -m experiments.vant_shard_75_parity
python -m pytest -q tests/test_vant_shard_75_parity.py
```

Fixture: 128 x 64D, 8 clusters, seed 49, 4 shards, 7+5 E8 (101 B/code).
Queries: rows 0, 17, 63, 111, one midpoint, one jittered row.

## Result: parity

| field | Python | Node |
| --- | --- | --- |
| count | 128 | 128 |
| shards | 4 (37 / 25 / 28 / 38) | 4 (same) |
| codec | packed-residual-e8 | packed-residual-e8 |
| base / residual bits | 7 / 5 | 7 / 5 |
| code_nbytes | 101 | 101 |
| checksum | sha256 per shard | sha256 per shard |
| file `sha256` | equals manifest `sha256` | equals manifest `sha256` |
| codes `sha256` | equal per shard | equal per shard |
| keys / payloads | equal, same order | equal, same order |
| global top-10 ids (6 queries) | baseline | identical |
| top-10 distance delta | - | max 1.13e-06 |
| shard file bytes | 5022 / 3735 / 4056 / 5131 | same |
| portable bytes | 17944 | - |
| load / search | - | 4.8 ms / 2.2 ms |

All 22 checks pass. The distance delta is float32-rounding noise: Node decodes
codes into a `Float32Array` and sums squared L2 in double precision; Python
decodes the same codes into float64. Decoding round-trip error against the
original vectors is 1.6e-05, so the merged ranking is not an artifact of a
mis-read code layout.

Python also fans out over the same decoded shards and reports
`recall_vs_live = 1.0` against the live 7+5 database. The live store searches
pre-quantization vectors, so this is a quantization reference, not a language
comparison; the language comparison is portable-vs-portable above.

## Broken case: missing shard

Removing `shard-002.mycs` from a copy of the export makes Node throw
`missing shard: .../shard-002.mycs` and exit non-zero. Python still reads the
remaining three files individually, which is expected: Python has no
portable-shard manifest reader, so the manifest layer is Node-only.

## Broken case: mixed-lane shard is rejected

Swapping in `shard-002.mycs` from the 6+5 export and updating its manifest
`sha256`, `codec`, and `code_nbytes` (93) is now rejected. `ShardedSnapshot.load`
throws before search:

```text
shard lane mismatch: shard-002.mycs has base_bits=6 but manifest
storage.compact_bits=7; re-export every shard from one ShardedDB lane
```

The guard checks every shard's `codec`, `code_nbytes`, `base_bits`, and
`residual_bits` against the manifest entry, against `manifest.storage`
(`compact_codec`, `compact_bits`, `residual_bits`), and against the other
shards. Any disagreement fails closed. D4 shards expose `bits` instead of
`base_bits`/`residual_bits`; that field is checked the same way when present.
The committed report records `broken.wrong_lane.rejected = true` and
`checks.mixed_lane_rejected = true`.

## Scope and limits

- Synthetic clustered fixture, one seed (49); not real embeddings.
- Read/fanout only; Node does not write the 7+5 lane.
- Missing shard and mixed-lane shard are the designated broken cases;
  truncation and checksum flips are covered by the non-sharded T75 probe and
  the T38 shard tests.

## Follow-up

- None for this contract. The lane guard is covered by
  `tests/test_vant_shard_lane_guard.py` and the regenerated T49 report.
