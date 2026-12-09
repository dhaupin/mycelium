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
`code_nbytes`, and file bytes. A shard set with a missing file should fail
closed.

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
| shard file bytes | 5020 / 3735 / 4052 / 5132 | same |
| portable bytes | 17939 | - |
| load / search | - | 6.0 ms / 4.7 ms |

All 21 checks pass. The distance delta is float32-rounding noise: Node decodes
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

## Additional observation: a mixed-lane shard is accepted

Swapping in `shard-002.mycs` from the 6+5 export and updating its manifest
`sha256`, `codec`, and `code_nbytes` (93) makes `ShardedSnapshot.load` succeed.
It reports `code_nbytes` 93 on one shard and 101 on the other three, and the
global top-10 still matches the 7+5 baseline at recall 1.0, because every
`MYCS3` is self-describing and decodes correctly on its own. The manifest lane
is therefore not enforced across the shard set: a mis-promoted shard is accepted
silently instead of failing closed. No numeric drift was observed here, but the
check is missing.

## Scope and limits

- Synthetic clustered fixture, one seed (49); not real embeddings.
- Read/fanout only; Node does not write the 7+5 lane.
- Missing shard is the designated broken case; truncation and checksum flips
  are already covered by the non-sharded T75 probe and the T38 shard tests.
- Python verifies per shard with `load_portable`; manifest-level validation is
  computed in the probe because no Python portable-shard reader exists.

## Follow-up

- Reject a portable shard set whose per-shard `codec`/`code_nbytes` disagree
  with each other or with the manifest entry, in `ShardedSnapshot.load`.
