# DECISIONS

Short architecture decision records. Format: context, decision, consequences.

## ADR-1 - D4 over Z4

Context: we need a 4D lattice for vector keys.
Decision: use D4 (even-sum integer lattice), not Z4.
Why: D4 is the densest 4D lattice; at equal density its normalized second
moment is about 8.6% lower; its Voronoi cell is the 24-cell, giving 24 natural
neighbour directions.
Consequences: covolume 2 means raw MSE is larger than Z4 at the same scale;
always compare at equal density. The parity constraint adds one branch to the
decoder.

## ADR-2 - Exact rerank

Context: quantized codes are lossy.
Decision: shortlist with the lattice (cells or ADC), then rerank candidates
with the original vectors.
Why: recall is measured against the original vectors; reranking recovers most
of the quantization loss.
Consequences: the index must store the original vectors (or a compressed
residual). Report both candidate count and rerank cost.

## ADR-3 - ADC over block voting

Context: high-D D4-PQ needs a shortlist.
Decision: default to asymmetric distance computation over decoded blocks,
followed by exact rerank. Keep block voting as a documented negative result.
Why: voting shortlisted 76% of the data and reached only 29.6% recall; ADC
reached 98.6% at 3%.
Consequences: ADC scans all codes unless wrapped in a coarse quantizer (T7).

## ADR-4 - Fixed-radius multi-probe

Context: a query cell alone misses neighbours near cell boundaries.
Decision: probe all D4 cells within a Euclidean radius (`cell_offsets`).
Why: simple, deterministic, and easy to reason about; radius 2.5 gives 99.7%
recall at 8.8% candidates.
Consequences: radius is a tuning knob, not an adaptive bound. A distance-based
stopping rule is future work.

## ADR-5 - Prebuilt static site

Context: Cloudflare Pages kept guessing build settings.
Decision: commit the generated `web/` and leave the CF build command empty with
output directory `web`.
Why: no build dependencies in the deploy; fast, predictable deploys.
Consequences: rebuild and commit `web/` after site changes. CF strips `.html`
from URLs (pretty URLs); internal `.html` links 308-redirect.

Status: superseded by ADR-56 (coreforge build; `web/dist` is generated, not
committed).

## ADR-6 - First real dataset: 20 Newsgroups LSA

Context: synthetic clusters are friendly; we need a real benchmark.
Decision: use 20 Newsgroups -> TF-IDF -> TruncatedSVD 64D as the first real
embedding set, with `load_digits`/Olivetti faces as fallbacks.
Why: no large download, deterministic, real text, and a standard pipeline.
Consequences: LSA is not a neural embedding; results are a sanity check, not a
claim about modern embedding workloads. Add a neural embedding set later.

## ADR-9 - IVFADC with residual D4-PQ

Context: flat ADC scans every code, so high-dimensional search is linear.
Decision: k-means coarse quantizer (`nlist` cells); encode `x - centroid` with
D4-PQ; probe `nprobe` cells, ADC-shortlist, then rerank exactly.
Why: coarse cells cut the scan set, and residual encoding keeps within-cell
variation visible to the quantizer. Encoding raw vectors made codes constant
inside a cell and destroyed recall.
Consequences: `nlist` and `nprobe` are tuning knobs. `nlist` should track the
data's cluster count: too small and cells are heterogeneous, too large and
cells are sparse and need more probes. Report the recall/scan curve, not one
point.

## ADR-11 - Single-NPZ snapshot, lazy index rebuild

Context: the KV store needs persistence without a database dependency.
Decision: snapshot to one compressed `.npz` with float32 vectors and a JSON
manifest (keys, payloads, index config). Rebuild the ANN index lazily on the
first search after load. Deletes and updates mark the index stale.
Why: simple, portable, and consistent; exact vectors are needed for reranking.
Consequences: snapshots are dominated by exact vectors (2.27 MB for 10k x 64D);
load is fast (~20 ms) but the first ANN query pays 1.3-1.8 s. No WAL or crash
recovery; `auto_flush` rewrites the whole snapshot. Persisting centroids/codes
and a packed codec are future work.

## ADR-10 - E8 for the 8D block layer

Context: D4 quantizes 4D blocks; E8 is the densest 8D lattice and should reduce
error at the same density.
Decision: add `E8ProductQuantizer` and `E8PQIndex` with exact D8-plus-coset
decoding, affine per-block center/scale, and a raw doubled-coordinate code.
Report both the same-scale and matched-density (`2**(1/8)`) comparisons.
Why: E8's G is 6.4% lower than D4's, and 8D blocks improve synthetic recall.
Consequences: E8's code is a tuple of doubled coordinates, not a single Cantor
key; pairing 8 integers inflates the key to ~1856 bits, so the D4 key encoding
cannot be reused. A packed E8 codec is required before claiming compression.
On real LSA the 300-candidate rerank saturates, so E8's recall gain is small;
use it where the candidate budget is tight or the data is cluster-heavy.

## ADR-8 - Affine normalization before D4 quantization

Context: raw D4-PQ collapsed on real LSA embeddings (mean code 0.1 bits, 5%
recall) because all coordinates sat inside one lattice cell.
Decision: fit a per-block center and scalar scale on the training data before
quantizing, for both the variable-length quantizer and the packed codec.
Why: the lattice has unit cell size; real embeddings often have much smaller
per-block spread, so without scaling every block maps to zero. A scalar scale
per block preserves isotropy within the block.
Consequences: codes are data-dependent and require a fit step. Quantization
error now depends on the scale: the unit-scale variable-length code uses ~2
bits/coordinate and compresses more; packed 6-bit codes use a finer scale and
have much lower MSE. Report both.

## ADR-7 - `labs/` for tracking

Context: long research sessions drift and can be interrupted.
Decision: keep `labs/TASKS.md`, `PRD.md`, `THEOREMS.md`, `LAWS.md`,
`EXPERIMENTS.md`, `DECISIONS.md`, and `GLOSSARY.md` in the repo.
Why: a fresh agent or human can resume from the task list and statuses.
Consequences: update `TASKS.md` before stopping; keep claims honest.

## ADR-12 - Parity-aware packed E8

Context: fixed-width E8 codes must be compared with D4 at matched bytes.
Decision: store the D8 floor of each E8 point at `bits` bits per coordinate
plus one shared parity bit per 8D block (49 bytes per 64D vector at 6 bits).
Why: doubling coordinates makes a naive per-coordinate packing spend one bit
per coordinate on the same parity; that loses to D4 (0.167 vs 0.060 MSE).
Sharing the parity keeps the lattice advantage.
Consequences: +1 byte versus D4 packed at both 6 and 8 bits; MSE -30% synthetic,
-21% real. Compare MSE at matched bytes, not raw key bit lengths.

## ADR-13 - Persist index state in the KV snapshot

Context: the first query after load paid a 1.3-1.8 s PQ/IVF rebuild.
Decision: serialize PQ centers/scales, IVF centroids, codes, and labels in the
same NPZ when the index is clean; restore them in `load_state`. Stale snapshots
store no state and rebuild.
Why: cold query drops to 4-6 ms for a 10-20% size increase; no new dependency.
Consequences: save is 0.16-0.25 s and load 0.23-0.59 s; snapshots are still
whole-file rewrites (no WAL). A code-only snapshot and incremental log are
future work.

## ADR-14 - Append-only JSON-lines WAL

Context: `auto_flush` rewrote the whole snapshot, and a crash between writes
lost recent puts.
Decision: append one JSON line per put/put_many/delete, fsync by default,
replay on load, and truncate the log only after a durable snapshot replace.
Replay stops at the first unparsable line.
Why: simple, inspectable, and crash-safe without a new dependency. Replaying
after a crash between snapshot replace and log truncation is idempotent.
Consequences: ~1.26 ms per durable 32D put, 3.4 MB per 5k puts, 88 ms replay.
Use `fsync=False` for bulk loads; a binary log and group commit are future work.

## ADR-15 - Compact snapshots store codes, not vectors

Context: exact float32 vectors dominate snapshot size (2.38 MB for 10k x 64D),
so packed codes did not reduce total size.
Decision: add `compact=True`, which stores a 6-bit E8 base plus a 5-bit packed
residual per coordinate (93 bytes/vector) and rebuilds vectors on load. Compact
snapshots skip index state; the first query rebuilds the index.
Why: 0.953 MB, 99.0% recall vs 100% exact flat, 5.8 ms first query on flat.
Consequences: `get` returns decoded vectors; compact E8-PQ is cold (1.3 s);
saving 10k takes ~5 s; compact mode disables auto-flush when a path is set.
T15/ADR-16 makes encoding incremental.

## ADR-16 - Code WAL and incremental compact snapshots

Context: a compact flush re-encoded every vector (~5 s for 10k), and auto-flush
would be quadratic.
Decision: keep the fitted codec and one code per vector. After the first compact
save, `put`/`put_many` encode once and append `put_code` / `put_many_code`
records (base64) to the WAL; replay decodes them. `flush` encodes only missing
codes, and `wal_limit_bytes` compacts when the log grows.
Why: a 1k batch on 9k takes 0.51 s plus a 35 ms flush, 9.2x faster than a full
save; 0.165 MB WAL, 0.953 MB snapshot, 99.4% recall after replay.
Consequences: the base codec is fixed at first fit; per-vector residual scales
keep new vectors from saturating. A future `recompact()` would refit after drift.

## ADR-17 - Binary WAL with group commit

Context: JSON lines were 3.4 MB for 5k x 32D puts, replay took 88 ms, and every
put fsynced.
Decision: magic-prefixed, uint32 length-delimited frames; a `put_many` batch is
one frame; one write and at most one fsync per append call. Detect and preserve
legacy JSON WALs.
Why: 0.75 MB, 43 ms replay, 5k-batch fsync 62 ms; code WAL 0.549 MB.
Consequences: payloads remain JSON inside frames; codec decode dominates compact
replay; legacy WALs stay JSON until flushed.

## ADR-18 - Integrate Vant through a Python sidecar, not a rewrite

Context: Vant is Node/JS; Mycelium is Python/NumPy. Vant already has a
`VectorStorage({ connector })` boundary, `lib/connectors/`, `lib/adapters/`, and
a localhost sidecar contract. Synmergia already runs stdlib `/srv` bridges.
Decision: keep Vant's brain/git files as the source of truth and attach a local
HTTP Mycelium sidecar through a Vant connector. Chunking lives in an adapter;
storage stays in Vant.
Why: 918 chunks indexed in 287 ms, 0.746 MB compact snapshot, exact self-hit,
26.6 ms search, zero Vant core changes.
Consequences: the sidecar needs Python; Vant's hash embedder is lexical;
portable JS snapshot loading is T18.

## ADR-19 - Export a portable snapshot for Node reads

Context: the Vant sidecar needs Python; a Node consumer should be able to read
and search a local index without a process.
Decision: `mycelium.portable` writes a `MYCS1` manifest plus raw codes; a Node
reader decodes the E8 base/residual and searches; a read-only connector plugs
into Vant's `VectorStorage`. Writes stay on the sidecar.
Why: 1.315 MB file, 16.8 ms load, 0.4 ms search, exact self-hit.
Consequences: one Python export step; payload text dominates the file; T19
compresses it.

## ADR-20 - Compress the portable manifest, not the codes

Context: the `MYCS1` file was 1.315 MB; 62% was payload text in the manifest.
Decision: write `MYCS2` with a zlib-compressed manifest and raw codes; keep the
`MYCS1` reader for compatibility. Node reads with sync file I/O and a direct
bit reader.
Why: 0.747 MB file, 21.5 ms load, 0.8 ms search, exact self-hit.
Consequences: codes are the 0.494 MB floor; T20 ports the encoder to JS so
writes stop needing Python.

## ADR-21 - Port the E8 encoder to Node

Context: Node could read `MYCS2` but Python still had to encode and export.
Decision: port nearest-E8, the parity fix, base packing, residual quantization,
and per-vector scale to JS; add append/save to `MyceliumSnapshot`; opt into
writes with `write: true` on the Vant snapshot connector.
Why: 918 -> 919 vectors, 58 ms add, 30.5 ms save, 14 ms reload, exact
self-hit, no Python.
Consequences: `addBulk` still saves per document (T21); deletes are not yet
supported.

## ADR-22 - Delegate Vant addBulk to connectors

Context: `VectorStorage.addBulk(docs)` looped `addAsync`, so a connector batch
method was never used. Mycelium's sidecar measured 19.9 s for 918 chunks versus
287 ms through its connector batch.
Decision: add `MyceliumSnapshot.addMany` and connector `addBulk` with one save;
patch Vant's `addBulk` to delegate to `connector.addBulk` when present.
Why: 100 vectors, 75 ms batch, 32.4 ms save, 0.75 ms/vector, 100/100 self-hits.
Consequences: the patch lives in `integrations/vant/patches/`; upstream issue:
https://github.com/dhaupin/vant/issues/708. T22 adds deletion.

## ADR-23 - Physically rewrite on delete

Context: the writable snapshot was append-only, so deleted IDs would remain
searchable without a removal path.
Decision: `MyceliumSnapshot.deleteMany` keeps surviving rows, copies codes and
matrix rows once, and rewrites keys/payloads; the writable connector exposes
sync `delete`, plus `deleteAsync` and `deleteBulk`.
Why: 918 -> 917, 55 ms including save, 29.9 ms save, 20.8 ms reload, deleted ID
absent, 50/50 remaining self-hits.
Consequences: delete is O(n) and rewrites the file; T23 batches multiple deletes
into one save.

## ADR-24 - Batch deletes rebuild and save once

Context: single deletes rebuild the snapshot once per ID, and Vant has no batch
delete surface.
Decision: expose connector `deleteBulk`, which calls `deleteMany` once and saves
once; the demo uses the connector directly.
Why: 100 IDs, 918 -> 818, 30 ms batch, 27.5 ms save, 0.3 ms/ID, zero ghost
hits, 50/50 remaining self-hits, 0.664 MB.
Consequences: Vant still needs a `deleteBulk` surface if it wants one; T24 adds
durable saves and integrity checks.

## ADR-25 - Checksum the portable snapshot

Context: `MYCS2` had no integrity check, and saves relied on temp+rename without
fsync.
Decision: add `MYCS3` with SHA-256 over the manifest/codes body; fsync the temp
file and directory; keep `MYCS1`/`MYCS2` readers; update Python export and Node
save to write `MYCS3` by default.
Why: fsync save 38.6 ms versus 31.9 ms without (6.7 ms overhead); reload 12.4 ms;
truncation and bit-flips rejected; cross-language reads work.
Consequences: T25 builds the vertical-slice DB on the checksummed format.

## ADR-26 - Add a database facade, not another store

Context: the KV, WAL, codec, snapshot, and Node reader were only exercised by
separate demos.
Decision: add `MyceliumDB` as a thin facade over `MyceliumKV`; keep index/codec
options flowing through instead of duplicating storage logic.
Why: 500 puts in 14.6 ms, get 0.004 ms, search 0.557 ms; reopen/replay restored
515 vectors in 30.0 ms; export 37.6 ms to 0.051 MB; Node read top-1 correctly.
Consequences: T26 makes the codec lane explicit so D4/flat and future geometry
can share the same facade.

## ADR-27 - Dispatch codecs by manifest id

Context: compact mode hardcoded the E8 residual codec, and the portable manifest
named E8 fields directly.
Decision: add a codec registry; store `codec` plus parameters in `MYCS3`; let
`MyceliumKV` accept `compact_codec`; add a D4 read decoder to Node.
Why: E8 and D4 both export and read; 256 x 64D E8 is 93 B/code, D4 48 B/code;
both return `lane-000`; unknown codecs fail closed.
Consequences: E8 stays default; D4 is read-only in Node; T27 addresses the
full-snapshot write cost.

## ADR-28 - Append through a sidecar delta journal

Context: every Node append rewrote all codes and payloads; the full snapshot is
the slow write path.
Decision: add `MYCD1` beside the base snapshot. `append()` writes raw float32
vectors plus payloads and fsyncs; `load()` applies the delta automatically;
`save()` writes the full `MYCS3` and removes the delta.
Why: 100 appends cost 30.3 ms and 0.160 MB versus a 40.1 ms / 0.802 MB full save.
Reload sees 1018 vectors and 100/100 self-hits; compaction reloads in 18.0 ms.
Consequences: the delta is append-only, E8-only in Node, and lacks a checksum;
T28 adds integrity and auto-compaction.

## ADR-29 - CRC every delta record and compact on threshold

Context: the T27 journal had no integrity check and grew until a manual save.
Decision: write `MYCD2` records with a CRC32 trailer, keep `MYCD1` readable but
not appendable, and auto-compact at 256 records or 1 MB by default.
Why: a flipped byte fails with "checksum mismatch"; truncation fails with
"truncated"; an 80-record delta compacts in 42.7 ms to 998 vectors; manual save
still compacts in 38.8 ms to 1008.
Consequences: new appends pay 4 bytes per record; legacy journals must be
compacted once before further appends.

## ADR-30 - Put an operation byte in the delta journal

Context: T28's journal only represented puts, so deletes needed a full save.
Decision: write `MYCD3` records with op `1` (put) or `2` (tombstone). `deleteBulk`
writes tombstones and applies them in memory; load replays ops in order.
Why: 20 tombstones cost 5.4 ms; reload returned 938 vectors in 21.7 ms with deleted IDs absent and 20/20
survivor self-hits; auto-compaction and manual save both compact.
Consequences: replay is sequential per op (T30 batches it); legacy `MYCD2`/`MYCD1`
must be compacted before appending.

## ADR-31 - Replay the delta in one pass

Context: T29 replay called `addMany()`/`deleteMany()` per record, rebuilding the
full arrays for every put and tombstone.
Decision: `_applyDelta()` finds the last tombstone per ID, filters base rows and
put rows accordingly, and builds the final arrays once.
Why: 200 records (100 puts, 100 tombstones) load in 26.3 ms versus 145.6 ms
sequential, with identical keys; T27 reload fell from 127.6 ms to 35.9 ms.
Consequences: replay now allocates the full final arrays once; full-save
compaction and legacy journal loading are unchanged.

## ADR-32 - Python reads portable snapshots directly

Context: Node writes `MYCS3` plus `MYCD3`, while Python only knew its `.npz`
format, so cross-language deltas were invisible.
Decision: add a Python delta parser and `PortableSnapshot` reader; expose
`load_portable`, `MyceliumKV.from_portable`, and `MyceliumDB.open_portable`.
Why: a Node fixture with 60 delta records (20 tombstones) loads in Python with
938 matching keys, the deleted IDs absent, and a correct self-hit.
Consequences: Python opens portable snapshots read-through; use
`store.save(path)` to write a full Python snapshot. Python replay is 409.9 ms
versus Node's 21.7 ms on the same fixture.

## ADR-33 - Python writes the sidecar, Node compacts

Context: Python could read Node deltas but could not participate in writes.
Decision: add a Python `MYCD3` writer and `PortableSnapshot` mutation methods;
Python writes only the delta sidecar, while Node owns full-save compaction of the
`MYCS3` base.
Why: 20 puts and 20 tombstones produced 40 records / 0.033 MB; Node matched all
918 keys, the deleted IDs were absent, 10/10 appended survivors were present, and
Node compacted in 44.8 ms.
Consequences: Python does not need a portable writer yet; the full-save fallback
stays Node-owned and the delta format remains shared.

## ADR-34 - Make lane search data-only and cacheable

Context: codec discovery was one-off experiments with no canonical identity or
repeatable frontier.
Decision: add versioned `LaneSpec`, derive canonical JSON and SHA-256, generate a
finite E8/D4 parameter set, run conformance before metrics, and cache by
`spec_hash + corpus_hash + code_version`.
Why: 56 candidates passed; 15 are non-dominated; the second run reused 56/56
rows. The frontier spans 16 B/MSE 44.319 to 133 B/MSE 7e-08.
Consequences: T34 can publish a leaderboard without inventing identity or
reproducibility. New kernels still require reviewed code, not spec-only data.

## ADR-35 - Leaderboard promotion is data-only and release-gated

Context: a frontier needs community submissions without accepting arbitrary
decoder code or silently changing live databases.
Decision: publish `web/lanes.html`, require the data-only
`mycelium-lane-submission@1` payload, validate it with `experiments.lane_submit.py`,
and document promotion in `labs/LANE_DEFAULT.md` plus a machine-readable default.
Why: the reference submission validates as `reproduced`; tampered metrics stay
`measured`; bad hashes and non-finite metrics are rejected; the validator never
executes the submitted command.
Consequences: promotion still requires holdout work, Python/Node conformance,
review, and a release. Existing collections keep their original lane.

## ADR-36 - Coreforge is the site rig; Pages Functions are edge-only

Context: coreforge 1.3.2 (`8d1ca85`) is the family's static landing/docs/CI rig.
Its own deploy runbook says there is no server layer. mycelium has a custom
Python-generated static site and a T35 worker requirement.
Decision: keep the Python static site as the deploy path, use coreforge as the
reference for Pages settings, staging fast-forward, release/version discipline,
and agent policy, and do not vendor its React/Jekyll shell without a separate
migration task. For T35, split edge validation (Cloudflare Pages Function, JS/TS,
bounded JSON) from the heavy fixed-corpus sweep (GitHub Actions or a Node/Python
batch worker).
Why: Pages Functions run on Workers, not Python/numpy; a full codec sweep there
would exceed the lane's purpose and limits. This keeps the deploy static and the
benchmark reproducible.
Consequences: T35 can ship an edge receipt API and a batch worker independently.
Coreforge adoption is explicit, not implicit.

Status: superseded by ADR-56 (coreforge 1.4.1 adopted; now 1.8.1).

## ADR-37 - One command, two lanes: batch reproduces, edge measures

Context: T34 needed community submissions; T35 needed a worker that could run
without handing it arbitrary code or a network.
Decision: `experiments/lane_worker.py` runs one `LaneSpec` on the fixed corpus
and emits the same data-only submission schema. The Python validator is the
reproduction authority. The Pages Function at `/api/lanes/validate` validates
schema/hash/ranges and returns `measured`; it never reproduces or executes code.
Why: the worker reproduced E8 6+5 at 93 B/code, MSE 0.00008066. The edge function
passes 4 Node tests, matches the Python canonical hash, and rejects tampering and
non-finite metrics.
Consequences: T36 can preview/deploy the edge route without putting Python or the
sweep on Workers. Coreforge follow-ups are #146 (prebuilt static output) and #147
(optional Pages Functions scaffold).

## ADR-38 - Edge abuse controls are local and cheap; heavy work stays batch

Context: the edge route sits on Cloudflare Pages free-tier limits. A public
validator can be abused with oversized bodies, repeated requests, or invalid
traffic.
Decision: enforce a 64 KiB body cap, JSON-only content type, a 60s per-hashed-client
cooldown, and a 10-minute denylist after three failed validations. The optional
`MYCELIUM_LANE_EDGE_KV` binding makes counters cross-isolate; without it the limiter is
isolate-local. Dashboard rules (rate limit, Bot Fight Mode, optional Turnstile)
are the outer layer. No request bodies are stored, no submitted commands run, and
the heavy sweep stays in `experiments/lane_worker.py`.
Why: KV's minimum expiration is 60s, so the cooldown must respect it. Six Node
tests cover hash parity, acceptance, tampering, non-finite metrics, readiness,
the size cap, cooldown, denylisting, and content type.
Consequences: T36 can preview/deploy without turning Pages into a backend. KV
reads/writes consume the free-tier budget; if traffic exceeds it, disable the edge
route rather than exhaust the project. Coreforge follow-up #148 tracks the
language-agnostic bridge/flow need.

## ADR-39 - Shard by stable key hash, not by vector space

Context: the store needs a shard boundary before web, worker, and leaderboard
assumptions harden. Vector-space partitions already exist as IVF cells and must
not be conflated with durable storage shards.
Decision: `ShardedDB` routes document keys by `sha256(key)[:8] % shard_count`,
keeps one normal `MyceliumKV` per shard, writes a checksummed top-level manifest,
and fans out global top-k. A `ShardSpec` hash pins dim, count, and key algorithm.
Why: 512 x 64D on 4 shards gives recall@10 1.0, reload 3.89 ms, 0.116 MB, and
clean delete/reload. The fanout costs 4.12 ms vs 2.30 ms flat; that is acceptable
for the first contract.
Consequences: T38 can export per-shard `MYCS3` and prove Node fanout. No
cross-shard transactions, replication, rebalancing, or network calls are implied.

## ADR-40 - Portable shard export is a manifest plus ordinary MYCS3 files

Context: T37 made local shards, but Node and the web surface could not read them.
A private shard format would defeat the portable-snapshot promise.
Decision: `ShardedDB.export_portable()` writes a top-level
`mycelium-shard-portable@1` manifest and one ordinary `MYCS3` per shard. Node
verifies the manifest SHA-256 and each `MYCS3` checksum, then fans out top-k.
Why: 512 x 64D, 4 compact shards, 93 B/code, 0.0506 MB, Node load 10.3 ms,
top-1 exact on 24 queries, recall@10 0.9958 vs source. The small gap is codec
quantization/tie-breaking, not shard routing.
Consequences: T39 can benchmark real corpora without inventing a second shard
format. No network shards, replication, or cross-shard transactions.

## ADR-41 - Real holdout is required evidence, not a second leaderboard

Context: T33/T35 measured synthetic clusters with self-hit. That is useful for
conformance and reproducibility, but not enough to recommend a default lane.
Decision: add a real 20 Newsgroups LSA sweep with disjoint fit/query splits and
exact source-vector recall. Do not add a new kernel.
Why: 56/56 lanes passed; 22 Pareto. D4 6 reaches 92.9% at 48 B, E8 6+5 96.8%
at 93 B, E8 7+5 97.4% at 101 B. The real gap is smaller than synthetic self-hit
suggested.
Consequences: T41 must make a written default decision; no silent migration.

## ADR-42 - Show both frontiers in the generated leaderboard

Context: a separate real report would be ignored if the site kept showing only
the synthetic Pareto table.
Decision: `web/lanes.html` presents the synthetic and real-corpus frontiers
together, with source, holdout counts, corpus hash, and report links. The home
store page carries a real-holdout pointer.
Why: 22 real Pareto rows are now visible next to the 15 synthetic rows; the
status ladder explicitly requires a real holdout for `vetted`.
Consequences: promotion discussions start from evidence, not self-hit.

## ADR-43 - Promotion votes are role-based, advisory until gated

Context: the T41 default review needed a dogfood of the promotion mechanism
without pretending a synthetic panel is a community.
Decision: a promotion proposal carries from/to lanes, evidence paths, byte and
quality deltas, and migration scope. A role ballot carries choice, confidence,
reason, and (for real votes) conflict of interest. A 75% quorum is necessary but
not sufficient; Node conformance, a second real corpus or larger holdout, real
maintainer/release sign-off, and a migration note are binding gates.
Why: the 24-voter synthetic panel split 13 keep / 11 promote; storage and
release roles blocked the 8 B change, accuracy and agent roles supported it.
That is a useful tradeoff map, not authority.
Consequences: the `/lanes` page labels the vote `binding: false`; the default
remains 6+5. T42a and T42b later cleared Node conformance and the second-corpus
gate; T225 recorded a maintainer decision to keep 6+5.

## ADR-44 - Ship a local browser lab before any grid

Context: users offered opt-in browser compute for lane parameter sweeps. A grid
could look like hidden compute or abuse if the consent and verification boundary
is unclear.
Decision: T43 ships a local-only lab first: one opt-in checkbox, one Web Worker,
visible progress, pause when hidden, stop/close on demand, no network calls.
The browser codec must match Python golden bytes before any result is reusable.
Why: 56 lanes run in 394 ms with 20 Pareto lanes, and browser D4/E8 bytes match
Python. The exercise proves the codec port and the consent UX without risking
the project or its hosting.
Consequences: T44 can add public tasks and bounded receipts only after the
production KV binding and trusted recompute. The production binding is live;
the staging preview is degraded and optional. Browser compute remains
measurements, not votes.

## ADR-45 - Version the browser receipt before the grid

Context: the first browser export was a bare `{type: "done"}` payload with no
schema, run count, or device/task identity. That cannot be a grid receipt.
Decision: export `mycelium-browser-job@1` with task id, codec version, runs,
network/verification flags, and aggregate `pareto_runs`; accept the legacy shape
as `legacy-browser-job@0` with one run. `experiments.browser_receipt` validates
structure only.
Why: the first Android export validated cleanly as 56 lanes / 20 Pareto, but
the validator correctly leaves `verification: false`.
Consequences: T44 can collect receipts without schema drift, while a trusted job
still owns recomputation and promotion.

## ADR-46 - Expose the storage API, not the geometry lab, as the package

Context: `import mycelium` exposed only geometry helpers while the product path
was `from mycelium.db import MyceliumDB`; the research tree was leaking into the
mental model of the package.
Decision: export `MyceliumDB`, `MyceliumKV`, and `LaneSpec` from `mycelium`, add
`examples/quickstart.py`, and keep package quality in `docs/PACKAGE.md`.
Why: the base-install slice proves the clean path without experiments extras:
512x64D put 11.8 ms, search 0.086 ms, first flush 261.5 ms, export 40.1 ms.
Consequences: lane promotion must preserve this path. A benchmark winner that
degrades the installed package does not become default.

## ADR-47 - Make the DB contract explicit before adding features

Context: the facade had durable snapshots but no writer lock or lifecycle
semantics. Two local processes could append WAL records to the same path.
Decision: acquire an exclusive lock per database path, add context-managed
close, iteration/items, and closed-state checks; document one-local-writer scope
in `docs/DB.md`.
Why: people expect a DB to be safe to open, use, and close, not just fast on a
benchmark.
Consequences: callers must close before reopening. Distributed locks remain
future work; local transactions shipped in T109 and read-only HTTP replicas
shipped in S4c.

## ADR-48 - PostgreSQL is the first SQL door

Context: SQL compatibility is a product surface, not a second storage engine.
The first target could be SQLite (embedded, D1) or PostgreSQL (server, Supabase,
RDS). Both are popular, but they pull the first release in different directions.
Decision: PostgreSQL/Aurora/RDS is the primary SQL compatibility target; MySQL
is the second door and SQLite is the third. Build one shared SQL core with
dialect adapters. PostgreSQL SQL text over HTTP/SDK comes first; `pgwire`,
`pg_catalog`, and `information_schema` are required before claiming native
Supabase/RDS compatibility. MySQL grammar and wire come next, and SQLite/D1
compatibility follows after the MySQL wire gate (ADR-57).
Why: PostgreSQL unlocks the server and managed-database ecosystem, and `pgwire`
is the highest-leverage protocol for existing clients and BI tools. SQLite is
still important for embedded/local and Cloudflare D1, but it is a later door,
not a competing engine.
Consequences: do not claim "native Supabase/RDS" until `pgwire` and the catalog
surface pass a conformance corpus. Do not claim SQLite file-format compatibility;
SQLite support means dialect plus API, not reading `.sqlite` B-trees. The shared
parser/planner must keep dialect-specific semantics behind an adapter.

Status update (2026-12-16): ADR-60 made SQLite an active dialect lane
alongside PostgreSQL and MySQL; the ordering above is historical.

## ADR-49 - SQLite is a separate lane; Supabase style is stage 2

Context: PostgreSQL and SQLite are both popular SQL surfaces, but they pull in
different directions. PostgreSQL needs `pgwire`, catalogs, and server tooling;
SQLite needs dynamic typing, `rowid`, `PRAGMA`, and a D1-style HTTP shape.
Mixing them would stall the first compatibility release. Supabase compatibility
is also larger than a Postgres connection.
Decision: stage 1 is PostgreSQL SQL plus `pgwire`. Stage 2 is a Supabase-style
HTTP surface. SQLite/D1 is a separate lane with its own PRD, corpus, and gate.
All three use the shared SQL core and dialect adapters.
Why: the Postgres door is the primary product path; SQLite is a distinct concern
that should not block it. Supabase client compatibility is an HTTP/API project,
not part of the wire protocol.
Consequences: do not implement SQLite syntax in the Postgres adapter. Do not
claim Supabase platform compatibility from `pgwire` alone. Do not claim SQLite
file-format compatibility. Each lane has its own acceptance corpus.

Status: superseded by ADR-60 (SQLite is an active dialect lane). Stage 2's
PostgREST-style read slice is now shipped; Supabase platform parity remains
deferred (see PRD_COMPATIBILITY.md).

## ADR-50 - OSS release baseline: MIT, `mycelium-db`, OIDC after first publish

Context: the project is moving from a private research tree to a public package.
The bare `mycelium` name is already taken on PyPI and npm, there is no license
file, and there is no repeatable publish path.
Decision: license the repository under MIT. Publish as `mycelium-db` on PyPI,
npm, and crates.io; keep the Python import name `mycelium`. The first uploads
were a manual bootstrap. Later releases use coreforge's proven OIDC Trusted
Publishing workflow, not a long-lived `NPM_TOKEN` or PyPI token. Use DCO
sign-off, not a CLA. Add the standard OSS files now and leave packstruct gates
(`crashtest`, `eyestruct`, `govstruct`, `poststruct`) as later release work.
Why: `mycelium-db` was available on all three registries, MIT is the simplest
permissive default, and OIDC avoids storing registry credentials in GitHub.
Consequences: do not publish under `mycelium`; `mycelium-db` is reserved on all
three registries; do not add a second license without an ADR. Package publishing
uses the manual bootstrap only for 0.1.0 and OIDC after that.

Status update (T75/E5): `.github/workflows/publish.yml` implements the PyPI,
npm, and crates.io OIDC lanes with a version/tag gate; `release.yml` is the
manual artifact-build lane. All four public projects are live at 0.3.0, and
the Trusted Publishers are configured. 0.1.0 stays an untagged bootstrap;
0.2.0 was the first tagged, full npm/crates.io OIDC run; 0.3.0 is the current
release (tag `v0.3.0` at `a92c88e`, release run `49229716769`).

## ADR-51 - Freeze the byte contract before adding a section directory

Context: E1 needs a shared engine contract, but serverless and browser reads want
range-readable snapshots. Adding a section directory changes the snapshot
header and every reader. Doing both at once would make a byte drift impossible
to localize.
Decision: document the current `MYCS3`, `MYCD3`, packed-code, checksum, and
canonical-JSON contract first, then add a conformance harness. Treat `MYCS4` as
a planned format with its own plan and gate; keep `MYCS3` as the default and
readable path until the harness, Python, Node, browser, and shard readers pass
the same vectors. Never rewrite an existing snapshot in place.
Why: the harness can only fail on a one-byte change if the current bytes are
frozen. A section directory without a frozen baseline would move the target
while the tests are being written.
Consequences: `docs/FORMAT.md` is the byte contract; `docs/FORMAT_PLAN.md` is a
plan, not a shipped format. `MYCS4` writers must be opt-in, and readers must
reject unknown required flags. Do not start the Rust spike until Phase 0 and
Phase 1 pass.

Status: `MYCS4` v1 shipped and is frozen in ADR-55; `MYCS3` remains the default
writer.

## ADR-52 - One JavaScript codec core, copied into the web build

Context: the Node snapshot layer and the browser lane lab each carried D4/E8
nearest-point, bit packing, CRC32, and decode code. The copies agreed on the
current corpus but could drift on a tie, a padded base section, or a decode
order. Pages cannot import files outside `web/dist`, and the npm package must
stay dependency-free.
Decision: `shared/codec-core.js` is the single implementation. Node requires it
directly. The browser imports a generated copy at `web/public/js/codec-core.js`
(copied into `web/dist/js` at build); `python -m experiments.build_web` writes
that copy from the source. The core
exposes into-variants (`decodeD4Into`, `decodeE8Into`) so Node can keep its
Float32Array storage order and the browser can keep Float64 results without a
second decoder. `shared/` ships in the npm package.
Why: one source removes the cheapest divergence risk without adding a build
tool, a bundler, a WASM dependency, or a network import. A copied file is a
small, visible artifact; the copy test makes staleness a CI failure.
Consequences: `tests/codec_shared.test.mjs` checks Node and browser bytes and
decoded vectors; `tests/test_codec_shared.py` checks the generated copy and the
single-definition rule. Editing the web copy by hand is an error. A future
bundler or WASM core can replace the copy step without changing the consumers.

## ADR-53 - Dogfood the community layer on MyceliumDB

Context: the community layer currently lives in GitHub pull requests, static
JSON, and the bounded edge KV store. The project is a database; launching a
community layer on a second ad hoc store would be a weak proof and a missed
dogfood. T42 real votes and T52 roster work are paused before they create that
split.

Decision: do not open the community layer until a vertical slice stores its core
objects in MyceliumDB: roster and roles, proposals, ballots, conflict-of-interest
declarations, and receipt/submission metadata. Export a read-only `MYCS3`
snapshot for the static site. The edge remains validation only. GitHub pull
requests may remain the write and review path for the first slice; MyceliumDB is
the source of truth and the public snapshot is generated, not hand-edited.

Why: it exercises payload filters, key ranges, conditional writes, batch writes,
snapshots, portable export, and succession on a real workload. It also keeps one
storage engine and one format.

Consequences: T42/T52 vote collection is blocked on C1. No second database, no
arbitrary code, and no writable edge. The first slice is local/embedded; server
and site modes come later. If MyceliumDB cannot serve the slice, record the gap
and fix the engine rather than adding a side store.

Status: C1 shipped on 2026-12-12, so the pause is cleared. T225 recorded a
single-maintainer decision on 2026-12-16; see ADR-63. No four-person roster was
filled, no ballot was opened, and issue #119 remains the future recruitment
path.

## ADR-54 - Lane visibility is lane-level and release is per export

Context: a lane is more than a codec. The search policy and the fitted codec
parameters can both reveal how a private corpus was indexed. A codec-only
visibility flag would leave the search half public by omission, and a global
release switch would publish every lane at once.

Decision: `LaneSpec` carries the codec fields, `SearchSpec` (policy, candidate
budget, nprobe, rerank), and `visibility` for the whole lane. Canonical JSON
omits public visibility and the flat search default, so existing public
codec-only hashes and lane ids stay stable. Non-default search adds
`.search-v1-<policy>-c<budget>-n<nprobe>-r<rerank>`; private lanes add
`.private`. Local snapshots, `MYCS3`, and shard manifests carry
`lane_visibility`. Portable export fails closed for a private lane unless the
caller passes `release_lane=True` (CLI `--release-lane`), and release changes
only that exported artifact. Visibility defaults to public; a user-authored lane
that should stay local must be marked private explicitly.

Why: publication control belongs to the user, not to a hosted account or a
registry lookup. Hashing codec and search identity together prevents a reader
from mistaking two different recipes for the same lane. A per-export gate avoids
a global switch that could publish more than the owner intended.

Consequences: Python and the Pages edge canonicalizers must agree on nested
`search` objects, canonical spelling, and the `.private` suffix. `MYCS3` carries
codec parameters and `lane_visibility`, not a runtime search plan; `SearchSpec`
is identity and validation metadata until a query planner lands. Visibility is
not encryption or access control, so secrets still require encryption or file
permissions.

## ADR-55 - Freeze MYCS4 v1, checksum granularity, and index-array dtypes

Context: the format freeze needs explicit answers for the section directory,
checksum granularity, and IVF list locality before more writers depend on them.
The S5 fuzz slice also found one accepted `MYCS4` mutation in the reserved
header bytes, which were outside the header CRC.

Decision: `MYCS4` version 1 is frozen as the range-readable container.

1. The header is 64 bytes. Bytes 0-35 carry the fields, bytes 36-39 the CRC-32,
   and bytes 40-63 are reserved and must be zero. Both Python and Node reject
   non-zero reserved bytes. The directory entry is 32 bytes; `flags` and
   `reserved` must be zero.
2. Checksums are per section (CRC-32), not per record. The record index gives
   byte ranges, so a normal read fetches one record; `verify=True` re-reads
   whole sections and is the integrity path.
3. `MYCS3` stays frozen. It is still the default writer; `MYCS4` is the
   range-readable export.
4. Index arrays are internal, not a portable contract. E8 IVF codes use
   `int32` (down from `int64`); D4 IVF codes stay `int64` because their keys are
   paired integers. Old index arrays load by cast. Decoded chunks are
   `float32`, and search gathers only candidate rows instead of materializing
   full matrices.
5. IVF list locality is not persisted in v1. Lists are rebuilt from labels on
   load. A future index revision may persist CSR `offsets` and `ids`; it must be
   opt-in, validated, and must not change `MYCS3`/`MYCS4` bytes.

Consequences: a one-byte change in the reserved header now fails closed, so the
S5 MYCS4 fuzz corpus rejects 200/200 mutations. Readers accept old `MYCS4`
files and old index arrays. Writers emit zero reserved bytes; the T141 status
update below supersedes the E8 code width. `docs/FORMAT.md` and
`docs/FORMAT_PLAN.md` carry the same rule.

Status update (2026-12-16): T141 changed E8 IVF codes to the smallest safe
integer dtype (`int8`, `int16`, `int32`, or `int64`) and promotes automatically
when a later chunk needs more range; 1M SIFT stores `int8`. D4 IVF codes remain
`int64`. MYCS4 v1 bytes and the freeze are unchanged. See `docs/DB.md` and
`labs/reports/T141_COMPACT_STORAGE.md`.

## ADR-56 - Coreforge 1.4.1 is the site and docs rig

Context: the site was a committed Python-generated `web/dist` tree. Coreforge
1.4.1 shipped the adopter build, prerender, docs lane, and gates, so the
migration blockers from ADR-36 are gone. The package and the edge Functions
remain separate products.

Decision: adopt coreforge 1.4.1 as the site rig. `site.config.js` is the identity
file; React pages live in `web/src`; static inputs live in `web/public`; Jekyll
sources live in `docs`. Update (2026-12-16): the rig is now coreforge 1.8.1;
the decision and ownership model are unchanged. `npm run build` produces `web/dist`, which is generated
in CI and on Pages and is no longer committed. Cloudflare Pages keeps root
`web`, build command `npm run build`, output `dist`, and `web/functions` stays
beside it. The docs deploy through the pinned `dhaupin/freestruct` lane to
`https://docs.creadev.org/mycelium`; `staging` is a fast-forward mirror of
`main`.

Why: the shell supplies the head contract, theme parity, token, a11y, form,
performance, route-table, and docs gates without a bespoke generator. Removing
the committed output makes the build the single source of truth and lets the
CI `web` job audit the bytes that ship.

Consequences: site edits happen in `web/src` or `site.config.js`, never in
`web/dist`. The old Python builder is legacy and is not a release path.
`tests/test_web_contract.py` runs against a built tree and skips when the tree
is absent; the CI `web` job builds first. The edge API contract, KV binding,
canonical host, and direct Pages fallback are unchanged.

## ADR-57 - MySQL wire before SQLite

Context: after PostgreSQL, two doors compete for the next slice: MySQL/MariaDB
and SQLite/D1. The MySQL grammar adapter is already shipped, but the protocol
door is not. SQLite needs its own corpus and semantics, so it cannot reuse the
MySQL wire work.

Decision: finish the MySQL wire gate before starting SQLite. The order is C7b
MySQL wire hardening, then SQ0 SQLite/D1 corpus. MySQL wire hardening includes
a prepared-statement decision, a TLS policy, `COM_FIELD_LIST`, and a small
`information_schema` / `SHOW VARIABLES` surface. SQLite remains a separate lane
under `PRD_SQLITE.md`.

Why: MySQL clients fail early when the protocol is missing, so the wire door is
the smaller, higher-leverage slice. It also reuses the dialect capability
contract and error mapping from T185. Starting SQLite first would leave two
half-finished doors and blur the compatibility claim.

Consequences: do not start SQ1 before C7b is reviewed. Do not add SQLite grammar
to the MySQL adapter. The MySQL wire receipt and the named client tests are the
evidence for C7b; a passing grammar corpus is not enough. Redshift, Athena, and
Spark stay behind both doors.

Status update (2026-12-16): C7b and SQ0-SQ22 are done; the ordering above is
historical.

## ADR-58 - MySQL wire hardening: prepared statements in, TLS at the proxy

Context: C7b asks whether the MySQL door needs server-side prepared statements
and how it handles TLS. The door is a local, trust-auth protocol adapter over
the shared SQL engine, not a network perimeter.

Decision:

1. Implement `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`, `COM_STMT_CLOSE`, and
   `COM_STMT_RESET` with typed integer, float, decimal, string, blob, bit, and
   null parameters and binary result rows. Reject cursors
   (`COM_STMT_FETCH`), `COM_STMT_SEND_LONG_DATA`, and non-zero execute flags
   with error `1235`.
2. Certify prepared statements with MySQL Connector/Python
   (`cursor(prepared=True)`). PyMySQL remains the text-protocol client; it does
   not use prepared statements.
3. Do not terminate TLS in-process. Do not advertise `CLIENT_SSL`. A client
   that sends an SSL request fails closed with SQLSTATE `08S01`. Deploy behind
   a trusted proxy that terminates TLS, or run on a trusted local network with
   TLS disabled.
4. Add `COM_FIELD_LIST`, `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS`,
   `SHOW WARNINGS|ERRORS`, a documented `@@variable` set, and
   `information_schema.schemata`. These are the small metadata surface clients
   probe at startup, not a claim of full MySQL catalog parity.

Why: prepared statements are the main client feature that was missing, and the
shared engine already accepts positional parameters. TLS belongs at the proxy
because certificate lifecycle, ALPN, and trust configuration are deployment
concerns, and adding them inside an asyncio trust-auth door would enlarge the
security surface without changing the SQL contract.

Consequences: a client that requires in-process TLS or server-side cursors must
use a proxy or a different door. The wire receipt now has a separate
prepared/metadata receipt (`mycelium-mysql-prepared@1`) alongside the existing
text-protocol receipt. Compression and full `information_schema` parity remain
out of scope. SQLite/D1 SQ0 can start after this gate.

## ADR-59 - SQLite is a dialect adapter, not a file format

Context: SQ1 adds a SQLite door over the shared SQL engine. SQLite users expect
`?` parameters, `LIMIT offset, count`, `ON CONFLICT`, `INSERT OR REPLACE`,
`typeof`, and case-insensitive `LIKE`. They may also expect `.sqlite` files,
hidden `rowid` values, `sqlite_master`, and `PRAGMA`.

Decision:

1. Implement SQLite as a `Dialect` over the same parser, catalog, executor, and
   Mycelium snapshot. Do not add a second storage engine or read/write
   `.sqlite` / `.sqlite3` files.
2. Support `?` positional parameters, `LIMIT offset, count`, `RETURNING`, ASCII
   case-insensitive `LIKE`, `CASE`, `typeof`, `sqlite_version`, `ifnull`,
   `INSERT OR REPLACE`, `INSERT OR IGNORE`, and
   `ON CONFLICT DO NOTHING|DO UPDATE SET ...` with `excluded.*`.
3. Limit `ON CONFLICT` targets to the primary key. A row is identified by its
   Mycelium key, so a target on another column cannot be honored. Reject it with
   `0A000`.
4. Treat `INSERT OR REPLACE` as a whole-row replacement and `INSERT OR IGNORE`
   as `ON CONFLICT DO NOTHING`. Report `INSERT 0 0` when every row is skipped.
5. Keep `CASE` in the shared parser, not in the SQLite adapter. It is valid in
   the PostgreSQL grammar too.
6. Defer `CREATE TABLE`, `sqlite_master`, `rowid`, `last_insert_rowid()`,
   `changes()`, the small `PRAGMA` set, and D1 HTTP to SQ2/SQ3/SQ4.

Why: the shared engine already has the relational core. A dialect adapter keeps
one plan and one storage format, and it prevents SQLite semantics from leaking
into the MySQL or PostgreSQL doors. The primary-key restriction is honest: the
engine cannot enforce an arbitrary SQLite unique index yet.

Consequences: no `.sqlite` file compatibility claim. `rowid` will map to the
primary key when SQ3 adds it, not to a hidden integer. `ON CONFLICT` on a
non-key column fails clearly instead of silently ignoring the target.

## ADR-60 - SQLite joins the active dialect pipeline

Context: ADR-49 kept SQLite/D1 separate so the first PostgreSQL release would
not stall on SQLite semantics. SQ0-SQ6 have since shipped, the SQLite corpus
passes, and D1 `/query`/`/execute` are live. The remaining gaps were bounded:
atomic D1 batches, views, triggers, `ATTACH DATABASE` over Mycelium snapshots,
and the documented write-side `PRAGMA` set. SQ7-SQ12 closed all of them.

Decision: supersede ADR-49's lane separation. SQLite is an active dialect lane
alongside PostgreSQL and MySQL. The PostgreSQL, MySQL, and SQLite corpora run in
the same CI pipeline. SQ7, SQ8, SQ9, SQ10, SQ11, and SQ12 shipped; no SQLite
roadmap item is active. ADR-59 still governs the boundary: SQLite is a dialect
adapter over the shared engine, not a SQLite file-format implementation, second
storage engine, or forked grammar.

Why: users should not need to know that the three doors were once staged
separately. One engine, one snapshot, and one corpus pipeline keep the
compatibility claim honest and make regressions visible across all dialects.

Consequences: SQLite feature work can no longer be deferred as "another lane";
it competes for the same release gate. PostgreSQL and MySQL behavior must stay
green when SQLite changes, and SQLite grammar stays behind its adapter. File
format, FTS/R-Tree, loadable extensions, and virtual-table modules remain
explicit non-goals.

Status update (2026-12-16): SQ13-SQ22 shipped after this decision; the SQLite
lane has no active feature item.

## ADR-61 - SQLite PRAGMAs control Mycelium behavior

Context: SQ12 made `journal_mode`, `synchronous`, and `foreign_keys` durable
and readable, but they did not change behavior. That left a compatibility trap:
a client could set `foreign_keys = ON` and still write orphans. The lane also
needed more than one table before a foreign key could reference a different
relation.

Decision:

1. Map `synchronous` to `store.fsync`. `OFF` is allowed only with
   `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`; `NORMAL` is conservative because
   Mycelium has one durability switch.
2. Map `journal_mode` to the existing WAL/snapshot policy. `wal` keeps the
   append/replay log; every other mode flushes and uses snapshot-on-write.
   `delete`, `memory`, and `off` remove the WAL; `truncate` and `persist` leave
   a zero-byte marker.
3. Parse and persist single-column `REFERENCES` and `FOREIGN KEY` constraints.
   Enforce them on `INSERT`, `UPDATE`, and `DELETE` with `NO ACTION`,
   `RESTRICT`, `CASCADE`, `SET NULL`, and `SET DEFAULT`. Literal column
   defaults are stored so `SET DEFAULT` can assign a real value. `ON UPDATE`
   actions run when a parent primary key changes. `DEFERRABLE INITIALLY
   DEFERRED` constraints are checked at `COMMIT`; immediate and
   `NOT DEFERRABLE` constraints are checked at statement end. Composite and
   non-primary-key targets fail closed.
4. Store multiple SQLite tables in schema version 2. The original `documents`
   table keeps prefix `""`; new tables use `<name>\x1f`. A vector column is
   optional. Version 1 schemas still load.
5. Open attached databases read-write and route DML and DDL through the schema
   prefix. Attached writes are rejected inside a transaction and do not share
   an atomic commit with the primary database. Attached views and triggers fail
   closed.

Why: a compatibility setting that does nothing is worse than a missing
setting. The mapping uses the storage primitives Mycelium already has, so it
does not introduce a second storage engine or a SQLite file-format claim. The
key prefix is the smallest change that makes cross-table constraints possible
without rewriting existing snapshots.

Consequences: `journal_mode` is a policy switch, not a byte-level rollback
journal. `memory` means "no WAL file", not "no snapshot". Foreign-key support
is intentionally narrow; composite constraints remain a follow-up. Attached
writes are single-database and non-transactional with the primary snapshot, so
they are not SQLite's multi-database atomic commit. The reserved `\x1f`
separator is rejected in the unprefixed table so a user key cannot collide with
a prefixed table key.

Status update (2026-12-16): ADR-62 adds composite keys and schema v3; SQ21/SQ22
add REPLACE parent actions, rename, and recursive triggers.

## ADR-62 - Composite SQLite keys use a typed structured storage key

Context: ADR-61 stored one primary-key column per SQLite table and rejected
composite primary keys. The next compatibility gap was `PRIMARY KEY (a, b)`
and `FOREIGN KEY (a, b) REFERENCES parent(a, b)`. Faking a composite key by
joining values with the table separator would collide when a value contains
that separator, and it would lose the value types needed for comparisons.

Decision:

1. Add `Table.key_columns`; `Table.primary_key()` returns it, or `(key,)` for
   existing single-key tables.
2. Encode a composite storage key as `\x1e` plus a compact JSON array of typed
   components: `["s", value]`, `["i", value]`, `["f", value]`,
   `["b", 0|1]`, `["x", base64]`, or `["n"]`. Single-key storage keys stay
   byte-identical (`str(value)`).
3. Rebuild primary-key columns from the storage key on read so scans and
   `SELECT *` can project them; the stored payload omits them.
4. Write schema version 3 with `key_columns`. Read version 1 and 2 schemas as
   `[key]`; do not rewrite their storage keys. A schema with a duplicate or
   missing key column fails closed.
5. Validate composite foreign keys at DDL time: the child column count must
   match the parent primary key, and the parent columns must name the parent
   primary key in order. `MATCH` stays parsed and ignored.
6. Apply composite `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and
   `SET DEFAULT` on delete and update. `PRAGMA table_info` reports the primary
   key ordinal, and `PRAGMA foreign_key_list` reports one row per key column.

Why: a typed structured key is deterministic, collision-free, and readable
without a second index. It preserves single-key snapshots and does not add a
second storage engine or a SQLite file-format claim.

Consequences: composite keys are longer than a joined string and are opaque to
users; that is acceptable because the storage key is hidden. `rowid` displays
the first primary-key component for a composite key. Self-referential
`ON UPDATE` actions still fail closed. SQ21 later added parent-side `ON DELETE`
actions for `INSERT OR REPLACE`/`REPLACE INTO`.

## ADR-63 - A maintainer decision is valid when no real roster exists

Date: 2026-12-16
Status: accepted

Context: T42/T52 defined a four-seat community vote for the 7+5 default. The
project has one maintainer and no four distinct real voters. Filling seats with
aliases, same-owner accounts, or generated voters would make the tally look like
community consent when it is not.

Decision:

1. The packet has two decision paths: a community vote with a fixed real roster,
   or a single-maintainer decision with `decision.authority: maintainer`.
2. A maintainer decision sets `status: decided`, `binding: true`,
   `community_vote: false`, and `quorum_met: false`. It requires the maintainer
   sign-off and the evidence gates; it does not require ballots or a roster.
3. The maintainer decision of 2026-12-16 keeps `e8.v1.d64.b8.q6.r5` (6+5).
   `default_changed` stays false. The 7+5 evidence remains a proposal.
4. `record_maintainer_decision()` and `lane_vote_collect maintainer-decide`
   refuse to override recorded ballots. Aliases, shared accounts, and
   same-owner accounts are not a roster.
5. A future packet may reopen the four-seat community vote if four distinct real
   people join. The community rules stay in the packet, but the maintainer
   decision must never be described as a community vote.

Why: the alternative is either a fake quorum or an indefinite block. A labeled
maintainer decision is honest about who decided, preserves the evidence, and
keeps the community path available.

Consequences: `binding` now means "the recorded decision is authoritative", not
"a community vote passed". Readers must check `decision.authority` and
`community_vote`. The site and docs must say "maintainer decision" and must not
claim community support.
