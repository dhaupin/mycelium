# Labs

Working notes for the mycelium research program. The goal is to keep a
long-running, exploratory repo coherent across sessions: what we are building,
what we have shown, what we only believe, and what to do next.

Start here:

- [`PRD_INDEX.md`](PRD_INDEX.md) - agent entry point: order, gates, first action.
- [`TASKS.md`](TASKS.md) - live task list, acceptance criteria, handoff notes.
- [`PRD.md`](PRD.md) - what the store is for, requirements, milestones.
- [`COREFORGE_MIGRATION.md`](COREFORGE_MIGRATION.md) - completed site migration checklist and evidence.
- [`PRD_REPO.md`](PRD_REPO.md) - monorepo layout, `web/dist` Pages output, OSS readiness.
- [`PRD_ENGINE.md`](PRD_ENGINE.md) - shared Python/Node engine architecture and phased plan.
- [`PRD_RUNTIMES.md`](PRD_RUNTIMES.md) - packaging, local/server/serverless/browser/site operations, and sharding.
- [`PRD_SCALE.md`](PRD_SCALE.md) - scale tiers, external benchmarks, p99/QPS, and reliability gates.
- [`PRD_LIVE_DOCS.md`](PRD_LIVE_DOCS.md) - live stats frames and docs freshness hooks across root docs, docs site, labs, and the web.
- [`PRD_CODEC_STATUS.md`](PRD_CODEC_STATUS.md) - declared codec lane status, multiple frontrunners, and public promotion records outside GitHub.
- [`PRD_FEATURES.md`](PRD_FEATURES.md) - differentiated features and prioritization.
- [`PRD_COMPATIBILITY.md`](PRD_COMPATIBILITY.md) - PostgreSQL + `pgwire`; Supabase HTTP stage 2.
- [`PRD_CONNECTORS.md`](PRD_CONNECTORS.md) - engine-side adapters, connectors, connector x adapter matrix, `/srv` and typed EFI bridges.
- [`PRD_SQLITE.md`](PRD_SQLITE.md) - SQLite/D1 dialect lane, separate from Postgres.
- [`PRD_SERVERLESS_WRITES.md`](PRD_SERVERLESS_WRITES.md) - writable serverless decisions.
- [`PRD_TEMPLATE.md`](PRD_TEMPLATE.md) - required structure for new PRDs.
- [`THEOREMS.md`](THEOREMS.md) - mathematical claims and their status.
- [`LAWS.md`](LAWS.md) - empirical regularities with parameters and caveats.
- [`EXPERIMENTS.md`](EXPERIMENTS.md) - experiment log and reproduce commands.
- [`DECISIONS.md`](DECISIONS.md) - decisions and why we made them.
- [`GLOSSARY.md`](GLOSSARY.md) - terms (D4, 24-cell, duoprism, ADC, PQ, ...).
- [`USER_FLOWS.md`](USER_FLOWS.md) - hobbyist, developer, and agent surfaces.
- [`LANE_DEFAULT.md`](LANE_DEFAULT.md) - default lane and promotion checklist.
- [`../CHANGELOG.md`](../CHANGELOG.md) - release history (Keep a Changelog).

## Rules

1. A claim is either **proved**, **known** (with a reference), **verified**
   (test/experiment), or **open**. Do not upgrade status without a check.
2. Every number in `LAWS.md` names its dataset, parameters, and command.
3. Negative results stay in the record. They are the most useful part.
4. `TASKS.md` is the handoff document. Update it before stopping.
5. `PRD_INDEX.md` is the agent entry point. Pick one unblocked PRD and respect
   its gates; do not cross a no-go to make a demo work.
6. `labs/data/` holds small committed reports the site can read without
   rerunning a download.

## Live lane frame

<!-- live-frame:lanes -->
**Lane frontier** · scope 20newsgroups-lsa holdout, 64D · Stable is the default lane; frontier rows are measured candidates.

| lane | status | bytes | recall@10 |
| --- | --- | --- | --- |
| packed-residual-e8 6+5 | stable | 93 B | 96.8% |
| d4.v1.d64.b4.q2 | frontier | 16 B | 11.6% |
| d4.v1.d64.b4.q3 | frontier | 24 B | 55.0% |
| d4.v1.d64.b4.q4 | frontier | 32 B | 77.1% |
| d4.v1.d64.b4.q5 | frontier | 40 B | 88.5% |
| d4.v1.d64.b4.q6 | frontier | 48 B | 92.9% |
| d4.v1.d64.b4.q7 | frontier | 56 B | 94.9% |
| d4.v1.d64.b4.q8 | frontier | 64 B | 96.3% |
| e8.v1.d64.b8.q3.r6 | frontier | 77 B | 96.0% |
| e8.v1.d64.b8.q4.r5 | frontier | 77 B | 95.9% |
| e8.v1.d64.b8.q5.r4 | frontier | 77 B | 95.8% |
| e8.v1.d64.b8.q6.r3 | frontier | 77 B | 95.9% |
| e8.v1.d64.b8.q5.r5 | frontier | 85 B | 96.9% |
| e8.v1.d64.b8.q8.r3 | frontier | 93 B | 97.2% |
| e8.v1.d64.b8.q5.r7 | frontier | 101 B | 97.6% |
| e8.v1.d64.b8.q6.r6 | frontier | 101 B | 97.3% |
| e8.v1.d64.b8.q7.r5 | frontier | 101 B | 97.4% |
| e8.v1.d64.b8.q6.r7 | frontier | 109 B | 97.3% |
| e8.v1.d64.b8.q8.r5 | frontier | 109 B | 97.5% |
| e8.v1.d64.b8.q6.r8 | frontier | 117 B | 97.8% |
| e8.v1.d64.b8.q7.r8 | frontier | 125 B | 98.3% |
| e8.v1.d64.b8.q8.r8 | frontier | 133 B | 98.4% |

Generated from [labs/data/lane_default.json](data/lane_default.json) and [labs/data/lane_real_report.json](data/lane_real_report.json). Raw frame: [live-frame.json](../web/public/data/live-frame.json).
<!-- live-frame:lanes -->

The frame is generated from committed receipts by `scripts/live_frame.py`.
[`LAWS.md`](LAWS.md) stays the pinned historical record.

## Current state (2026-12-17)

- D4 quantizer: exact decoder, integer keys, 24-cell Voronoi cell.
- D4 4D index: 99.7% recall@10 at 8.8% candidates on synthetic data, about 3.5x
  faster on the 20k run and 2.9-3.8x across the scaling series; 96.4% at 21.5%
  on real PCA-4 embeddings.
- D4-PQ: 13.5x variable-length compression, 96.0% recall@10 on synthetic 64D;
  15.6x and 97.1% on real 64D LSA embeddings with affine normalization.
- Packed 6-bit codes: 48 bytes/vector (5.3x), MSE 0.0025, 96.9% recall@10.
- IVF coarse quantizer: 99.9% recall@10 at 5.9% scanned on synthetic 64D;
  96.9% at 28% scanned on real 64D (2.1x faster than flat ADC).
- E8-PQ: 6.4% lower G than D4; MSE -34% at the same scale, synthetic recall
  99.1% vs 96.8% at 300 candidates; real LSA recall saturated.
- KV store: `put`/`get`/`delete`/`nearest` with flat, D4-PQ, E8-PQ, IVF, and
  E8-IVF backends; 0.27 ms IVF at 99.7% recall.
- Warm snapshots persist index state: 2.49-2.73 MB for 10k x 64D, first query
  after load 4-6 ms (was 1.3-1.8 s).
- Packed E8: 49 bytes vs D4's 48 at 6 bits; MSE -30% synthetic, -21% real LSA.
  Naive doubled-coordinate packing loses to D4; sharing the parity bit wins.
- Binary WAL: 5k x 32D puts = 0.749 MB, 43 ms replay; a 5k batch is one frame
  and one fsync (62 ms). Legacy JSON WALs still load.
- Compact snapshots: 0.953 MB for 10k x 64D at 99.0% recall; exact is 2.38 MB.
  Compact E8-PQ is cold; compact flat keeps the 6.2 ms first query.
- Incremental compact writes: 1k new vectors in 0.51 s, 35 ms flush, 9.2x faster
  than a full save; 0.165 MB code WAL, 99.4% recall after replay.
- Vant sidecar: 918 Vant doc chunks at 384D, 287 ms batch index, 0.746 MB
  compact snapshot, 26.6 ms average search.
- Compressed portable snapshot (MYCS2 at the time): 0.747 MB, 21.5 ms Node load,
  and 0.8 ms search without the sidecar; `MYCS3` adds the trailing SHA-256.
- Writable snapshot (MYCS2 at the time): Node adds a vector (58 ms) and saves
  (30.5 ms); reload self-hit true. `MYCS3` later adds checksums.
- Batch write: 100 vectors, 75 ms batch, 32.4 ms save, 100/100 self-hits.
- Delete: 918 -> 917; deleted ID absent; 50/50 remaining self-hits.
- Batch delete: 100 IDs, 30 ms batch, 27.5 ms save, zero ghost hits.
- Vertical slice: 500 puts, WAL replay to 515, 0.051 MB MYCS3, Node top-1.
- Codec lanes: E8 93 B/code vs D4 48 B/code; both Node-readable.
- Delta journal: 100 appends in 30.3 ms / 0.160 MB; full save compacts.
- Delta integrity: CRC32 per record; corrupt/truncated rejected; auto-compaction.
- Delta tombstones: 20 deletes in 5.4 ms; reload 938; 20/20 survivors.
- Batched replay: 26.3 ms vs 145.6 ms sequential, 5.5x.
- Python reader: 938 keys match Node; 60 delta records / 20 tombstones.
- Python writer: 40 records / 20 tombstones; Node 918 keys match and compacts.
- Lane sweep: 56 candidates, 15 Pareto lanes, 56/56 cache reuse.
- Lane leaderboard: 15 rows; validator + default/promotion docs.
- Community worker: E8 6+5 reproduced; edge validator in `web/functions/`.
- Shard contract: 4 local shards, exact global top-k, checksummed manifest.
- Portable shards: per-shard MYCS3 + Node top-1 exact at recall@10 0.9958.
- Real holdout: 22 Pareto lanes; E8 6+5 96.8% at 93 B, E8 7+5 97.4% at 101 B.
- Lane visibility: public/private scope on `LaneSpec`, `SearchSpec` identity,
  `lane_visibility` in local/MYCS3/shard manifests, export gate; Python/edge
  canonical parity. `SearchSpec` is not a runtime query planner yet.
- Promotion: T225 records a maintainer decision to keep 6+5; no community
  ballot or fake roster exists; the default lane is unchanged.
- Browser lab: 56 default lanes plus 6 opt-in high-recall lanes (62 total),
  1-1000 runs; 5 runs in 1.85 s; no upload path.
- Community store: 26 records in MyceliumDB, public `MYCS3` + pointer +
  receipt, `/community`; roster collection open with 0 of 4 seats confirmed,
  ballots closed; maintainer decision record included.
- Browser arena: six fixed workloads at 1k/10k/100k/1M, `/bench`, typed 512 MiB
  gate, committed 1k field example.
- Graph profiles: true SIFT 10M M8 0.978 recall at 3.63 ms p50 / 276 QPS;
  M12 0.996 at 4.53 ms / 223 QPS; M16 remains 0.998 at 5.37 ms / 187 QPS (T229).
- Shard fanout: T235 adds `search_workers` and read-only index-only handles to
  `ShardedDB`/`VectorShardedDB`; T236 measures the product path. True SIFT 1M
  graph search goes from 3.70 ms / 279 QPS (one worker) to 2.13 ms / 477 QPS
  (four workers) at 1.000 recall; 10M index-only gives 0.996 recall at
  2.68 ms / 375 QPS and 8.76 GB. T240 adds bounded `ShardedSearch` for 10M
  full-vector shard sets. T233-ROUTING rejects 32-shard vector routing as the
  next 10M build.
- SQL surface: T230 adds `INSERT ... SELECT`, `UNION`/`INTERSECT`/`EXCEPT`,
  `WITH RECURSIVE`, and read-only views across PostgreSQL, MySQL, and SQLite;
  T231 tunes the shared executor, T232 adds scalar and MySQL collation parity,
  and T233 closes SQL edge gaps. T237-T239 add compatibility rounds, PostgreSQL
  table functions and LATERAL joins, and MySQL `JSON_TABLE`; T241 adds dialect
  string aggregates. T430-T446 add `ROWS FROM`, calendar `generate_series`,
  bare-number intervals, array element access and `ANY`/`ALL` subqueries,
  partial AND pushdown, `VALUES` rows and expressions, named windows,
  grouping sets, locking clauses, temporary tables, and `DEFAULT` in inserts.
  The corpora pass PostgreSQL 116/116, MySQL 102/102, and SQLite 64/64, and
  shared conformance passes 15/15; see `docs/SQL.md`.
- Main-thread tasks through T446 are recorded; T438-T439 add official pools,
  symbiont mode, the `/pools` page, local work and pool progress, and the
  colony device roster. T228 completed the 24-hour soak gate run (run
  `49800274737`, 86,400.048 s, 0 errors). T10 remains an open research fork;
  T11 closed negative. C1 shipped the community store and `/community`; B1 shipped
  `/bench`. T42/T52 recorded a maintainer decision to keep 6+5; roster
  collection is open at `/community` with 0 of 4 seats confirmed, and ballots
  stay closed until four real people fill the seats.
- Release lane: the published release is live on npm, PyPI, PyPI native (four
  wheels), and crates.io; the latest cut is in the ledger ahead of registry
  publish. T161 creates the GitHub Release object; T162
  verifies the served artifacts by hash; T163 was the first live exercise of
  both jobs. The rendered lane now makes `release` wait for all four publishers
  and `verify` check npm and the GitHub Release through `coreforge
  verify-release`; `scripts/verify_release.py` remains a manual check. The
  24-hour soak gate is complete (T228, run `49800274737`, receipt
  `labs/data/t228_soak_24h.json`); the S7 site/operations pilot remains open.
- Site/docs: coreforge 1.11.0 builds 29 routes from `site.config.js` +
  `web/src` + `web/public`; `web/dist` is generated and ignored. Docs deploy to
  `https://docs.creadev.org/mycelium`.
- DB contract: one writer lock, context close, iteration, closed errors.
- Package slice: `MyceliumDB`, `MyceliumKV`, `LaneSpec`, and `SearchSpec` public
  API; 512x64D put 11.8 ms, search 0.086 ms.
- Web cutover: Pages root `web`, output `dist`, Functions `web/functions`.
- Deploy/agent runbooks: `../DEPLOY.md`, `../AGENTS.md`.
- Codec-search framing: `labs/CODEC_SEARCH.md`.
- Runtime family extended with a site/operations profile for on-prem and
  factory-floor deployments; scale, benchmarking, and reliability contract
  drafted in `labs/PRD_SCALE.md`. No universal million-scale claim yet.
