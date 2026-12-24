# PRD - mycelium

**Version:** current release; canonical in `pyproject.toml`
**Status:** active research, working end to end  
**Updated:** 2026-12-17

## Agent brief

- **Build:** the product database package, not the research lab.
- **Start here:** the package quality bar and the current `TASKS.md`.
- **Do not:** import experiments, web assets, or edge functions into the base
  package; make a frontier lane the default without evidence; break the
  one-writer contract.
- **Done when:** `from mycelium import MyceliumDB` works, the package tests pass,
  and the docs match the shipped behavior.
- **Read next:** `PRD_INDEX.md`, `TASKS.md`.

## North star

Make vector storage a geometric, decodable, portable primitive, and make better
geometry easy to discover, prove, and adopt.

The store thread and the geometry lab stay connected:

- the geometry lab explores 4D shapes, duoprisms, lattices, and projections;
- the store thread turns a chosen geometry into a fixed-width codec lane with a
  portable manifest;
- the lane program turns codec discovery into a measurable, community-reviewable
  Pareto frontier.

Origin: intersecting two 12-5 duoprisms (`{5}x{12}`), a toroid with hard edges.
D4 and E8 are the first production lanes; the duoprism work is the long-range
geometry bet.

Shared-engine direction: [PRD_ENGINE.md](PRD_ENGINE.md) proposes one Rust core
for formats and storage semantics, with first-class Python and Node bindings.
Runtime and packaging plans are in [PRD_RUNTIMES.md](PRD_RUNTIMES.md); the
scale, benchmark, and reliability contract is in
[PRD_SCALE.md](PRD_SCALE.md); differentiated features are in
[PRD_FEATURES.md](PRD_FEATURES.md); codec discovery is in
[PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md); SQL compatibility is in
[PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md); writable serverless decisions are
in [PRD_SERVERLESS_WRITES.md](PRD_SERVERLESS_WRITES.md).

## Package quality bar

The installed package is the product. Frontier lanes, browser jobs, and
community votes do not excuse a slow, bloated, or awkward dependency in a user's
project. Every release keeps a clean path:

- `from mycelium import MyceliumDB` works with the base install;
- `import mycelium` loads no `experiments`, `web`, `functions`, `plot`, or
  `experiments` extras;
- the default lane is competitive; users can choose another lane without an API
  change;
- import, put, search, first compact flush, and portable export are measured
  separately (`docs/PACKAGE.md`);
- one writer per path, context-managed close, closed-state errors, WAL replay,
  and atomic snapshot replace are pass/fail (`docs/DB.md`).

A benchmark winner that degrades the installed path does not become the default.

## What ships now

- Geometry core: duoprisms, intersections, Penrose/cut-and-project helpers,
  regular polytopes, projections.
- D4 and E8 quantizers; packed E8 residual and packed D4 codecs.
- `MyceliumKV`: persistent put/get/delete/nearest with WAL, compact snapshots,
  flat and PQ/IVF indexes, and an optional graph (HNSW) lane.
- `MyceliumDB`: open, put, get, delete, search, batch writes, filtered counts,
  deletion, payload updates, key ranges, bounded counts, flush, portable
  export.
- SQL: PostgreSQL `pgwire`, MySQL wire, SQLite/D1 HTTP, an embedded SQLite
  connector, a shared parser, planner, and executor, `EXPLAIN`,
  `INSERT ... SELECT`, set operations, bounded recursive CTEs, read-only views
  across all three dialects, a PostgREST-style read slice, and a JSON HTTP API
  with scoped bearer keys.
- `MYCS3` and `MYCS4`: checksummed portable snapshots; `MYCS4` adds a section
  directory, per-section CRC-32, range reads, and an optional codec descriptor.
- Branches, managed backups, explicit transactions, local and HTTP
  replication, and an opt-in change feed with rotation and checkpoints.
- Node CLI and Vant connector: create, compact, read, write, filter, search,
  and verify snapshots; browser/Node `MYCS4` range readers.
- Lane identity: `LaneSpec` plus `SearchSpec` and public/private visibility;
  local snapshots, portable snapshots, and shard exports carry
  `lane_visibility`, and portable export is gated by `release_lane`.
- Delta journal: `MYCD3` puts/tombstones, CRC32, auto-compaction, batched replay.
- Python portable reader and delta writer for Node snapshots.
- Local key and vector shard contracts with checksummed manifests and fanout.
- Labs: task log, laws, experiments, decisions, glossary, codec-search framing.

## Runtime modes

One engine, one snapshot format, five product runtime shapes. A mode is a
deployment profile, not a second database.

| Mode | State | Contract |
| --- | --- | --- |
| Local / embedded | shipping | one writer per path, local files, CLI |
| Server | shipping | one writer service, HTTP clients, read replicas |
| Serverless read | shipping | immutable object-store snapshots, range reads |
| Browser | lab | shared JS codec, local memory, no query upload |
| Site / operations | design; runbook ready | on-prem or factory site, offline writes, store-and-forward |

Edge Functions stay a bounded validation surface, not a database runtime.
Site/operations is the enterprise/industrial shape for business backends,
factory-floor services, and automation gateways. It is not embedded safety
certification. See [PRD_RUNTIMES.md](PRD_RUNTIMES.md).

Scale is a separate contract: tiers, corpora, external baselines, p99/QPS, RSS,
and fault-injection gates live in [PRD_SCALE.md](PRD_SCALE.md). No runtime is
"supported" without a report for its tier.

## Operating cadence

The project needs a stable main thread as the idea space grows.

1. **One active task at a time.** Tasks are numbered `T*` in `labs/TASKS.md`,
   with explicit acceptance criteria and a handoff note.
2. **PRD is intent, TASKS is execution.** Change the PRD only when the product
   direction changes; change `TASKS.md` every session.
3. **Evidence over claims.** `labs/LAWS.md` holds empirical regularities,
   `labs/THEOREMS.md` holds math status, `labs/EXPERIMENTS.md` holds reproduce
   commands. Negative results stay.
4. **Decisions are durable.** Material choices go in `labs/DECISIONS.md` with
   context, decision, why, and consequences.
5. **Every release updates `CHANGELOG.md`, `pyproject.toml`, and the version
   exposed by `mycelium.__version__`.** Release notes are user-facing, not a task
   log.
6. **Commit to `staging`, fast-forward `main`, push both.** No PR unless the user
   asks. Main deploys the static site.
7. **Design notes do not become side quests.** Capture the idea, queue one
   concrete task, return to the active task.

## Users and flows

Three surfaces share one engine: hobbyist, developer, agent. See
`labs/USER_FLOWS.md` for the onboarding, vocabulary, and marketing starter.

## Users

- Researchers exploring lattice/quantization geometry.
- Engineers who need compact, decodable vector storage.
- Vant/Node users who need a local vector connector.
- Future community contributors who want to propose, benchmark, and debate
  codec lanes.

## Storage succession

Storage succession is the product's long-horizon promise: a corpus must survive
the storage mechanism. Codecs, snapshot formats, shard counts, and indexes will
change; keys, payloads, rollback, and future writes must not.

The first proof is `docs/SUCCESSION.md` and
`labs/data/succession_report.json`. It migrates one deterministic corpus through
exact, D4, E8, chained E8, four shards, and portable `MYCS3`, then verifies
rollback, post-migration mutation, and tamper rejection. Compact generations
report reconstruction error and recall rather than claiming byte equality.

A succession change is not a default change. `SuccessionPolicy` filters by
changed fields, reconstruction loss, and recall; a human still chooses and signs
off. Automatic promotion remains out of scope until a community vote or an
explicit maintainer decision and a migration drill exist.

## Requirements

Functional:

- fixed-width `encode(vector) -> bytes`, `decode(bytes) -> vector`;
- `put/get/delete/nearest`;
- snapshot + delta persistence across Python and Node;
- codec/params carried in the manifest; unknown codecs fail closed;
- full-save compaction and delta replay;
- deterministic experiments with committed reports.

Non-functional:

- pure Python/numpy reference implementation;
- Node reader/writer for portable snapshots;
- no hidden services;
- static site built from `web/` with `npm run build`; `web/dist` is generated
  and ignored;
- tests for every codec/format claim the store relies on;
- a reproducible scale harness and a published report for every scale claim;
- fault-injection, fuzz, and soak gates for durability claims.

## Codec lane program

A lane is a codec plus a search profile:

```text
LaneProfile = CodecSpec + SearchSpec + visibility
CodecSpec   = kernel + fit + quantizer + residual + packing
SearchSpec  = flat/ADC/IVF/graph/... + candidate budget
```

Keep them separately versioned, then compose them into a default profile. A
codec can be good under ADC and bad under exact search; a search policy can hide
codec weaknesses. The leaderboard must state both. The shipped data class is
`LaneSpec`; `CodecSpec` and `LaneProfile` are design vocabulary for the lane
program, not separate runtime classes.

Lifecycle:

```text
proposed -> measured -> reproduced -> vetted -> accepted -> default
                                                        \-> deprecated
```

Promotion to the default requires:

- conformance tests in Python and Node;
- fixed-corpus benchmark and reproducible report;
- proof or a stated empirical claim;
- review and community consensus, or an explicit maintainer decision when no
  community quorum exists;
- a versioned release; old readers keep reading old lanes.

The leaderboard is a Pareto frontier over bytes/code, reconstruction error,
top-1/recall, build/encode/decode time, and memory. One scalar score is not
enough.

Community submissions are data-only: a `LaneSpec` plus result JSON, not an
executable decoder. The server re-runs or verifies winners. New kernels arrive
as reviewed code PRs with conformance tests. See `labs/CODEC_SEARCH.md`.

### Public and private lanes

Visibility is a property of the whole lane, not just its codec:

- **public**: the codec and search recipe may travel in a portable manifest.
  Built-in lanes are public.
- **private**: the owner has not released the lane. It works locally, but a
  portable export fails closed until the owner explicitly releases it.

`LaneSpec` carries the search half (`SearchSpec`: policy, candidate budget,
nprobe, rerank) alongside the codec half. Both are data-only. A private lane can
keep its search identity out of published artifacts, just as it keeps fitted
centers local. The current `MYCS3` carries codec parameters and
`lane_visibility`, not a runtime search plan; `SearchSpec` is lane identity and
validation metadata today. The SQL planner executes query budgets and payload
predicates, not `SearchSpec`; using it as a runtime search plan remains future
work.

Visibility defaults to public so built-in lanes and existing public codec-only
hashes do not move. A user-authored lane that should stay local must be marked
private (`visibility="private"` or `--lane-visibility private`); there is no
provenance-based automatic private default. Release is an explicit,
per-artifact action: `--release-lane` writes `lane_visibility: "public"` and the
codec recipe into that exported `MYCS3`; it does not mutate the local database
or publish anything else. If you model the released copy as a `LaneSpec`,
`release()` returns the public hash; the private collection keeps its own hash
and remains readable. Lane ids carry `.private` only for private lanes, and
`.search-...` only when the search half is non-default, so existing public
codec-only ids and hashes do not move.

Private is not a paid tier and not encryption. It is publication control:
no account, no license check, no server call, and no charge for keeping a lane
or its PRD private. This follows the OSS/Creadev rule that the user decides what
to release. A private snapshot still contains its fitted parameters, so secrets
belong in encryption or access control, not in the visibility flag.

Acceptance for the first slice:

- `LaneSpec` round-trips public/private visibility and default/non-default
  search without changing existing public codec-only hashes;
- `MyceliumKV`, `MyceliumDB`, and `MYCS3` preserve `lane_visibility` for the
  combined index + codec lane;
- `export` refuses a private lane unless `release_lane=True` is explicit;
- a released export is readable by Python and Node without an account;
- Python and the edge validator compute the same canonical hash and lane id;
- tests cover the gate in Python, the CLI, and Node.

The local lane catalog is shipped: `lane-add`, `lane-list`, `lane-show`, and
`lane-release` operate on `private/` and `public/` roots; `lane-recommend`
selects from measured Pareto data (see `labs/USER_FLOWS.md` and
`docs/LANES.md`). It stays data-only and adds no paid private path.

## Community dogfood

The community layer runs on MyceliumDB itself. A database project should not
power its own roster, proposals, ballots, and receipts with a second ad hoc
store.

C1 shipped as a local vertical slice: MyceliumDB holds the community objects, a
generator exports a read-only `MYCS3` snapshot for the static site, and the edge
remains validation only. `/community` is linked from the site nav and shows the
roster, ballot, vote, and tally flow. Roster collection is open with 0 of 4
seats confirmed; ballots stay closed until four real people fill the seats, and
the empty seats are not filled with fake voters. T42/T52 is decided by a
single-maintainer decision: keep 6+5. Issue #119 stays open for a future
four-seat vote. See ADR-53 and ADR-63 in [DECISIONS.md](DECISIONS.md).

## Non-goals (for now)

- Running arbitrary community code.
- A distributed production database with multi-writer consensus or cross-shard
  transactions. The site/operations runtime and read replicas are runtime
  profiles over one engine, not a second database.
- A safety-certified automotive controller or an ISO 26262 claim.
- A community layer backed by a second database or ad hoc KV when MyceliumDB can
  serve it.
- GPU/SIMD kernels.
- Replacing every vector index; the target is a credible, narrow lane.
- Letting a leaderboard winner silently change an existing collection's codes.

## Success metrics

- recall@10 at fixed candidate budget on real embeddings;
- p50/p95/p99 at a fixed recall target, not only a best-case point;
- QPS at 1M queries/day and 1M queries/hour;
- bytes per vector, bytes per code, and bytes read per query;
- RSS per 1M vectors and cold-start time;
- exact decode/round-trip and quantization error;
- build/encode/decode and compaction time;
- recovery time and acknowledged-write loss after a crash;
- Python/Node byte-for-byte compatibility;
- lane frontier coverage: how many non-dominated lanes we can explain.

## Milestones

- M1 (done): D4 quantizer, integer keys, 24-cell viewer, D4 index, D4-PQ.
- M2 (done): real embeddings, packed codes, honest baseline.
- M3 (done): IVF, E8 comparison, lane registry.
- M4 (done): KV API, WAL, durable portable snapshots, Node connector, vertical
  slice.
- M5 (open): geometry validation and duoprism sweeps; not on the critical path.
- M6 (done): T33 lane harness and T34 leaderboard/promotion.
- M7 (in progress): T35 worker done; T36 production Pages deploy and KV binding done (staging preview degraded, optional); T37 local shard contract done; T38 portable export done; T39/T40 real holdout done; T41 promotion dry run done; T42 binding gates resolved by a maintainer decision; T43 local browser lab done; T44a-h done including production receipt smoke and kill-switch drill; T45 package vertical slice done; T46 DB contract done. T42/T52 recorded a maintainer decision to keep 6+5; no community ballot, roster, or fake voters exist.
- M8 (design): runtime family extended to site/operations; scale, benchmark,
  reliability, and query-service contracts drafted in
  [PRD_SCALE.md](PRD_SCALE.md) and [PRD_RUNTIMES.md](PRD_RUNTIMES.md). No full
  site/operations build commitment until the S7 pilot produces evidence; the
  24-hour soak gate is complete (T228).

## Release process

1. Run `python -m pytest -q` and the sidecar tests.
2. Rebuild committed reports and run `npm run build`; `web/dist` is generated
   and ignored, and committed release data is `web/src/data/releases.json`.
3. Update `CHANGELOG.md` under `Unreleased`.
4. Bump every version surface checked by `scripts/check_release.py`
   (`pyproject.toml`, `mycelium/__init__.py`, `Cargo.toml`,
   `crates/mycelium-core/pyproject.toml`, `package.json`, `package-lock.json`,
   `Cargo.lock`) when releasing.
5. Commit `staging`, fast-forward `main`, push both; main deploys.

## Open forks

- How much fit cost is acceptable for static snapshots versus live writes?
- Can 12-5 duoprism blocks mix with E8/D4 at a fixed code width?
- What fixed corpus predicts full-corpus ranking without overfitting?
- Is site/operations the first enterprise runtime after server, or does the
  server earn that slot first?
- Which scale tier is the first public claim: 1M vectors or 1M queries/hour?
- Does 10M require further vector-aware sharding? T233 rejected 32-shard
  vector routing as the next 10M build; the current path is key-hash sharding
  with the graph lane and bounded parallel fanout.
- How much of the Vant mesh vocabulary should mycelium adopt without coupling
  the storage runtime to Vant?
