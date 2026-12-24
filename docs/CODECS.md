---
permalink: codecs
layout: default
title: "Codec contract and registry"
description: "The codec registry contract, scalar-int8 and high-recall pilots, and the promotion bar a lane must clear before it becomes a default."
---

# Codec contract and registry

Status: active contract with three pilot codecs (`scalar-int8`,
`packed-residual-e8-hp`, and `packed-residual-e8-e8`). The D4/E8 codecs remain
the default; no pilot is a default lane.

Mycelium stores compact vector codes with a fixed byte width. The manifest names
the codec, and the reader dispatches through a registry instead of guessing
from the file name. This document defines the small contract a codec must meet
before it can be registered, and records the current pilots.

## Registry

The registry is `mycelium/store/codec_registry.py`. `codecs.py` keeps the
historical import names.

| Codec id | Status | Shape |
| --- | --- | --- |
| `packed-d4` | stable | D4 blocks, packed at 2-8 bits per coordinate |
| `packed-e8` | stable | E8 base units plus parity, packed |
| `packed-residual-e8` | stable | E8 base plus packed residual; default for dimensions that are a multiple of 8 |
| `scalar-int8` | pilot | one signed int8 per dimension, per-dimension center/scale |
| `packed-residual-e8-hp` | pilot | E8 base plus packed scalar residual at 2-16 bits per coordinate |
| `packed-residual-e8-e8` | pilot | E8 base plus packed E8 lattice residual at 2-16 bits per coordinate |

`e8_residual` is an alias for `packed-residual-e8` for old snapshots.
`e8_residual_hp` and `e8_residual_e8` are aliases for the two high-recall
pilots.

When `compact=True` and no codec is named, a dimension that is a multiple of 8
uses `packed-residual-e8`; other dimensions that are a multiple of 4 use
`packed-d4`. A dimension that is not a multiple of 4 needs an explicit codec
such as the `scalar-int8` pilot.

```python
from mycelium.store.codecs import make_codec, registry_manifest

codec = make_codec("scalar-int8", 64)
registry_manifest()
```

`registry_manifest()` is the machine-readable list used by docs and tests. It
reports `codec`, `status`, `aliases`, and `notes`.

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

A codec that fits from a corpus declares its fit at the precision a snapshot
stores, `float32`, and encodes with it: the live codec and one restored from the
manifest must produce the same code bytes. Rounding up a scale keeps the fit
covering its training vectors, so a declared fit does not clip. See
`docs/FORMAT.md` and `labs/reports/T326_CODEC_FIT_PRECISION.md`.

`validate_codec(codec)` exercises the contract on a deterministic corpus. It
checks width, determinism, finite decode, fit-array presence, and that
`describe()` agrees with the object.

The lattice codecs process batch calls in chunks of 8192 vectors. The batch
path must produce byte-identical codes and exactly equal decoded arrays; a
faster batch path that changes either is a bug. Tests pin the chunk path,
clipped vectors, and the E8 parity tie. Compact WAL replay uses the same batch
decode, and the D4-PQ/E8-PQ indexes use batch encode/decode when they build or
reload. Receipt: `labs/data/t204_codec_batch.json`; report:
`labs/reports/T204_CODEC_BATCH.md`.

A manifest must fail closed on:

- an unknown codec id;
- a declared `n_blocks` that disagrees with the codec;
- a declared `code_nbytes` that disagrees with `nbytes`;
- fit arrays of the wrong shape;
- a code of the wrong width;
- non-finite input for codecs that claim finite-only input.

New codecs must reject non-finite input before encoding. The lattice codecs do
not check it directly; the store rejects non-finite vectors before calling a
codec. A follow-up should make the rejection explicit in every codec.

## Manifest example

```json
{
  "codec": "scalar-int8",
  "dim": 64,
  "bits": 8,
  "n_blocks": 64,
  "code_nbytes": 64,
  "fit": "per-dim-center-scale",
  "packing": "byte-per-dimension",
  "center": [0.01, -0.02, 0.0],
  "scale": [0.08, 0.07, 0.09]
}
```

The arrays are shown truncated. The real manifest has `dim` values in each.
`codec_from_metadata()` restores the codec and validates the declared width.

## Pilot: scalar int8

`scalar-int8` is the second codec family. Each dimension gets a center and a
scale, and each coordinate becomes one signed byte plus 128. A 64D vector is
64 bytes, so the compression ratio is 4x versus float32.

It is deliberately simple: byte order is irrelevant, decode is one multiply and
one add per dimension, and the format is easy to compare across languages. It
is a useful control against the lattice codecs, not a replacement. On a 64D
clustered corpus the D4/E8 codecs win at the same or smaller width; the pilot's
job is to prove the registry and parity path, not to win the benchmark.

Parity evidence:

- Python fixture: `labs/data/codec_golden/scalar_int8.json`
- Node/browser implementation: `shared/codec-core.js`
- Tests: `tests/test_codec_contract.py`, `tests/codec_golden.test.mjs`
- Snapshot round-trip: `MyceliumKV(..., compact_codec="scalar-int8")`

The fixture pins exact code bytes and decoded float32 bytes for 8D and 64D.
Python and Node must produce the same bytes before the codec can be promoted.

## Pilot: high-recall residual E8

The default residual lane stops at 8 residual bits. The precision shelf on real
corpora (20 Newsgroups LSA, sklearn digits, repository text) shows that the
next few bits are what move code-only ranking into the near-exact regime
without changing any existing codec or snapshot byte. Two opt-in codecs cover
that range:

| codec | residual | bytes at 64D | notes |
| --- | --- | ---: | --- |
| `packed-residual-e8-hp` | packed scalar, 2-16 bits | 133 B (6+10), 165 B (6+14), 181 B (6+16) | same layout family as `packed-residual-e8`: base code, packed residual, float32 per-vector residual scale trailer |
| `packed-residual-e8-e8` | packed E8 lattice, 2-16 bits | 134 B (6+10), 150 B (6+12), 182 B (6+16) | adds one parity bit per 8D residual block; about 10% lower MSE than the scalar residual at +1 B per 64D vector |

Widths are
`base_nbytes + ceil(dim * residual_bits / 8) + 4` for `packed-residual-e8-hp`
and
`base_nbytes + ceil((dim / 8) * (8 * residual_bits + 1) / 8) + 4` for
`packed-residual-e8-e8`. Both use the same E8 base fit (`base_center`,
`base_scale`) as the default lane. `describe()` also records `base_bits`,
`residual_bits`, `residual_mode`, `n_blocks`, `base_nbytes`, `residual_nbytes`,
`code_nbytes`, offsets, and masks.

They are opt-in only. Keep the existing default lane and existing snapshot
bytes unchanged:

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

Python CLI defaults the two high-recall codecs to 10 residual bits when
`--residual-bits` is omitted. Node CLI `init` accepts both codec ids and uses
the same 6+10 preset. In Python API calls, pass `residual_bits` explicitly so
the width is clear.

Measured shelf (full receipts in `labs/data/precision_shelf_t266_m7wwc.json`,
`labs/data/near_exact_holdout_t272_ca4bf.json`, and
`labs/data/algo_arena_t269_8atsd.json`):

- On 1,000 / 600 / 1,142 held-out queries from 20 Newsgroups, digits, and repo
text, 6+10 (133 B) had zero missed top-10 queries and recall@1 = 1.0 on all
three splits. 6+14 (165 B) also gave 100% exact ordered top-10 on those splits.
- On the larger 10,800-query multi-seed holdout, 6+14 (165 B) had zero missed
top-10 queries (10,800/10,800) but 6 exact-order swaps; 6+16 (181 B scalar,
182 B lattice) matched exact ordered top-10 on all 10,800 queries.
- Finite holdouts cannot prove a one-in-a-trillion miss rate. Zero misses over
10,800 queries has a 95% upper bound of about `3.4e-4`; code-only ranking also
cannot resolve exact score ties. Use exact rerank against original vectors
when the store keeps them.

Parity evidence:

- Python fixtures: `labs/data/codec_golden/packed_residual_e8_hp.json` and
  `labs/data/codec_golden/packed_residual_e8_e8.json`
- Node/browser implementation: `shared/codec-core.js` and
  `integrations/vant/lib/mycelium-snapshot.js`
- Rust implementation: `crates/mycelium-core/src/codec.rs` (`E8HPCodec`,
  `E8E8Codec`), snapshot dispatch in `format.rs`, manifest validation in
  `manifest.rs`, and WASM exports in `wasm.rs`. Golden and snapshot tests are in
  `crates/mycelium-core/tests/parity.rs`.
- Native PyO3 classes: `NativeE8HP` and `NativeE8E8` in
  `crates/mycelium-core/src/python.rs`; `mycelium/store/native.py` selects them
  and `mycelium/store/codec_hp.py` uses them in `auto`/`on`/`shadow` modes.
- Tests: `tests/test_0_5_codec_hp.py`, `tests/codec_hp.test.mjs`,
  `tests/test_0_5_codec_hp_node.py`, `tests/test_native_bridge.py`
- WASM execution: `experiments/rust_wasm_check.mjs` and
  `tests/wasm_high_recall.test.mjs` call the free functions and
  `WasmE8HP`/`WasmE8E8` structs against both high-recall golden fixtures;
  `tests/test_wasm_high_recall.py` guards that coverage and the pinned
  wasm-bindgen 0.2.130 CI step.
- Cross-runtime conformance: `experiments/conformance/golden/` includes
  `e8_hp_6_10` (`e8-hp.v1.d64.b8.q6.r10`) and `e8_e8_6_10`
  (`e8-e8.v1.d64.b8.q6.r10`); `tests/test_conformance.py` checks Python,
  Node, and browser parity against those frozen snapshots.
- Snapshot round-trip: `MyceliumDB(..., compact_codec=..., residual_bits=...)`
  across Python, Node, Rust, and native in `MYCS3` and `MYCS4` reads, with Node
  writing `MYCS3`.

Python, Node, Rust, and native agree byte-for-byte on golden vectors and
snapshot round trips. The two codecs have opt-in `LaneSpec` kernels (`e8-hp` and
`e8-e8`) with lane ids such as `e8-hp.v1.d64.b8.q6.r10` and
`e8-e8.v1.d64.b8.q6.r10`. `lane_block()` emits matching receipts in `MYCS3` and
`MYCS4` manifests and sharded portable exports. Both codecs stay pilots: they
are opt-in only and do not replace the default `packed-residual-e8` 6+5 lane.
Measured real-embedding and SIFT evidence, the T278 promotion gate result, and
the 6+10/6+14/6+16 width guide are in [HIGH_RECALL.md](/mycelium/high-recall),
`labs/data/high_recall_lane_evidence_t278_631v2.json`, and
`labs/data/high_recall_gate_t278_631v2.json`.

## Promotion bar

A pilot becomes a default only when all of these hold:

1. Golden vectors exist for at least two dimensions and both languages pass.
2. A snapshot written by one runtime loads in the other with the same vectors.
3. The multi-corpus holdout shows a win, or an honest trade-off, against the
   current default at the same byte width.
4. The codec has a documented failure mode for non-finite input, wrong width,
   and corrupt fit arrays.
5. `docs/FORMAT.md` names the manifest fields and the code width rule.
6. The promotion is recorded in the brain and the changelog.

`scalar-int8` and both high-recall codecs do not meet the default bar yet.
They are registry pilots; the default lane stays `packed-residual-e8` 6+5.
The high-recall codecs now have Rust/native parity and first-class opt-in lane
identities, but they still need promotion review before they can become a
default.

## Submit a codec

The complete walkthrough, with both tracks and exact commands, is
[Find and submit a codec or lane](/mycelium/codec-proposals). The short
version:

Two data-only tracks feed the registry. They use different JSON shapes, so pick
the one that matches the idea:

1. **A parameter lane on a registered codec.** Run
   `mycelium lane bench <lane-id> --profile fixed-384 --output /tmp/lane-result.json`
   (or the legacy `python -m experiments.lane_worker --lane <lane-id>`), then
   run `mycelium lane verify /tmp/lane-result.json` or validate it with
   `python -m experiments.lane_submit --result <result.json>`. The validator
   checks the canonical `LaneSpec` hash, corpus hash, code version, and metric
   ranges, and never runs the submitted command. Fixed profiles
   `fixed-64/128/384/768`, the optional `digits-64` holdout, and the `/lab`
   builder share hashes with Python. See [lanes](/mycelium/lanes) and
   `labs/LANE_DEFAULT.md`.
2. **A new codec, kernel, transform, or fit.** Start with a data-only proposal
   JSON that follows `schemas/algo_submission.schema.json` (example:
   `labs/data/algo_submission_example.json`). Optional `proposal_type`,
   `transform`, `transform_seed`, and `fit` fields select allowlisted arena
   studies; transforms are `identity`, `hadamard`, seeded `orthogonal`, seeded
   `permutation`, and `dct`; fits are `per-block-center-scale`,
   `coordinate-standardize`, `global-standardize`, and
   `per-block-standardize` (all arena-only fit studies). Check the JSON
   with `python -m experiments.algo_arena --check-submission <file>`, then open
   an issue with the `.github/ISSUE_TEMPLATE/codec_proposal.md` template. A new
   codec id cannot run in the arena until a maintainer implements it in-process
   and registers it. The issue validation workflow labels submissions
   `submission-valid`, `submission-invalid`, or `submission-needs-json`, labels
   valid negative-result issues `negative-result`, and never executes them.

A proposal is not a lane. The registry accepts reviewed in-process code with
tests, never an executable payload from a submission or manifest. The
[Algorithm arena](/mycelium/algorithms) describes the fixed corpora and the
submission shape. New codec authors can generate a starter package with
`python scripts/codec_scaffold.py --codec-id <id> --dim-multiple 8 --out /tmp/<name>`,
run the one-command pilot gate with
`python scripts/check_codec_pilot.py --package /tmp/<name> --json` (scaffold,
starter tests, golden fixture, Python/Node parity, fail-closed cases, registry
compatibility, and docs), and run the committed-fixture parity gate with
`python scripts/check_codec_parity.py --all --json`. Outside contributors use
their own report filename; a maintainer assigns a task key when the work lands.

### Pull request checklist for a new codec

A new codec enters as an opt-in pilot. A pull request that asks for a new codec
id should include:

- the codec class with `fit`, `encode`, `decode`, `describe`, and `fit_arrays`,
  which passes `validate_codec()` in the registry;
- a registry entry in `mycelium/store/codec_registry.py` with the codec id,
  aliases, `pilot` status, and notes;
- golden fixtures in `labs/data/codec_golden/` for at least two dimensions,
  with a Python test and the Node fixture test that pass
  `python scripts/check_codec_parity.py --all --json`;
- the Node and browser implementation in `shared/codec-core.js` and the
  generated `web/public/js/codec-core.js` copy (refresh it with
  `python -m experiments.build_web`), matching the Python codes and decoded
  float32 bytes;
- fail-closed tests for non-finite input, a wrong code width, a wrong
  `n_blocks` or `code_nbytes`, and corrupt fit arrays;
- the manifest fields and width rule in `docs/FORMAT.md`, plus a row in the
  registry table above;
- if the codec joins the Rust, native, or WASM readers, the matching
  `crates/mycelium-core` implementation and parity tests;
- a short note on the evidence, the byte cost, and the failure mode in the pull
  request.

The [promotion bar](#promotion-bar) below still decides whether a pilot can
become a default. It never rewrites an existing collection.

## What is not here

- A curated, signed external codec registry. The data-only proposal schema and
  deterministic arena in [Algorithm arena](/mycelium/algorithms) cover fair
  evaluation of ideas; executable third-party plugins and signing are still out
  of scope.
- Vector transforms. Hadamard and other pre-rotations are lane properties or
  data-only arena transform proposals, not codecs. See `docs/LANES.md`,
  [Algorithm arena](/mycelium/algorithms), and `docs/FORMAT.md`.

`MYCS3` keeps the frozen manifest string and fit arrays. `MYCS4` carries the
optional `codec_descriptor` `{id, version, params, digest}` and validates it in
both Python and Node. A descriptor still names an in-tree codec; it is not an
external plugin boundary.

## Multi-scale corpora

Every codec fits one center and scale per block for the whole corpus. A corpus
with two very different scales therefore has a choice: encode both scales with
one fit and lose the tight cluster, or refit when the distribution moves.
`packed-residual-e8` adds a per-vector residual scale, so a fresh fit covers
both scales well; `packed-d4` does not. Use residual E8 for mixed-scale data.
`packed-d4` remains the D4 lane for uniform-scale data and for dimensions that
are a multiple of 4 but not 8. A future `packed-d4-residual` would be a new
codec id with its own lane and Node decoder, not a silent change to `packed-d4`.

The fit receipt (`fit_generation`, `fit_sha256`, `fit_basis`, `saturation`,
`reconstruction`) is described in [LANES.md](/mycelium/lanes) and
[LANE_RECEIPT.md](/mycelium/lane-receipt).
