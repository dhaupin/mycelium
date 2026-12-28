---
permalink: lanes
layout: default
title: "Geometry lanes and model changes"
description: "Mycelium is not locked to E8 as a system; a LaneSpec carries the codec, search policy, visibility, and fit lifecycle."
---

# Geometry lanes and model changes

Mycelium is not locked to E8. The Node snapshot library reads and writes all
six registered codecs, while the Python store and wire manifest separate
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
At or above that count it uses `e8ivf` when dim is divisible by 8, `ivf` when
divisible by 4, and `flat` otherwise. It picks about one list per 4,096
vectors (cap 256) and probes about 9% (floor 4): at 1M that is `nlist=244`,
`nprobe=23`; at 100k `nlist=24`, `nprobe=4`. The resolved index is stored in
the snapshot, so reopening never silently changes it; override with `index=`,
`nlist=`, and `nprobe=` (or `mycelium init --nlist` / `--nprobe`).

## Adding a geometry

A lane needs a codec object with a small, stable contract:

- `fit(vectors)`: learn centers/scales or any lane parameters
- `encode(vector) -> bytes`: fixed-width code
- `decode(code) -> vector`: reconstruction
- `nbytes`, `dim`, and a codec id plus parameters for the manifest

The manifest carries the codec id and every parameter needed to decode. The
reader dispatches through a registry; unknown ids fail closed and never guess.
New lanes use a new codec id and a new DB/collection, never a silent change.
See [CODECS.md](/mycelium/codecs) for the registry and promotion bar
(`scalar-int8` is the first pilot), [Find and submit a codec or
lane](/mycelium/codec-proposals) for the submission path, the
[PR checklist](/mycelium/codecs#submit-a-codec), and
[ALGORITHMS.md](/mycelium/algorithms) for the arena.

Node reads and writes all six registered codecs: `packed-residual-e8`,
`packed-e8`, `packed-d4`, the `scalar-int8` pilot, and the two opt-in
high-recall codecs `packed-residual-e8-hp` and `packed-residual-e8-e8`. A new
lane can either be ported to Node or read through the Python sidecar. That is
a deployment choice, not a format lock-in.

## Public and private lanes

A lane is codec plus search policy, and its publication scope is lane-level:

- **public**: the codec recipe may travel in a portable manifest. Built-in
  lanes are public.
- **private**: local reads, writes, and compaction work normally, but `export`
  refuses a portable snapshot until the owner explicitly releases the lane.

Search identity is part of the lane, so a private lane can carry a non-default
search policy without publishing it. `SearchSpec` is identity and validation
metadata, not a runtime query plan; `MYCS3` does not carry `SearchSpec` yet.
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
codec. `lane_block()` emits the same lane id, canonical spec, and `spec_hash` as
`LaneSpec`; snapshots record it in the `lane` manifest field and shards
propagate it. The lane edge validator and receipt parser accept both kernels
with the same canonical hashing. Existing `d4`/`e8` ids, hashes, and the default
stay unchanged; the built-in 56-lane sweep grid stays `d4`/`e8`, and
high-recall lanes stay opt-in.

`KERNEL_TABLE` (`mycelium/store/lane_spec.py`) owns each kernel's block, family,
codec, bit ranges, and high-recall flag; `LaneSpec`, `lane_block()`,
`select_lane()`, and CLI codec/kernel choices derive from it. Edge functions
mirror the fields, validation, lane-id parsing, and canonical hashing in
`web/functions/api/lanes/_lane.js`, so a new kernel updates one table per
runtime.

Private is publication control, not encryption: a local private snapshot still
contains fitted centers, scales, and decode parameters. Do not treat it as a
secret; encrypt the file or keep it off shared storage if the data is secret.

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
export. The search half stays local until the portable format has a search
section. It never changes the local database, charges, registers, or uploads;
old private databases stay private until their owner exports with the flag.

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
`public/`, records `released_from`, and removes the private directory. It never
opens a database, exports a snapshot, or mutates a collection. Releasing a
public entry fails closed. Catalog records are data only and are verified
against their stored hash on read.

CLI:

```bash
mycelium lane-add ./lanes --spec '{"kernel":"e8","dim":64,"base_bits":6,"residual_bits":5,"visibility":"private"}'
mycelium lane-list ./lanes --json
mycelium lane-show ./lanes e8.v1.d64.b8.q6.r5.private --json
mycelium lane-release ./lanes e8.v1.d64.b8.q6.r5.private --json
```

The catalog is a local index, not a registry: it does not upload, resolve remote
lanes, or enforce a license. A future remote catalog can reuse the record
format; it is not part of this slice.

## Adaptive lane selection

`mycelium/lane_select.py` chooses a measured lane for a dimension and budget
from Pareto rows in `labs/data/lane_real_report.json` (or an explicit report).
Opt-in high-recall rows from `labs/data/high_recall_lane_evidence_t278_631v2.json`
stay hidden unless the caller sets `include_high_recall=True`, `near_exact=True`,
`kernel="e8-hp"`/`"e8-e8"`, or `min_recall >= 0.999`; `include_high_recall=True`
chooses only high-recall rows, never `d4`/`e8`. Selection never trains,
benchmarks, or invents metrics.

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
- `kernel`: `d4`, `e8`, `e8-hp`, or `e8-e8`. The default report has `d4`/`e8`
  rows; high-recall rows load from the T278 evidence report and return with
  `--high-recall` (`include_high_recall=True`), `--near-exact`,
  `min_recall >= 0.999`, or an explicit high-recall kernel.

Preferences: `bytes`, `recall`, `mse`, `balanced`, and `latency`. The index
recommendation is heuristic: `flat` for small dimensions, `d4pq`/`e8pq` for
larger ones, `ivf`/`e8ivf` for `latency`; the E8 family (`e8`, `e8-hp`, `e8-e8`)
recommends `e8pq`/`e8ivf`, `d4` recommends `d4pq`/`ivf` (override with
`index=`). The codec is always a measured lane; the index is advisory until the
planner can measure index-specific recall on the same corpus.

Selection fails closed when no measured lane satisfies the constraints, when
the dimension has no report rows, or when a preference or index is unknown.

## Changing models

An embedding model defines the vector space. To swap models: re-embed the
corpus in the new dimension/space, create a new DB or collection, keep the old
one until the new passes recall tests, and never compare vectors or codes
across model versions. The lattice codec does not know the model; its
constraints are dimensional (D4 blocks need multiples of 4, E8 blocks multiples
of 8, flat/IVF lanes are flexible). A 384D MiniLM and a 384D TF-IDF+SVD
embedding can share a lane but not a semantic space.

## Vetting a lane

A lane recall claim must be measured on the artifact its readers use: the
exported `MYCS3` through `open_portable()`, or the Node reader. An open
writable DB scans the original vectors, so its recall is exact and cannot fail.
Check `db.stats()["scanned"]`: `"vectors"` is the live store, `"codes"` is the
decoded artifact. To measure the honest read without exporting, use
`db.search(query, k=5, source="codes")` after a flush.

## Fit lifecycle (T95)

A lane is fitted once, on first use; later appends encode against the existing
center/scale (refitting every append would make writes quadratic). A corpus
that moves to a new scale is clipped silently unless the caller asks for a
refit. The store records a fit receipt and gives explicit control:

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

`fit_policy="refit"` refits before encoding the new batch, so those vectors
are never clipped. A later `db.refit()` re-encodes the in-memory corpus, but
after reopen the store has only decoded vectors: `refit()` then records
`fit_basis="decoded"` and cannot recover clipped vectors. Pass `vectors=` with
the originals when available.

On a two-scale corpus (200 vectors at `N(0.05, 0.05)`, 200 at `N(1.0, 0.005)`,
dim 8), `packed-residual-e8` reaches about 0.976 recall@5 after a full fit versus
0.516 after a stale fit. `packed-d4` stays around 0.43 even after a full fit
with no saturation, the case the reconstruction metric exposes. Use residual E8
for mixed-scale corpora; a per-vector base scale would not fix D4's offset from
the global center, and a true fix is a new D4 residual codec.

## Why E8 is the current default

E8 is the densest 8D lattice, the parity bit fits the D8-plus-parity form, and
the packed E8 residual gave lower error than D4 at a similar byte count
(`labs/LAWS.md`, T8/T12). It is a good default, not a requirement.

## Current state

The codec registry is live. `packed-residual-e8` is the default for dimensions
divisible by 8; `packed-d4` is the default for other dimensions divisible by 4.
`MYCS3` carries `codec` plus parameters, `lane_visibility`, and the optional
lane receipt (`lane`, `space`, `fit_generation`, `fit_sha256`, `fit_basis`,
`saturation`, `reconstruction`). `MYCS4` is the opt-in section-directory
container for ranged reads (see [FORMAT.md](/mycelium/format)). Portable shard
manifests carry the same `lane` and `space`, and Python/Node reject a shard
whose lane hash or space disagrees with the top manifest or neighbours. Node
writes all six registered codecs and fails closed on unknown ids; Python writes
`MYCD3` puts/tombstones and Node reads and compacts them. `LaneSpec` includes
`SearchSpec` and visibility; the store still selects its index separately.

At 256 x 64D, E8 is 93 bytes per code (0.026 MB) and D4 is 48 bytes (0.015 MB);
both return the same top-1 in Python and Node.

## Lane search and leaderboard

`LaneSpec` is the canonical data-only identity (codec fields, `SearchSpec`
policy/candidate budget/nprobe/rerank, visibility); `CodecSpec` and
`LaneProfile` are design vocabulary in `labs/CODEC_SEARCH.md`, not runtime
classes. `experiments/lane_sweep.py` runs conformance before metrics, caches by
spec/corpus hash, and emits a Pareto frontier; the first 56-candidate E8/D4
sweep has 15 frontier lanes with transform/layout/permutation axes excluded.
Default promotion needs conformance, fixed-corpus benchmarks, review, and a
release (see `labs/CODEC_SEARCH.md`, `labs/PRD.md`).

## Lane frontier

{% include live-frame.html id="lanes" %}

The frame is generated from committed lane receipts. It shows the default
stable lane next to measured frontier candidates on one holdout; the receipts
remain the authority.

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

`mycelium lane bench` defaults to legacy `synthetic-64` and keeps its historical
hash and metrics. Shared profiles `fixed-64`, `fixed-128`, `fixed-128-lg`,
`fixed-384`, and `fixed-768` use one generator and hash in Python and the
browser builder. `digits-64` is an optional scikit-learn holdout and fails
closed with install guidance when missing; `uci-iris-8`, `uci-wine-16`, and
`uci-cancer-32` are public UCI holdouts bundled with the base package. For a
pinned grid with signed receipts, see [FORAGE.md](/mycelium/forage). `/lab` runs
the sweep, filters rows, and builds one lane on a fixed profile with a
matching data-only export. `mycelium lane verify` rebuilds the profile and
compares deterministic metrics without executing the submitted `command`.

The default compute bench runs the `flat` and `exact` search profiles: `flat`
searches decoded candidates and `exact` searches raw transformed candidates;
other policies fail closed there. `--backend store` also supports `ivf` and
`graph` with exact rerank (see [CODEC_PROPOSALS.md](/mycelium/codec-proposals)).
The `experiments.lane_worker` and `experiments.lane_submit` scripts remain
available, and the experiment worker accepts `--profile` and `--verify`.
