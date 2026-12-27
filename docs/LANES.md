---
permalink: lanes
layout: default
title: "Geometry lanes and model changes"
description: "Mycelium is not locked to E8 as a system; a LaneSpec carries the codec, search policy, visibility, and fit lifecycle."
---

# Geometry lanes and model changes

Mycelium is not locked to E8 as a system. The current Node snapshot writer is
E8-specific, but the Python store and the wire manifest already separate the
embedding, index, codec, and snapshot layers.

## What is actually selected

| layer | current options | stored where |
| --- | --- | --- |
| embedding model | any model producing a fixed-dimension vector | outside the DB; caller supplies vectors |
| vector index | `auto`, `flat`, `d4`, `d4pq`, `e8pq`, `ivf`, `e8ivf`; optional `graph` (faiss HNSW) | resolved `index` and `index_mode` in the `.npz` manifest |
| compact codec | `packed-residual-e8` (`base_bits`, `residual_bits`), base `packed-e8`, and `packed-d4`; opt-in `packed-residual-e8-hp` and `packed-residual-e8-e8`; `scalar-int8` is a registry pilot | `compact` metadata in `.npz`; `codec`/params in `MYCS3`; contract in [CODECS.md](/mycelium/codecs) |
| snapshot container | `MYCS3` (SHA-256, default), `MYCS4` (opt-in section directory), `MYCS2`, `MYCS1` | magic + manifest |

`MyceliumKV` chooses the index and codec at creation time. `MyceliumDB` passes
those options through, so two databases can use different lanes today. The
optional `graph` lane needs `mycelium-db[graph]` and is documented in
[GRAPH.md](/mycelium/graph).

`auto` is the default. A new store stays exact (`flat`) below 50,000 vectors.
At or above that count it uses `e8ivf` for dimensions divisible by 8, `ivf` for
dimensions divisible by 4, and stays `flat` for other dimensions. The auto
profile picks about one list per 4,096 vectors, capped at 256 lists, and probes
about 9% of them, with a floor of four probes. At 1M that is `nlist=244`,
`nprobe=23`; at 100k it is `nlist=24`, `nprobe=4`. The resolved index is written to the snapshot; reopening
an existing database does not silently change its stored index. Pass `index=`,
`nlist=`, and `nprobe=` to override the profile. `mycelium init` exposes the same
tuning as `--nlist` and `--nprobe`.

## Adding a geometry

A lane needs a codec object with a small, stable contract:

- `fit(vectors)`: learn centers/scales or any lane parameters
- `encode(vector) -> bytes`: fixed-width code
- `decode(code) -> vector`: reconstruction
- `nbytes`, `dim`, and a codec id plus parameters for the manifest

The manifest should carry the codec id and every parameter needed to decode.
The reader dispatches on that id through a registry. Unknown ids fail closed;
they never guess a decoder. New lanes get a new codec id and a new DB/collection
rather than silently changing an existing one. The registry and its promotion
bar are in [CODECS.md](/mycelium/codecs); `scalar-int8` is the first pilot. The
submission path starts with [Find and submit a codec or
lane](/mycelium/codec-proposals); the pull request checklist is in
[CODECS.md](/mycelium/codecs#submit-a-codec) and the arena is in
[ALGORITHMS.md](/mycelium/algorithms).

Node reads and writes all six registered codecs: `packed-residual-e8`,
`packed-e8`, `packed-d4`, the `scalar-int8` pilot, and the two opt-in
high-recall codecs `packed-residual-e8-hp` and `packed-residual-e8-e8`. A new
lane can either be ported to Node or read through the Python sidecar. That is
a deployment choice, not a format lock-in.

## Public and private lanes

A lane is the whole recipe: codec plus search policy. Its publication scope is
therefore lane-level too:

- **public**: the codec recipe may travel in a portable manifest. Built-in
  lanes are public. `SearchSpec` is not in `MYCS3` yet.
- **private**: the owner has not released the lane. Local reads, writes, and
  compaction work normally, but `export` refuses to write a portable snapshot
  until the owner explicitly releases the lane.

Search identity is part of the lane, so a private lane can carry a non-default
search policy without publishing it. `SearchSpec` is identity and validation
metadata today, not a runtime query plan, and `MYCS3` does not carry it yet.
`LaneSpec` carries both halves:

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

The two opt-in high-recall codecs have first-class lane kernels. Their ids use
the new kernels with the same `v1`, dimension, block, base bits, and residual
bits fields:

```python
LaneSpec("e8-hp", 64, 6, 10).lane_id()
# e8-hp.v1.d64.b8.q6.r10
LaneSpec("e8-e8", 64, 6, 10).lane_id()
# e8-e8.v1.d64.b8.q6.r10
```

Both kernels accept 2-16 residual bits and map to the matching high-recall
codec. `lane_block()` emits the same lane id, canonical spec, and `spec_hash`
as `LaneSpec`; snapshots record that block in the `lane` manifest field, and
sharded portable manifests propagate it to every shard. The lane edge
validator and receipt parser accept both kernels with the same canonical
hashing. Existing `d4` and `e8` ids, hashes, and the default lane remain
unchanged. The built-in 56-lane sweep grid stays `d4`/`e8`; high-recall lanes
are opt-in, not default candidates.

One kernel table (`KERNEL_TABLE` in `mycelium/store/lane_spec.py`) owns each
kernel's block, family, codec, base/residual bit ranges, and high-recall flag.
`LaneSpec`, `lane_block()`, `select_lane()`, and the CLI codec and kernel
choices derive from that table. The edge functions use one JavaScript table in
`web/functions/api/lanes/_lane.js` for the same fields, validation, lane-id
parsing, and canonical hashing, so adding the next kernel updates one table per
runtime.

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

`--release-lane` publishes the codec recipe and `lane_visibility` in that
exported file. The search half stays local until the portable format grows a
search section. It does not change the local database, and it does not charge,
register, or upload anything. Old private databases stay private until their
owner exports them with the flag.

A private lane can also be released in Python:

```python
private = LaneSpec("e8", 64, 6, 5, visibility="private")
public = private.release()          # new spec hash, public visibility
assert private.spec_hash() != public.spec_hash()
```

The rule is deliberately local-first: no account, no license check, no paid
private tier, and no server call. Publishing is the user's choice.

## Local lane catalog

`LaneCatalog` keeps lane specs in two directories, `private/` and `public/`.
Each lane is one directory named by its lane id and holds a `lane.json` with the
spec, its canonical hash, visibility, and optional metadata. Reads check
`private/` first, then `public/`.

```python
from mycelium.lane_catalog import LaneCatalog
from mycelium import LaneSpec

catalog = LaneCatalog("./lanes")
catalog.add(LaneSpec("e8", 64, 6, 5, visibility="private"), {"owner": "me"})
catalog.list()          # private entries first, then public
catalog.release("e8.v1.d64.b8.q6.r5.private", {"note": "ship"})
```

Release writes the public spec (no `.private` suffix, new hash) under
`public/`, records `released_from` in metadata, and removes the private
directory. It never opens a database, exports a snapshot, or mutates a source
collection. A public entry is already released; releasing it again fails closed.
Catalog records are data only and are verified against their stored hash on
read.

CLI:

```bash
mycelium lane-add ./lanes --spec '{"kernel":"e8","dim":64,"base_bits":6,"residual_bits":5,"visibility":"private"}'
mycelium lane-list ./lanes --json
mycelium lane-show ./lanes e8.v1.d64.b8.q6.r5.private --json
mycelium lane-release ./lanes e8.v1.d64.b8.q6.r5.private --json
```

The catalog is a local index, not a registry. It does not upload, resolve
remote lanes, or enforce a license. A future remote catalog can reuse the same
record format, but it is not part of this slice.

## Adaptive lane selection

`mycelium/lane_select.py` chooses a measured lane for a dimension and budget.
It reads the Pareto rows from `labs/data/lane_real_report.json` by default, or a
report passed explicitly. It also loads opt-in high-recall rows from
`labs/data/high_recall_lane_evidence_t278_631v2.json` when that file exists.
Those rows stay hidden unless the caller uses `include_high_recall=True` or
`near_exact=True`, asks for `kernel="e8-hp"`/`"e8-e8"`, or sets
`min_recall >= 0.999`. `include_high_recall=True` chooses only high-recall
rows, so it never returns a `d4` or `e8` row. It does not train, benchmark, or
invent metrics at selection time.

```python
from mycelium import select_lane

choice = select_lane(64, min_recall=0.95, max_bytes=80, prefer="balanced")
print(choice.lane_id, choice.index, choice.metrics)
# d4.v1.d64.b4.q8 d4pq {...}
```

```bash
mycelium lane-recommend --dim 64 --min-recall 0.95 --max-bytes 80 --json
mycelium lane-recommend --dim 64 --kernel e8 --prefer latency
mycelium lane-recommend --dim 64 --near-exact --json
mycelium lane-recommend --dim 64 --high-recall --json
mycelium lane-recommend --dim 64 --high-recall --prefer recall --json
```

See [HIGH_RECALL.md](/mycelium/high-recall) for the measured 6+10, 6+14, and
6+16 width guide and when the extra byte for `e8-e8` is worth it.

Filters:

- `max_bytes`: maximum `bytes_per_code`;
- `min_recall`: minimum measured `recall_at_10` (or `self_hit` for the
  synthetic sweep);
- `max_mse`: maximum reconstruction error;
- `kernel`: `d4`, `e8`, `e8-hp`, or `e8-e8`. The default measured report
  contains `d4` and `e8` rows; opt-in high-recall rows are loaded from the T278
  evidence report and are returned only when the caller uses `--high-recall`
  (`include_high_recall=True`), `--near-exact`, `min_recall >= 0.999`, or an
  explicit high-recall kernel. `--high-recall` alone picks a high-recall row.

Preferences: `bytes`, `recall`, `mse`, `balanced`, and `latency`. The index
recommendation is a heuristic: `flat` for small dimensions, `d4pq`/`e8pq` for
larger ones, and `ivf`/`e8ivf` for `latency`. The E8 family (`e8`, `e8-hp`,
and `e8-e8`) recommends `e8pq`/`e8ivf`; `d4` recommends `d4pq`/`ivf`. Pass
`index=` to override it.
The selected codec is always a measured lane; the index is advisory until the
planner can measure index-specific recall on the same corpus.

Selection fails closed when no measured lane satisfies the constraints, when
the dimension has no report rows, or when a preference or index is unknown.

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

## Vetting a lane

A lane recall claim must be measured on the artifact its readers use: the
exported `MYCS3` through `open_portable()`, or the Node reader. An open
writable DB scans the original vectors, so its recall is exact and cannot fail.
Check `db.stats()["scanned"]`: `"vectors"` is the live store, `"codes"` is the
decoded artifact. To measure the honest read without exporting, use
`db.search(query, k=5, source="codes")` after a flush.

## Fit lifecycle (T95)

A lane is fitted once, when the codec is first used. Appends after that encode
against the existing center/scale. That is deliberate: refitting on every append
would make writes quadratic. It also means a corpus that moves to a new scale is
clipped silently unless the caller asks for a refit.

The store now records a fit receipt and gives the caller explicit control:

- `fit_generation` increments on every `refit()`. `fit_sha256` hashes the
  float32 center/scale arrays. Both are separate from `lane_id`/`spec_hash`:
  the lane names the recipe, the generation names the fit of that recipe.
- `fit_basis` says whether the fit was measured on original vectors
  (`"original"`), decoded vectors (`"decoded"`), a mix (`"mixed"`), or no
  vectors (`"empty"`).
- `saturation` counts coordinates that the fit would clamp. `reconstruction`
  reports RMSE, mean relative L2 error, and max absolute error against the
  original vectors. Saturation alone is not enough: a D4 fit that spans two
  scales can clip nothing and still reconstruct poorly.
- `fit_policy` controls a write that the current fit does not cover:
  `"warn"` (default, once per generation), `"refit"` (refit before encoding),
  `"error"` (fail before writing), or `"ignore"`. The default threshold is 1%
  of the incoming batch's coordinates; set `fit_saturation_threshold=0` to
  warn on any clipped coordinate.

Order matters. `fit_policy="refit"` refits before the new batch is encoded, so
the new vectors are never clipped. A later `db.refit()` can re-encode the
in-memory corpus, but after a reopen the store has only decoded vectors. In that
case `refit()` records `fit_basis="decoded"` and cannot recover vectors that the
old fit already clipped. Pass `vectors=` with the originals when they are still
available.

On a two-scale corpus (200 vectors at `N(0.05, 0.05)` and 200 at
`N(1.0, 0.005)`, dimension 8), `packed-residual-e8` reaches about 0.976
recall@5 after a full fit, while a stale fit reaches about 0.516. `packed-d4`
stays around 0.43 even after a full fit and reports no saturation; that is the
case the reconstruction metric exists to expose. Use residual E8 for mixed-scale
corpora. A per-vector base scale on D4 would not fix the offset from the global
center; a true fix is a new D4 residual codec, not a change to `packed-d4`.

## Why E8 is the current default

E8 is the densest 8D lattice, the parity bit fits the D8-plus-parity form, and
the packed E8 residual gave lower error than D4 at a similar byte count
(`labs/LAWS.md`, T8/T12). It is a good default, not a requirement.

## Current state

The codec registry is live. `packed-residual-e8` remains the default for
dimensions that are a multiple of 8; `packed-d4` is the second lane and the
default for other dimensions that are a multiple of 4. `MYCS3` carries `codec`
plus parameters, `lane_visibility`, and the optional lane receipt (`lane`,
`space`, `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`,
`reconstruction`). `MYCS4` is the opt-in section-directory container for ranged
reads; see [FORMAT.md](/mycelium/format). A portable shard manifest carries the
same `lane` and `space`, and Python and Node reject a shard whose lane hash or
space disagrees with the top manifest or its neighbours. Node dispatches and
writes all six registered codecs and fails closed on an unknown id.
Python writes `MYCD3` puts/tombstones; Node reads and compacts them. `LaneSpec`
identity now includes `SearchSpec` and visibility; the store still selects its
index separately, so `SearchSpec` is not a runtime query plan yet.

At 256 x 64D, E8 is 93 bytes per code and 0.026 MB; D4 is 48 bytes and 0.015 MB.
Both return the same top-1 in Python and Node.

## Lane search and leaderboard

The lane program uses `LaneSpec` as the canonical data-only identity. It carries
the codec fields, `SearchSpec` (policy, candidate budget, nprobe, rerank), and
visibility. `CodecSpec` and `LaneProfile` are design vocabulary in
`labs/CODEC_SEARCH.md`, not separate runtime classes. The leaderboard ranks
specs on a Pareto frontier; promotion to the default requires conformance,
fixed-corpus benchmarks, review, and a release. See `labs/CODEC_SEARCH.md` and
`labs/PRD.md`.

## Lane frontier

{% include live-frame.html id="lanes" %}

The frame is generated from committed lane receipts. It shows the default
stable lane next to measured frontier candidates on one holdout. The receipts
remain the authority; this page only displays them.

## Lane specs and the first sweep (T33)

`mycelium/store/lane_spec.py` now gives lanes a canonical, data-only identity:
kernel, dimension, block, bits, fit, packing, transform, search policy, and
visibility. `experiments/lane_sweep.py`
runs conformance before metrics, caches by spec/corpus hash, and emits a Pareto
frontier. The first 56-candidate E8/D4 sweep has 15 frontier lanes; transform,
layout, and permutation axes are intentionally excluded from this first pass.

## Bench, verify, and submit a lane

The installed package includes the contributor commands:

```bash
mycelium lane bench e8.v1.d64.b8.q6.r5 --profile fixed-384 --output /tmp/lane-result.json
mycelium lane verify /tmp/lane-result.json
mycelium lane submit /tmp/lane-result.json
mycelium lane profiles
mycelium lane profiles --check
```

`mycelium lane profiles` lists every named profile and its pinned corpus digest.
`--check` rebuilds them and exits non-zero when a digest moved; a profile that
needs an optional dependency is reported as skipped instead of failing the
audit.

`mycelium lane bench` defaults to the legacy `synthetic-64` profile and keeps
its historical hash and metrics. Shared fixed profiles `fixed-64`, `fixed-128`, `fixed-128-lg`,
`fixed-384`, and `fixed-768` use one generator and hash in Python and the
browser builder. `digits-64` is an optional real holdout from scikit-learn and
fails closed with install guidance when it is missing. `uci-iris-8`,
`uci-wine-16`, and `uci-cancer-32` are public UCI holdouts bundled with the base
package. To run a pinned grid of lane specs and write signed receipts, see
[FORAGE.md](/mycelium/forage). The browser lab at `/lab`
can run the sweep, filter the rows, and build one lane on a fixed profile with
a matching data-only export. `mycelium lane verify` rebuilds the profile and
compares deterministic metrics without executing the submitted `command`.

The `flat` and `exact` search profiles run in the bench: `flat` searches
decoded candidates and `exact` searches raw transformed candidates. Other
`SearchSpec` policies remain identity metadata for store operations and fail
closed in the bench. The `experiments.lane_worker` and
`experiments.lane_submit` scripts remain available, and the experiment worker
accepts `--profile` and `--verify`.
