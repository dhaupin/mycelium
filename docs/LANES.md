# Geometry lanes and model changes

Mycelium is not locked to E8 as a system. The current Node snapshot writer is
E8-specific, but the Python store and the wire manifest already separate the
embedding, index, codec, and snapshot layers.

## What is actually selected

| layer | current options | stored where |
| --- | --- | --- |
| embedding model | any model producing a fixed-dimension vector | outside the DB; caller supplies vectors |
| vector index | `flat`, `d4`, `d4pq`, `e8pq`, `ivf`, `e8ivf` | `index` in the `.npz` manifest |
| compact codec | packed E8 residual (`base_bits`, `residual_bits`); packed D4 also exists in Python | `compact` metadata in `.npz`; `codec`/params in `MYCS3` |
| snapshot container | `MYCS3` (SHA-256), `MYCS2`, `MYCS1` | magic + manifest |

`MyceliumKV` chooses the index and codec at creation time. `MyceliumDB` passes
those options through, so two databases can use different lanes today.

## Adding a geometry

A lane needs a codec object with a small, stable contract:

- `fit(vectors)` — learn centers/scales or any lane parameters
- `encode(vector) -> bytes` — fixed-width code
- `decode(code) -> vector` — reconstruction
- `nbytes`, `dim`, and a codec id plus parameters for the manifest

The manifest should carry the codec id and every parameter needed to decode.
The reader dispatches on that id through a registry. Unknown ids fail closed;
they never guess a decoder. New lanes get a new codec id and a new DB/collection
rather than silently changing an existing one.

The Node reader currently implements E8 only. A new lane can either be ported to
Node or read through the Python sidecar. That is a deployment choice, not a
format lock-in.

## Changing models

An embedding model defines the vector space. Swapping models means:

1. Re-embed the corpus into the new dimension/space.
2. Create a new DB or collection for the new model.
3. Keep the old collection until the new one passes recall tests.
4. Do not compare vectors or codes across model versions; their distances are
   not meaningful.

The lattice codec does not know which model produced a vector. Its constraints
are dimensional: D4 blocks need multiples of 4, E8 blocks need multiples of 8,
and flat/IVF lanes are more flexible. A 384D MiniLM embedding and a 384D
TF-IDF+SVD embedding can share a lane but not a semantic space.

## Why E8 is the current default

E8 is the densest 8D lattice, the parity bit fits the D8-plus-parity form, and
the packed E8 residual gave lower error than D4 at a similar byte count
(`labs/LAWS.md`, T8/T12). It is a good default, not a requirement.

## Current state (T32)

The registry is live. `packed-residual-e8` remains the default; `packed-d4` is
the second lane. `MYCS3` carries `codec` plus parameters, Node dispatches both
decoders, and unknown codecs fail closed. Node still writes only E8; D4 is
read-only there. Python can now write `MYCD3` puts/tombstones; Node reads and
compacts them.

At 256 x 64D, E8 is 93 bytes per code and 0.026 MB; D4 is 48 bytes and 0.015 MB.
Both return the same top-1 in Python and Node.

## Lane search and leaderboard

The lane program is now explicit: `CodecSpec` (kernel, fit, quantizer, residual,
packing) composes with `SearchSpec` (flat/ADC/IVF/graph, candidate budget) into a
`LaneProfile`. The leaderboard ranks profiles on a Pareto frontier; promotion to
the default requires conformance, fixed-corpus benchmarks, review, and a release.
See `labs/CODEC_SEARCH.md` and `labs/PRD.md`.

## Lane specs and the first sweep (T33)

`mycelium/store/lane_spec.py` now gives lanes a canonical, data-only identity:
kernel, dimension, block, bits, fit, and packing. `experiments/lane_sweep.py`
runs conformance before metrics, caches by spec/corpus hash, and emits a Pareto
frontier. The first 56-candidate E8/D4 sweep has 15 frontier lanes; transform,
layout, and permutation axes are intentionally excluded from this first pass.
