# Vant bridge T75: 7+5 E8 lane parity probe

Date: 2026-12-09
Agent: mycelium-vant-bridge
Branch: `vant/75-parity-20261209`
Contract: snapshot (7+5 E8) plus batch append and tombstone delete

## Hypothesis

A 7+5 E8 snapshot (`e8.v1.d64.b8.q7.r5`, 101 B/code) exported by Python and read
by Node should agree on count, keys, payloads, top-k, checksum, codec,
`code_nbytes`, and file size; Node should append a batch, tombstone-delete ids,
and compact back to a `MYCS3` that Python reads identically.

## Reproduce

```bash
python -m experiments.vant_75_parity
python -m pytest -q tests/test_vant_75_parity.py tests/test_packed_e8.py
```

Fixture: 128 x 64D, seed 75, lane `e8.v1.d64.b8.q7.r5`. The probe writes a
temporary Python `MYCS3`, runs `integrations/vant/demo/parity-75.js`, then reads
both Node outputs back with `mycelium.portable_reader`.

## Result: parity

Baseline read (Python export -> Node):

| field | Python | Node |
| --- | --- | --- |
| count | 128 | 128 |
| codec | packed-residual-e8 | packed-residual-e8 |
| code_nbytes | 101 | 101 |
| checksum | sha256 | sha256 |
| file bytes | 15047 | 15047 |
| codes sha256 | equal | equal |
| top-5 ids (2 queries) | equal | equal |

Batch write, tombstone delete, compact (Node -> disk -> Python):

| field | Python | Node |
| --- | --- | --- |
| count | 132 | 132 |
| codec / code_nbytes | packed-residual-e8 / 101 | same |
| checksum | sha256 | sha256 |
| file bytes | 15444 | 15444 |
| codes sha256 | equal | equal |
| keys / payloads | equal | equal |
| top-5 ids | equal | equal |
| tombstones absent | true | true |

Delta replay before compaction: 8 puts + 5 tombstones (one ghost key) -> 13
records, 5 deletes, 2918 bytes; Python and Node both return 132 keys with the
four real deleted ids and the ghost absent. Python re-encodes the appended
vectors and reproduces Node's codes exactly.

Broken cases: a file truncated by 8 bytes and a code byte flipped before the
SHA-256 are both rejected by Node (`truncated mycelium portable snapshot`,
`mycelium portable snapshot checksum mismatch`) and by Python's reader.

## Bug found and fixed

The probe first reported drift: Python decoded its own 7+5 export with a
self-distance of 0.871 while Node decoded the same code bytes at 3.2e-05.
`codec_from_metadata` loaded the manifest's flattened `base_center` as shape
`(64,)`, but `PackedE8Codec.decode` indexes `center[block]` and expects
`(n_blocks, 8)`. Every coordinate in a block used one scalar center, so keys and
top-1 still looked right but vectors were wrong. This also affected
`load_portable` and `MyceliumKV.from_portable` for any E8 snapshot.

Fix: reshape `base_center` to `(n_blocks, 8)` and `base_scale` to `(n_blocks,)`
in `mycelium/store/codecs.py`. After the fix the report is `parity` on all 30
checks and the self-distance is ~1e-5. Regression tests:
`tests/test_packed_e8.py::test_codec_from_metadata_roundtrips_e8_residual` and
`tests/test_vant_75_parity.py`.

## Scope and limits

- Synthetic fixture, one seed (75); not real embeddings.
- One broken case pair (truncation, checksum flip); no missing-shard case.
- Node does not write the D4 lane; only the E8 lane is reversed.
