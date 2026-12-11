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

## Public and private lanes

A lane is the whole recipe: codec plus search policy. Its publication scope is
therefore lane-level too:

- **public** — the recipe may travel in a portable manifest. Built-in lanes are
  public.
- **private** — the owner has not released the lane. Local reads, writes, and
  compaction work normally, but `export` refuses to write a portable snapshot
  until the owner explicitly releases the lane.

Search is part of the lane, so a private lane can hide its search policy as well
as its codec. `LaneSpec` carries both halves:

```python
from mycelium import LaneSpec, SearchSpec

lane = LaneSpec(
    "e8", 64, 6, 5,
    search=SearchSpec(policy="ivf", candidate_budget=128, nprobe=8, rerank="exact"),
    visibility="private",
)
lane.lane_id()   # e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact.private
```

The default search is `flat`, and public is the default scope. Both are omitted
from canonical JSON so every existing public codec-only hash stays stable.

Private is publication control, not encryption. A local private snapshot still
contains the fitted centers, scales, and any lane parameters needed to decode
it. Do not treat that file as a secret. If the data itself must stay secret,
encrypt the file or keep it off shared storage.

The scope is recorded in three places:

- `LaneSpec.visibility` (canonical JSON includes it only for private lanes);
- `lane_visibility` in the local snapshot, covering the index and codec;
- `lane_visibility` in the `MYCS3` manifest.

Releasing is an explicit action:

```bash
mycelium init private.npz --dim 64 --lane-visibility private
# ... use it locally ...
mycelium export private.npz private.mycs --release-lane
```

`--release-lane` publishes the recipe in that exported file. It does not change
the local database, and it does not charge, register, or upload anything. Old
private databases stay private until their owner exports them with the flag.

A private lane can also be released in Python:

```python
private = LaneSpec("e8", 64, 6, 5, visibility="private")
public = private.release()          # new spec hash, public visibility
assert private.spec_hash() != public.spec_hash()
```

The rule is deliberately local-first: no account, no license check, no paid
private tier, and no server call. Publishing is the user's choice.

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
kernel, dimension, block, bits, fit, packing, transform, search policy, and
visibility. `experiments/lane_sweep.py`
runs conformance before metrics, caches by spec/corpus hash, and emits a Pareto
frontier. The first 56-candidate E8/D4 sweep has 15 frontier lanes; transform,
layout, and permutation axes are intentionally excluded from this first pass.
