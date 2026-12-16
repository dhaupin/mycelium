---
permalink: codecs
layout: default
title: "Codec contract and registry"
description: "The codec registry contract, the scalar-int8 pilot, and the promotion bar a lane must clear before it becomes a default."
---

# Codec contract and registry

Status: active contract with one pilot codec. The D4/E8 codecs remain the
default. `scalar-int8` is registered but not a default lane.

Mycelium stores compact vector codes with a fixed byte width. The manifest names
the codec, and the reader dispatches through a registry instead of guessing
from the file name. This document defines the small contract a codec must meet
before it can be registered, and records the first non-lattice pilot.

## Registry

The registry is `mycelium/store/codec_registry.py`. `codecs.py` keeps the
historical import names.

| Codec id | Status | Shape |
| --- | --- | --- |
| `packed-d4` | stable | D4 blocks, packed at 2-8 bits per coordinate |
| `packed-e8` | stable | E8 base units plus parity, packed |
| `packed-residual-e8` | stable | E8 base plus packed residual; default for dimensions that are a multiple of 8 |
| `scalar-int8` | pilot | one signed int8 per dimension, per-dimension center/scale |

`e8_residual` is an alias for `packed-residual-e8` for old snapshots.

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
| `fit_arrays()` | return the flat fit arrays a snapshot stores |
| `load_fit(meta)` | restore the fit arrays from a manifest or snapshot |
| `describe()` | manifest metadata, including `codec` and `code_nbytes` |
| `encode(vector)` | `bytes` of exactly `nbytes` |
| `decode(code)` | finite `(dim,)` float array |
| `encode_batch` / `decode_batch` | batch forms; lattice codecs vectorize in chunks and must match scalar bytes |
| `compression_ratio` | versus float32 at the same dimension |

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

`scalar-int8` does not meet the default bar yet. It is a registry pilot.

## What is not here

- A curated third-party codec registry. The in-tree registry is the skeleton;
  an external package registry needs signing and a compatibility policy first.
- Vector transforms. Hadamard and other pre-rotations are lane properties, not
  codecs. See `docs/LANES.md` and `docs/FORMAT.md`.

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
