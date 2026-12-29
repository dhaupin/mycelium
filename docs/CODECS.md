---
permalink: codecs
layout: default
title: "Codec contract and registry"
description: "The codec registry contract, scalar-int8 and high-recall pilots, and the promotion bar a lane must clear before it becomes a default."
---

# Codec contract and registry

Status: active contract with three pilot codecs (`scalar-int8`, `packed-residual-e8-hp`, and
`packed-residual-e8-e8`). D4/E8 codecs remain the default; no pilot is a default lane.

Codes have fixed byte width. The manifest names the codec and the reader dispatches through a registry,
never the file name. This page defines the codec contract and records the current pilots.

## Registry

The registry is `mycelium/store/codec_registry.py`; `codecs.py` keeps the historical import names.

| Codec id | Status | Shape |
| --- | --- | --- |
| `packed-d4` | stable | D4 blocks, packed at 2-8 bits per coordinate |
| `packed-e8` | stable | E8 base units plus parity, packed |
| `packed-residual-e8` | stable | E8 base plus packed residual; default for dimensions that are a multiple of 8 |
| `scalar-int8` | pilot | one signed int8 per dimension, per-dimension center/scale |
| `packed-residual-e8-hp` | pilot | E8 base plus packed scalar residual at 2-16 bits per coordinate |
| `packed-residual-e8-e8` | pilot | E8 base plus packed E8 lattice residual at 2-16 bits per coordinate |

`e8_residual` is an alias for `packed-residual-e8` for old snapshots; `e8_residual_hp` and
`e8_residual_e8` alias the two high-recall pilots.

When `compact=True` and no codec is named, a dimension that is a multiple of 8 uses
`packed-residual-e8`; other dimensions that are a multiple of 4 use `packed-d4`. A dimension that is not
a multiple of 4 needs an explicit codec such as the `scalar-int8` pilot.

```python
from mycelium.store.codecs import make_codec, registry_manifest

codec = make_codec("scalar-int8", 64)
registry_manifest()
```

`registry_manifest()` is the machine-readable list used by docs and tests; it reports `codec`, `status`,
`aliases`, and `notes`.

## Contract

A codec is an object with:

| Member | Meaning |
| --- | --- |
| `codec_id` | stable manifest id |
| `dim` | vector dimension |
| `nbytes` | exact code width in bytes |
| `fit(vectors)` | learn any center/scale state from an `(N, dim)` array |
| `fit_arrays()` | return the flat fit arrays a snapshot stores, rounded to the declared precision |
| `load_fit(meta)` | restore the fit arrays from a manifest or snapshot |
| `describe()` | manifest metadata, including `codec` and `code_nbytes`; its fit fields match `fit_arrays()` |
| `encode(vector)` | `bytes` of exactly `nbytes` |
| `decode(code)` | finite `(dim,)` float array |
| `encode_batch` / `decode_batch` | batch forms; lattice codecs vectorize in chunks and must match scalar bytes |
| `compression_ratio` | versus float32 at the same dimension |

A codec fitted from a corpus declares its fit at the snapshot precision (`float32`) and encodes with it,
so live and restored codecs produce identical bytes. Rounding a scale up keeps the fit covering its
training vectors and prevents clipping. See `docs/FORMAT_PORTABLE.md` and
`labs/reports/T326_CODEC_FIT_PRECISION.md`.

`validate_codec(codec)` checks width, determinism, finite decode, fit-array presence, and that
`describe()` agrees with the object.

Lattice codecs process batch calls in chunks of 8192 vectors; batched codes and decoded arrays must be
byte-identical to scalar calls. Tests pin the chunk path, clipped vectors, and the E8 parity tie. Compact
WAL replay uses the same batch decode, and D4-PQ/E8-PQ indexes use batch encode/decode on build or
reload. Receipt: `labs/data/t204_codec_batch.json`; report: `labs/reports/T204_CODEC_BATCH.md`.

A manifest must fail closed on:

- an unknown codec id;
- a declared `n_blocks` that disagrees with the codec;
- a declared `code_nbytes` that disagrees with `nbytes`;
- fit arrays of the wrong shape;
- a code of the wrong width;
- non-finite input for codecs that claim finite-only input.

New codecs must reject non-finite input before encoding. All current codecs reject it explicitly, and the
store also rejects non-finite vectors before calling them.

## Manifest example

```json
{"codec": "scalar-int8", "dim": 64, "bits": 8, "n_blocks": 64,
 "code_nbytes": 64, "fit": "per-dim-center-scale",
 "packing": "byte-per-dimension", "center": [0.01, -0.02, 0.0],
 "scale": [0.08, 0.07, 0.09]}
```

The arrays are shown truncated. The real manifest has `dim` values in each. `codec_from_metadata()`
restores the codec and validates the declared width.

## Pilot: scalar int8

`scalar-int8` gives each dimension a center and scale and stores one signed byte plus 128, so a 64D
vector is 64 bytes (4x compression versus float32). Byte order is irrelevant, decode is one multiply and
add per dimension, and it is easy to compare across languages. It is a control against the lattice
codecs, not a replacement: on a 64D clustered corpus D4/E8 win at the same or smaller width, and the
pilot proves the registry and parity path.

Parity evidence:

- Python fixture: `labs/data/codec_golden/scalar_int8.json`
- Node/browser implementation: `shared/codec-core.js`
- Tests: `tests/test_codec_contract.py`, `tests/codec_golden.test.mjs`
- Snapshot round-trip: `MyceliumKV(..., compact_codec="scalar-int8")`

The fixture pins exact code bytes and decoded float32 bytes for 8D and 64D. Python and Node must produce
the same bytes before the codec can be promoted.

## Pilot: high-recall residual E8

The default residual lane stops at 8 residual bits. On real corpora (20 Newsgroups LSA, sklearn digits,
repository text), the next few bits move code-only ranking into the near-exact regime without changing
existing codecs or snapshot bytes. Two opt-in codecs cover that range:

| codec | residual | bytes at 64D | notes |
| --- | --- | ---: | --- |
| `packed-residual-e8-hp` | packed scalar, 2-16 bits | 133 B (6+10), 165 B (6+14), 181 B (6+16) | same layout family as `packed-residual-e8`: base code, packed residual, float32 per-vector residual scale trailer |
| `packed-residual-e8-e8` | packed E8 lattice, 2-16 bits | 134 B (6+10), 150 B (6+12), 182 B (6+16) | adds one parity bit per 8D residual block; about 10% lower MSE than the scalar residual at +1 B per 64D vector |

Widths are `base_nbytes + ceil(dim * residual_bits / 8) + 4` for `packed-residual-e8-hp` and
`base_nbytes + ceil((dim / 8) * (8 * residual_bits + 1) / 8) + 4` for `packed-residual-e8-e8`. Both use
the same E8 base fit (`base_center`, `base_scale`) as the default lane. `describe()` also records
`base_bits`, `residual_bits`, `residual_mode`, `n_blocks`, `base_nbytes`, `residual_nbytes`,
`code_nbytes`, offsets, and masks.

They are opt-in only. Keep the existing default lane and existing snapshot bytes unchanged:

```python
from mycelium import MyceliumDB

with MyceliumDB.open(
    "near.npz",
    dim=64,
    compact=True,
    compact_codec="packed-residual-e8-hp",
    residual_bits=10,
) as db:
    db.put("doc", vector)
```

```bash
mycelium init near.npz --dim 64 --codec packed-residual-e8-hp --residual-bits 10
```

Python CLI defaults the two high-recall codecs to 10 residual bits when `--residual-bits` is omitted.
Node CLI `init` accepts both codec ids and uses the same 6+10 preset. In Python API calls, pass
`residual_bits` explicitly so the width is clear.

Measured shelf (full receipts in `labs/data/precision_shelf_t266_m7wwc.json`,
`labs/data/near_exact_holdout_t272_ca4bf.json`, and `labs/data/algo_arena_t269_8atsd.json`):

- On 1,000 / 600 / 1,142 held-out queries from 20 Newsgroups, digits, and repo text, 6+10 (133 B) had zero
  missed top-10 queries and recall@1 = 1.0 on all three splits. 6+14 (165 B) also gave 100% exact ordered
  top-10 on those splits.
- On the larger 10,800-query multi-seed holdout, 6+14 (165 B) had zero missed top-10 queries
  (10,800/10,800) but 6 exact-order swaps; 6+16 (181 B scalar, 182 B lattice) matched exact ordered top-10
  on all 10,800 queries.
- Finite holdouts cannot prove a one-in-a-trillion miss rate. Zero misses over 10,800 queries has a 95%
  upper bound of about `3.4e-4`; code-only ranking also cannot resolve exact score ties. Use exact rerank
  against original vectors when the store keeps them.

Parity evidence:

- Python fixtures: `labs/data/codec_golden/packed_residual_e8_hp.json`,
  `labs/data/codec_golden/packed_residual_e8_e8.json`; Node/browser: `shared/codec-core.js`,
  `integrations/vant/lib/mycelium-snapshot.js`.
- Rust: `crates/mycelium-core/src/codec.rs` (`E8HPCodec`, `E8E8Codec`), snapshot dispatch in `format.rs`,
  validation in `manifest.rs`, WASM exports in `wasm.rs`, and golden/snapshot tests in
  `crates/mycelium-core/tests/parity.rs`.
- Native PyO3: `NativeE8HP`/`NativeE8E8` in `crates/mycelium-core/src/python.rs`; `mycelium/store/native.py`
  selects them and `mycelium/store/codec_hp.py` uses them in `auto`/`on`/`shadow` modes.
- Tests: `tests/test_0_5_codec_hp.py`, `tests/codec_hp.test.mjs`, `tests/test_0_5_codec_hp_node.py`,
  `tests/test_native_bridge.py`.
- WASM: `experiments/rust_wasm_check.mjs` and `tests/wasm_high_recall.test.mjs` call free functions and
  `WasmE8HP`/`WasmE8E8` against both golden fixtures; `tests/test_wasm_high_recall.py` guards coverage and
  the pinned wasm-bindgen 0.2.130 CI step.
- Conformance: `experiments/conformance/golden/` includes `e8_hp_6_10` (`e8-hp.v1.d64.b8.q6.r10`) and
  `e8_e8_6_10` (`e8-e8.v1.d64.b8.q6.r10`); `tests/test_conformance.py` checks Python, Node, and browser
  parity.
- Snapshot round-trip: `MyceliumDB(..., compact_codec=..., residual_bits=...)` across Python, Node, Rust,
  and native in `MYCS3`/`MYCS4` reads (Node writes `MYCS3`).

Python, Node, Rust, and native agree byte-for-byte on golden vectors and snapshot round trips. Both codecs
have opt-in `LaneSpec` kernels (`e8-hp`, `e8-e8`, e.g. `e8-hp.v1.d64.b8.q6.r10`); `lane_block()` emits
matching receipts in `MYCS3`/`MYCS4` manifests and sharded exports. They stay opt-in pilots and do not
replace the default `packed-residual-e8` 6+5 lane. Real-embedding and SIFT evidence, the T278 promotion
gate, and the 6+10/6+14/6+16 width guide are in [HIGH_RECALL.md](/mycelium/high-recall),
`labs/data/high_recall_lane_evidence_t278_631v2.json`, and `labs/data/high_recall_gate_t278_631v2.json`.

## Promotion bar

A pilot becomes a default only when all of these hold:

1. Golden vectors exist for at least two dimensions and both languages pass.
2. A snapshot written by one runtime loads in the other with the same vectors.
3. The multi-corpus holdout shows a win, or an honest trade-off, against the current default at the same
   byte width.
4. The codec has a documented failure mode for non-finite input, wrong width, and corrupt fit arrays.
5. `docs/FORMAT_PORTABLE.md` names the manifest fields and `docs/FORMAT_CODECS.md` the code width rule.
6. The promotion is recorded in the brain and the changelog.

`scalar-int8` and both high-recall codecs do not meet the default bar yet. They stay registry pilots and
the default stays `packed-residual-e8` 6+5; the high-recall codecs have Rust/native parity and opt-in lane
identities but still need promotion review.

## Submit a codec

The full walkthrough (both tracks, exact commands, profiles, arena fields, and issue labels) is
[Find and submit a codec or lane](/mycelium/codec-proposals). Two data-only tracks feed the registry:

1. **A parameter lane on a registered codec.** Run
   `mycelium lane bench <lane-id> --profile fixed-384 --output /tmp/lane-result.json`, then
   `mycelium lane verify /tmp/lane-result.json` (or legacy
   `python -m experiments.lane_worker --lane <lane-id>` and
   `python -m experiments.lane_submit --result <result.json>`). The validator checks the canonical
   `LaneSpec` hash, corpus hash, code version, and metric ranges, and never runs the submitted command.
2. **A new codec, kernel, transform, or fit.** Follow `schemas/algo_submission.schema.json` (example
   `labs/data/algo_submission_example.json`), check it with
   `python -m experiments.algo_arena --check-submission <file>`, then open an issue with
   `.github/ISSUE_TEMPLATE/codec_proposal.md`. A new codec id cannot run in the arena until a maintainer
   implements and registers it in-process; issue validation labels submissions without executing them.

A proposal is not a lane. The registry accepts reviewed in-process code with tests, never executable
payloads from submissions or manifests. Generate a starter package with
`python scripts/codec_scaffold.py --codec-id <id> --dim-multiple 8 --out /tmp/<name>`, run
`python scripts/check_codec_pilot.py --package /tmp/<name> --json`, and run
`python scripts/check_codec_parity.py --all --json`. Outside contributors use their own report filename; a
maintainer assigns a task key when the work lands.

### Pull request checklist for a new codec

A new codec enters as an opt-in pilot. A pull request for a new codec id should include:

- the codec class with `fit`, `encode`, `decode`, `describe`, and `fit_arrays`, passing `validate_codec()`
  in the registry;
- a registry entry in `mycelium/store/codec_registry.py` with codec id, aliases, `pilot` status, and notes;
- golden fixtures in `labs/data/codec_golden/` for at least two dimensions, with a Python test and Node
  fixture test that pass `python scripts/check_codec_parity.py --all --json`;
- the Node/browser implementation in `shared/codec-core.js` and generated `web/public/js/codec-core.js`
  copy (refresh with `python -m experiments.build_web`), matching Python codes and decoded float32 bytes;
- fail-closed tests for non-finite input, wrong code width, wrong `n_blocks` or `code_nbytes`, and corrupt
  fit arrays;
- manifest fields in `docs/FORMAT_PORTABLE.md` and the width rule in `docs/FORMAT_CODECS.md`, plus a row in the registry table above;
- if joining Rust, native, or WASM readers, the matching `crates/mycelium-core` implementation and parity
  tests;
- a short note in the pull request on evidence, byte cost, and failure mode.

The [promotion bar](#promotion-bar) decides whether a pilot can become a default; it never rewrites an
existing collection.

## What is not here

- A curated, signed external codec registry. The data-only proposal schema and deterministic arena in
  [Algorithm arena](/mycelium/algorithms) cover fair evaluation of ideas; executable third-party plugins
  and signing are still out of scope.
- Vector transforms. Hadamard and other pre-rotations are lane properties or data-only arena transform
  proposals, not codecs. See `docs/LANES.md`, [Algorithm arena](/mycelium/algorithms), and `docs/FORMAT_CODECS.md`.
- Code-domain ADC. A lookup-table scan over packed D4 units is exact and reads 8x fewer bytes (640,000 vs
  5,120,000 at 10k codes), but it is slower than decoding once and using BLAS: 4,439 ms in numpy and 509 ms as a
  scalar C kernel against 34.15 ms for the decoded matrix. The scan is compute-bound, not byte-bound, so a table
  lookup only wins with a vectorized kernel. Measured at `d4.v1.d64.b4.q8` on SIFT-PCA64; source: the
  [`adc-d4-64` thread](https://github.com/CreadevOrg/theorums/tree/main/threads/mycelium-db/adc-d4-64).

`MYCS3` keeps the frozen manifest string and fit arrays. `MYCS4` carries the optional `codec_descriptor`
`{id, version, params, digest}` and validates it in both Python and Node. A descriptor still names an
in-tree codec; it is not an external plugin boundary.

## Multi-scale corpora

Every codec fits one center and scale per block for the whole corpus, so mixed-scale data must either use
one fit and lose the tight cluster or refit when the distribution moves. `packed-residual-e8` adds a
per-vector residual scale and covers both scales; `packed-d4` does not. Use residual E8 for mixed-scale
data. `packed-d4` remains for uniform-scale data and dimensions that are multiples of 4 but not 8. A future
`packed-d4-residual` would be a new codec id with its own lane and Node decoder, not a silent change.

The fit receipt (`fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, `reconstruction`) is described
in [LANES.md](/mycelium/lanes) and [LANE_RECEIPT.md](/mycelium/lane-receipt).
