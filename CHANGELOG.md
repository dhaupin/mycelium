# Changelog

All notable changes to Mycelium are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `LaneSpec` plus fixed-corpus E8/D4 sweep, JSONL score cache, and Pareto report.
- Static lane leaderboard, data-only submission schema/validator, and default
  lane/promotion policy.
- Hobbyist, developer, and agent user-flow framing.
- Root `DEPLOY.md` and `AGENTS.md` runbooks, with Pages Functions and coreforge
  guidance.
- Fixed-corpus lane worker and bounded Pages Function edge validator.
- Edge free-tier guards: 60s cooldown, failure denylist, optional `LANE_EDGE_KV`.
- Local shard contract: SHA-256 key routing, per-shard snapshots, checksummed
  manifest, global top-k fanout.
- Portable shard export: per-shard `MYCS3` + Node `ShardedSnapshot` fanout.
- `HUMANS.md`, with README as the lander/docs router.
- Real-corpus lane sweep + holdout frontier on the generated leaderboard.
- Promotion dry run: proposal, role panel, dissent, quorum, and advisory result.
- Local browser lane lab: opt-in Web Worker, 56 lanes, 1-1000 runs, no upload path.

## [0.1.0] - 2026-12-08

Research preview: geometry core, persistent KV, portable snapshots, Node
connector, delta journal, and Python portable reader.

### Added

- 4D geometry core: duoprisms, intersections, Penrose/cut-and-project helpers,
  regular polytopes, quaternions, and projections.
- D4 and E8 quantizers, D4 cell index, D4-PQ, E8-PQ, and IVF indexes.
- Packed E8 residue and packed D4 codecs with a lane registry.
- `MyceliumKV` with flat/PQ/IVF indexes, WAL replay, compact snapshots, and
  `MyceliumDB` facade.
- `MYCS3` checksummed, fsynced portable snapshots; `MYCS1`/`MYCS2` remain
  readable.
- Node/Vant connector: E8 read/write, batch add/delete, durable save, and
  static snapshot demos.
- Delta journal `MYCD3`: puts, tombstones, CRC32, auto-compaction, and batched
  replay.
- Python portable reader for `MYCS3` + `MYCD3`; `MyceliumKV.from_portable` and
  `MyceliumDB.open_portable`.
- Python `MYCD3` writer: `append_delta`, `PortableSnapshot.append`/`delete_bulk`,
  and Node write/read/compact round-trip.
- Labs: PRD, task log, laws, experiments, decisions, glossary, codec-search
  framework, and committed JSON reports.
- Static Cloudflare Pages site built by `python -m experiments.build_web`.

### Changed

- Node appends now write only delta records instead of rewriting the full
  snapshot; T27 reduced 100 appends to one small journal.
- Codec dispatch is manifest-driven; unknown codecs fail closed.
- Delta replay is batched in one rebuild (T30).

### Fixed

- Node E8 decoder residual bit offset: residuals started at bit 0 instead of
  `base_nbytes * 8`; fixed before T27 self-hit measurements.
- Corrupt and truncated delta journals now fail with clear checksum/truncation
  errors.

### Security

- Community codec submissions are data-only; no arbitrary decoder execution is
  planned.
- Browser receipts now versioned; legacy first-device export accepted.
- Package-first surface: `MyceliumDB`, `MyceliumKV`, `LaneSpec`; quickstart + vertical-slice benchmark.
- DB contract: exclusive writer lock, context-managed close, iteration/items, closed-state errors.
- Reusable project subagents: lane scout, break hunter, Vant bridge; own branch, staging PR.
- Documented OpenHands Cloud Canvas agentic flow and human launch/review steps.
- Node 7+5 conformance cleared at 101 B/code.
