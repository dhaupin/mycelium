# PRD - differentiated features

**Version:** 0.1 draft
**Status:** active; public/private lanes, range-readable MYCS4, query budgets/explain, snapshot branches, parallel shard fanout, community dogfood, and browser arena shipped; remaining candidates proposed
**Updated:** 2026-12-24
**Related:** [PRD.md](PRD.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_RUNTIMES.md](PRD_RUNTIMES.md), [PRD_SCALE.md](PRD_SCALE.md),
[PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_SQLITE.md](PRD_SQLITE.md), [PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md),
[TASKS.md](TASKS.md),
[../docs/DB.md](../docs/DB.md), [../docs/BROWSER_COMPUTE.md](../docs/BROWSER_COMPUTE.md)

## Agent brief

- **Build:** differentiated features that exploit geometry, portable snapshots,
  and verifiable compute. One feature at a time.
- **Start here:** review the open features below and pick one without a no-go;
  format, range-read, query-budget, sharding, community, and browser-arena
  slices are already shipped.
- **Do not:** add multi-writer consensus, a blockchain, arbitrary code in the
  grid, full SQL in this PRD, or a feature that delays engine Phase 0/2.
- **Done when:** the first three acceptance criteria are measured and committed.
- **Blocked by:** no active gate; open features need a bounded design and
  evidence.
- **Read next:** `PRD_ENGINE.md`, `PRD_COMPATIBILITY.md`, `TASKS.md`.

## Positioning

Mycelium should not win by being a generic vector database with one more index.
It already has unusual primitives:

- geometry-aware codecs (D4, E8, packed lanes);
- exact decode from compact codes;
- a portable, checksummed snapshot;
- content-addressed manifests;
- snapshot succession and rollback;
- a local-first, single-writer model;
- verifiable browser/edge receipts.

The feature strategy should exploit those primitives. If a feature could be
copied from any vector DB with no connection to geometry, portability, or
verifiability, it is probably not a differentiator.

## Candidate tiers

| Status | Feature | Why it fits | Effort | Risk |
| --- | --- | --- | --- | --- |
| Shipped | Range-readable snapshot layout | serverless and browser need partial reads | M | format change |
| Shipped | Query budget API + planner | makes recall/latency/bytes explicit | M | calibration |
| Local shipped; delta-backed next | Snapshot branches and time travel | immutable snapshots + deltas already exist | M | GC and conflicts |
| Shipped | Public/private lane release | user-owned lanes, local-first OSS | S | accidental release |
| Partial | Adaptive lane selection | lane sweep already measures Pareto lanes | S/M | selection stability |
| Shipped | Vector-aware sharding | IVF already exists | M | rebalancing |
| Shipped subset | SQL/dialect compatibility | familiar front-end over the same engine | L | semantics and scope |
| Shipped | Query explain / observability | content-addressed plan and byte accounting | S | low |
| Later | Verifiable build receipts | extends T44 receipts from votes to index builds | M | scope |
| Later | Browser-local private search | shared JS codec + snapshot loading | M | memory and UX |
| Later | Zero-copy mmap / borrowed buffers | Rust core can expose slices | M | binding complexity |
| Later | Local-first sync | append-only deltas + snapshots | L | conflict semantics |
| Later | Encryption at rest | envelope encryption over snapshots | L | key management |
| Shipped | Community dogfood | roster, proposals, ballots, receipts in MyceliumDB | M | scope and privacy |
| Shipped | Browser benchmark arena | local `/bench` page and opt-in field reports | L | privacy and scope |
| No | Multi-writer consensus | conflicts with single-writer model | XL | product risk |
| No | Blockchain / token | no product need | XL | distraction |
| No | Arbitrary code in the grid | violates T44 constraints | XL | security |

## 0. Public and private lanes

**Problem.** A user may tune a lane for a private corpus and not want the recipe
or its fitted parameters to travel with every snapshot. Others may want to
publish the same lane for anyone to reproduce. A paid private tier would
contradict the project's OSS model.

**Proposal.** Give every lane a publication scope, where a lane is codec plus
search policy. Public lanes may be exported. A lane marked private stays local
until an explicit `--release-lane` writes the codec recipe and visibility marker
into that one portable snapshot. Release does not change the local database,
create an account, or call a server. Private lanes and private PRDs are free.

**Why it is different.** Privacy is a local release decision, not a hosted
feature gate. The manifest carries `lane_visibility`, and `LaneSpec` hashes
codec and search identity together. The current `MYCS3` does not carry a
runtime search plan; `SearchSpec` is identity and validation metadata for now.

**Acceptance.**

- public codec-only spec hashes are unchanged;
- private `LaneSpec` hashes differ from their released copies;
- non-default search policies change the lane id and spec hash;
- local reads, writes, compaction, and snapshots preserve visibility;
- portable export fails closed for a private lane without the release flag;
- the release flag is per-export and does not mutate the source;
- Python and Node both read a released snapshot with no account;
- Python and the edge validator agree on canonical hashes and lane ids;
- no billing, license, or network dependency is added.

**First slice shipped:** `SearchSpec` and lane-level `LaneSpec.visibility`,
`lane_visibility` in local snapshots, `MYCS3`, and shard manifests, the export
gate, CLI flags, Python/edge canonical parity, and Python/Node tests. The lane
catalog (`private/` then `public/` roots) is also shipped: `lane-add`,
`lane-list`, `lane-show`, and `lane-release` operate on those roots, and
`lane-recommend` selects from measured Pareto data (see `docs/LANES.md`).

## 1. Range-readable snapshots

**Problem.** A serverless function or browser should not download a 1 GB
snapshot to answer one query. `MYCS3` already keeps codes raw so a reader can
slice them, but it has no section directory, no per-section checksum, and no
IVF-list locality. A query cannot know which byte ranges to fetch without first
loading the manifest and index.

**Proposal.** Add a section directory to the snapshot format:

- header with format version and section table;
- offsets, lengths, and checksums per section;
- independently fetchable manifest, codes, coarse centroids, IVF lists, and
  payload index;
- IVF lists stored contiguously so a query fetches only probed lists;
- optional compression blocks with a block index;
- `RangeSource` interface in the core: filesystem, HTTP, S3, R2.

**Why it is different.** The snapshot becomes a queryable artifact over HTTP,
not just a file that must be copied locally. This is the enabling feature for
serverless, CDN, and browser modes.

**Acceptance.**

- a query fetches only the manifest and required sections;
- bytes read are reported and bounded;
- results match a full local read exactly;
- old `MYCS3` readers still work;
- a format version bump is documented with succession evidence.

**Status.** Shipped as `MYCS4` v1; `MYCS3` stays frozen and is still the default
writer. ADR-55 records the format decisions:

- 64-byte header with bytes 40-63 reserved and validated as zero;
- 32-byte section-directory entries with per-section CRC-32;
- `MYCS3` compatibility stays frozen; `MYCS4` is the range-readable export;
- IVF list locality is not persisted in v1; lists rebuild from labels on load;
- E8 IVF codes use the smallest safe integer dtype (`int8`, `int16`, `int32`, or
  `int64`) and promote automatically; D4 IVF codes stay `int64`.

The range readers and vector fanout are live. A future index revision may
persist IVF list offsets without changing `MYCS3` or `MYCS4` bytes.

## 2. Query budget API and planner

**Problem.** Most vector APIs expose `k` and maybe `nprobe`. Users actually care
about recall, latency, memory, and bytes read. Those are hidden implementation
details.

**Proposal.** A query can declare a budget:

```text
search(query, k=10, recall_target=0.95, latency_budget_ms=20, bytes_budget=...)
```

The planner chooses:

- flat vs IVF vs packed lane;
- candidate count and probe count;
- exact rerank or code-only;
- shards to contact;
- whether to fetch more sections.

The response includes an `explain` block: lane, index, candidates, shards,
bytes read, estimated recall, and actual latency.

**Why it is different.** It turns storage geometry into a service-level
contract. The user asks for an outcome, not an index knob.

**Status.** Shipped: `search_with_budget()`, CLI `--budget`/`--calibration`,
and the `explain` record; see `docs/BUDGET.md`.

**Acceptance.**

- measured recall and latency are reported honestly;
- the planner falls back when a budget cannot be met;
- results are deterministic for the same plan;
- `explain` matches actual bytes and shards;
- a calibration report covers synthetic and real corpora.

Do not claim a hard recall guarantee. Call it a target and report the estimate
and the measured result. The scale contract in
[PRD_SCALE.md](PRD_SCALE.md) owns the p99/QPS targets, corpora, and external
baselines that validate the planner.

## 3. Snapshot branches and time travel

**Problem.** A database that can only move forward is awkward for experiments,
rollbacks, audits, and local-first work. Copying a full snapshot for every
branch is wasteful.

**Proposal.** Treat a snapshot as an immutable base and a delta as a branch:

- a branch manifest references a base snapshot plus one or more deltas;
- reads overlay the delta;
- writes go to the branch delta;
- a branch can be compacted into a new base;
- garbage collection retires unreachable bases and deltas;
- one writer per branch.

**Why it is different.** It is cheap versioning built on the existing
succession and delta primitives, not a bolt-on backup system.

**Acceptance.**

- branch creation does not copy the base;
- branch reads are isolated;
- compacting a branch is deterministic;
- rollback is a manifest swap;
- GC never removes a reachable generation;
- tampered deltas are rejected.

**Status.** A local branch store ships with named snapshot copies, parent
lineage, diff, three-way merge, and checkout (`docs/BRANCHES.md`). The
delta-backed branch proposal below remains future work.

This is not multi-writer. Branches are separate single-writer histories.

## 4. Adaptive lane selection

**Problem.** Users should not need to know whether D4, E8, 6-bit, or another lane
is best for their data. The lane sweep already measures a Pareto frontier.

**Proposal.** On first compact, sample the corpus, evaluate a bounded lane set,
and choose a lane by a declared objective:

- smallest bytes within a recall target;
- lowest MSE within a byte budget;
- lowest-latency search within a recall target.

Store the choice and the evidence in the manifest. Re-evaluate on compact when
the distribution changes enough.

**Why it is different.** The geometry search becomes an automatic storage
optimizer, not a research demo.

**Status.** Partial: `mycelium/lane_select.py` ships `LaneSelector` and the
`lane-recommend` CLI over measured Pareto rows, with dimension, bytes, recall,
MSE, kernel, and preference filters. Automatic first-compact sampling and
manifest-recorded selection remain open.

**Acceptance.**

- chosen lane is within a stated gap of the best measured lane;
- selection is deterministic for the same sample and seed;
- the manifest records why the lane was chosen;
- a user can override the lane;
- re-evaluation does not silently change bytes without a new generation.

## 5. Vector-aware sharding

**Problem.** Key-hash sharding is simple but a vector query must ask every shard.
That is expensive in serverless mode.

**Proposal.** Add a shard strategy that routes by coarse centroid or IVF list:

- each shard owns a set of centroids;
- a query contacts the shards that own the nearest centroids;
- the manifest records centroid assignments and shard checksums;
- merge is global top-k with deterministic tie-breaking;
- rebalancing uses snapshot export/import and a manifest swap.

**Why it is different.** Sharding follows the geometry, so query cost scales
with the number of probed regions, not the total shard count.

**Acceptance.**

- recall matches a single-shard baseline within a stated tolerance;
- the query reports shards contacted and bytes read;
- rebalancing preserves checksums and top-k;
- stale manifests fail closed;
- updates have a documented path.

**Status.** Shipped: key-hash `ShardedDB` and vector-aware `VectorShardedDB`
with `VectorShardSpec`, `MYCS4` portable export, Python and Node fanout readers,
and receipts in `PRD_SCALE.md`. T235 adds `search_workers` for concurrent routed
shards and read-only `load_vectors=False` for graph shards; `get` fails closed
in index-only mode, and `ShardedDB` still loads every shard at open. T240 adds
`ShardedSearch`, a read-only handle that keeps `resident_shards` decoded at
once for 10M full-vector shard sets. T233-ROUTING adds `index_nprobe` to
separate routing probes from per-shard IVF probes and rejects 32-shard vector
routing as the next 10M build. Key-hash remains for exact KV; vector routing is
for ANN.

## 6. Query explain and observability

**Problem.** Vector search is opaque. Users cannot see why a query was slow or
why recall changed.

**Proposal.** Every query can return an explain record:

- lane and codec version;
- index and probe count;
- candidates scanned;
- exact rerank count;
- shards contacted;
- bytes read;
- cache hits;
- estimated recall;
- wall time.

**Why it is different.** It makes the geometry and the cost model visible. It
also gives the planner and benchmarks a shared vocabulary.

**Status.** Shipped with the query budget API; see `docs/BUDGET.md`.

**Acceptance.**

- explain matches actual counters;
- explain is optional and zero-cost when disabled;
- logs do not leak vectors or payloads;
- a benchmark can aggregate explain records.

## 7. Verifiable build receipts

**Problem.** T44 proves that a browser can submit a bounded receipt and a
trusted job can recompute it. That idea can cover more than lane votes.

**Proposal.** Generalize receipts to index builds and compactions:

- receipt includes corpus hash, lane, parameters, output snapshot hash;
- trusted job recomputes and compares;
- a snapshot can carry the build receipt that produced it;
- a reader can verify provenance without trusting the builder.

**Why it is different.** It gives portable snapshots a supply-chain story. A
downloaded snapshot can prove what produced it and that the bytes match.

**Acceptance.**

- tampered receipts are rejected;
- a deterministic build produces the same snapshot hash;
- verification is optional for normal reads;
- no arbitrary code runs;
- the receipt schema is versioned.

This is not a blockchain. It is a reproducibility and provenance record.

## 8. Browser-local private search

**Problem.** Sending queries and vectors to a server is a privacy and latency
cost. Many browser workloads are small enough to search locally.

**Proposal.** Load a snapshot or a range slice into browser memory, then query
it without a network call:

- snapshot fetched from a static host or CDN;
- codec and search in the shared JS codec; WASM is deferred;
- memory budget and eviction policy;
- no query upload;
- optional persistent cache later.

**Why it is different.** It combines the portable snapshot with the geometry
codec to make private, local vector search a deployment mode, not a demo.

**Acceptance.**

- query works offline after the snapshot is loaded;
- memory stays within a declared budget;
- results match Python/Node;
- no network calls after load;
- the UI states the privacy contract clearly.

## 9. Zero-copy reads and mmap

**Problem.** A Python/Node binding that copies every vector across the boundary
can lose the performance benefit of a native core.

**Proposal.** Expose borrowed buffers where the host supports them:

- mmap a snapshot in Python/Node;
- Rust core reads slices without copying;
- Python exposes `memoryview`/NumPy views where safe;
- Node exposes `Buffer` views;
- lifetimes are explicit and safe.

**Why it is different.** It makes the portable snapshot a first-class query
format, not an import step.

**Acceptance.**

- no full-snapshot copy on open;
- query results match the copying path;
- mutation after open is rejected or documented;
- benchmarks show the expected win;
- unsafe lifetimes are not exposed to users.

## 10. Local-first sync (later)

**Problem.** Local-first apps want offline writes and later reconciliation.

**Proposal.** Sync append-only deltas between peers, with explicit conflict
policy:

- per-device branch;
- vector clock or generation vector;
- deterministic merge for non-conflicting keys;
- conflict surface for conflicting keys;
- index rebuild from merged deltas.

**Why it is different.** It extends the snapshot/delta model to offline work.

**Status.** Research only. Do not start until branches and receipts are stable.
This is the feature most likely to turn into a distributed-systems project by
accident.

## 11. Encryption at rest (later)

**Problem.** Portable snapshots may live on object storage or be shared.

**Proposal.** Optional envelope encryption:

- per-snapshot data key;
- key wrapping by a user-provided key;
- encrypted sections with authenticated encryption;
- manifest remains readable enough to select a key;
- no key material in logs.

**Status.** Later. It needs a key-management story and a clear threat model.

## 12. SQL and dialect compatibility

**Problem.** Users and tools expect SQL. A vector database that cannot accept a
familiar query is a hard sell outside a narrow SDK audience.

**Proposal.** A SQL front-end that parses and plans into the same Mycelium
operations. Start with a documented single-table subset, then add writes,
aggregates, joins, and wire protocol. PostgreSQL + `pgwire` is stage 1;
the PostgREST-style HTTP read slice is shipped as stage 2, while Supabase
platform parity remains deferred. SQLite/D1 is shipped as a documented subset in
`PRD_SQLITE.md`, alongside PostgreSQL and MySQL. Treat AWS as a dialect family:
PostgreSQL first, then
MySQL/Redshift/Athena/Spark. PartiQL is not SQL.

**Why it is different.** It combines a familiar interface with the geometry and
portable snapshot underneath. It is not a second storage engine.

**Status.** PostgreSQL `pgwire`, MySQL wire, SQLite/D1, and the PostgREST-style
read slice are shipped for documented subsets. T230 adds `INSERT ... SELECT`,
set operations, recursive CTEs, and read-only views across all three dialects;
T231 tunes the shared SQL executor, T232 adds scalar and MySQL collation parity,
and T233 closes SQL edge and scan-cost gaps. T237-T239 add SQL compatibility
rounds, PostgreSQL table functions and LATERAL joins, and MySQL `JSON_TABLE`;
T241 adds dialect string aggregates. Supabase platform parity and AWS warehouse
dialects remain open.

See [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md) for levels, dialects, vector
syntax, semantics decisions, and testing.

## 13. Community dogfood

**Problem.** The community layer currently uses GitHub pull requests, static
JSON, and a bounded edge KV store. A database project should not power its own
roster, proposals, ballots, and receipts with a second ad hoc store.

**Proposal.** Store the community objects in MyceliumDB and export a read-only
`MYCS3` snapshot for the static site:

- roster, roles, and conflict-of-interest declarations;
- proposals and evidence links;
- ballots, tally, and sign-off records;
- lane submissions and receipt metadata.

The first slice is local/embedded. GitHub pull requests can remain the write and
review path; the generator writes the DB and exports the public snapshot. The
edge remains validation only.

**Why it is different.** It is a real workload for payload filters, key ranges,
conditional writes, batch writes, snapshots, portable export, and succession.
It also proves the product on the product.

**Status.** C1 shipped. `experiments.community_store` writes 26 community
records to MyceliumDB and exports a public `MYCS3` snapshot for `/community`,
which is linked from the site nav. The page shows the roster, ballot, vote, and
tally flow. Roster collection is open with 0 of 4 seats confirmed; the roster
and vote records stay empty until real people join. T42/T52 recorded a
maintainer decision to keep 6+5; ballots stay closed until four real people
fill the seats. Issue #119 and the `/community` form are the nomination paths.

**Acceptance.**

- roster, proposal, ballot, and receipt records round-trip through MyceliumDB;
- a generated `MYCS3` snapshot powers the static community page;
- no second database or writable edge is introduced;
- tampered or stale snapshots fail closed;
- a reproduce command and receipt are committed.

## 14. Browser benchmark arena

**Problem.** Users have hardware we do not. A local page can run fixed workloads
on their machine, show them how the engine behaves, and produce opt-in field
reports that point at real memory, stability, and optimization problems. It also
dogfoods the browser-local path on real devices.

**Proposal.** A `/bench` page similar to the lane lab:

- a Web Worker runs fixed workloads, so the UI stays responsive and the tab
  stops when closed;
- workloads: build, batch put, search, mixed read/write, delete/compact, reload;
- row tiers: 1k, 10k, 100k, 1M, gated by a memory budget and a clear warning;
- metrics: p50/p95/p99, QPS, heap/RSS where available, bytes per code, build
  time, errors, and coarse device class;
- results stay local by default; “Export JSON” works from every completed report with no network call;
- “Submit report” is explicit opt-in, aggregate-only, rate-limited, and never
  includes vectors, keys, payloads, identifiers, IP addresses, or a full UA;
- the page states which engine path it used. The first slice uses the browser
  codec/index path; full MyceliumDB browser mode waits for a browser write path.

**Why it is different.** It turns real devices into a bug-finding and
optimization surface without turning the project into a telemetry harvester. It
is also a live demo: users can see the same codec that ships in `mycelium-db`
running on their own machine.

**Status.** B1 shipped the local arena. `/bench` runs six fixed workloads at
1k/10k/100k/1M rows in a Web Worker, labels every result `field`, and checks
every tier against a 512 MiB memory estimate. The default 32D 1M tier
estimates 355 MiB and runs unless the browser refuses allocation; higher
dimensions or a lower budget fail closed with a typed error. The controlled
scale evidence remains S1/S2 in `PRD_SCALE.md`; field reports are labeled
separately.

**Acceptance.**

- a fixed seed and fixed workload produce the same work on every run;
- the page runs without a network call after load;
- 1M rows either completes within the memory budget or fails closed with a typed
  message;
- no upload happens without an explicit consent action;
- a submitted report has no raw data, identifiers, or full UA;
- a reproduce command and a committed example report exist.

## Explicit non-goals

- Multi-writer consensus or distributed transactions.
- A blockchain, token, or crypto incentive.
- Arbitrary code execution in the grid.
- A full SQL standard or a second storage engine. SQL is a front-end over the
  same engine; see [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md).
- An HNSW clone with no geometric or portability advantage.
- Silent recall guarantees that the planner cannot measure.
- A million-scale or competitor-parity claim before the `PRD_SCALE.md` harness
  and baselines exist.
- Serverless writes before a consistency model is proven.
- A community layer on a second database or ad hoc KV when MyceliumDB can serve
  it (ADR-53).
- Automatic browser telemetry or a benchmark claim built from uncontrolled field
  reports.

## Prioritization

### Shipped

- public/private lanes and the local lane catalog;
- range-readable `MYCS4` v1 and vector-aware sharding;
- query budget API and `explain`;
- SQL compatibility for the documented PostgreSQL, MySQL, SQLite/D1, and
  PostgREST-style read subsets;
- local snapshot branches, diff, merge, and checkout;
- community dogfood and the browser benchmark arena;
- codec discovery follow-ups 1-8: fixed profiles, package CLI, reproduction
  verifier, codec scaffold and parity gate, arena transform/fit proposals,
  `/ideas` hypotheses and negative-results archive, safe issue triage, and the
  `/lab` custom lane builder. Community seats and ballots (follow-up 9) stay
  blocked until four real seats exist; see
  [PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md).

### Open

- automatic adaptive lane selection on first compact (`lane-recommend` is
  shipped);
- browser-local private search;
- zero-copy reads and mmap;
- verifiable build receipts beyond T44;
- local-first sync;
- encryption at rest.

## Acceptance for range reads, budgets, and delta-backed branches

The first two conditions below are met by shipped slices; the third remains
open:

1. a serverless read fetches less than the full snapshot and returns exact
   results;
2. a query budget produces a measured recall/latency report and a truthful
   explain record;
3. a branch can be created, written, compacted, and rolled back without copying
   the base snapshot; the local branch store copies the base today, so this
   remains open.

## Open questions

1. ~~Is `MYCS4` the range-readable format, or can `MYCS3` gain a compatible
   section table?~~ Resolved: `MYCS4` v1 is the range-readable format; `MYCS3`
   stays frozen (ADR-55).
2. Do we compress sections independently, or only the code section?
3. ~~Is the budget API a hard cap or a target with a fallback?~~ Resolved: it
   is a target with explicit fallback records (`latency_budget_exceeded`,
   `bytes_budget_exceeded`, `candidates_not_supported`) and `budget_met`, not a
   hard cap.
4. How much recall drift is acceptable for vector-aware sharding?
5. ~~Do branches need merge, or only independent histories?~~ Resolved: local
   diff, three-way merge, and checkout ship; delta-backed branches remain open.
6. Is snapshot provenance a default field or an optional sidecar?
7. What is the browser memory budget?
8. Which feature is the first public differentiator: serverless range reads,
   budgeted search, or snapshot branches?

## Success definition

A user can point Mycelium at a snapshot over HTTP, ask for a recall/latency
budget, see exactly what the planner did, and get the same answer as a local
read. A branch can be created and rolled back without copying the base. A shard
query touches only the geometry it needs.

Those are features a generic vector DB does not get for free from Mycelium's
existing primitives.
