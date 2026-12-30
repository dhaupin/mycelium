# Labs

Working notes for the mycelium research program: what we are building, what we
have shown, what we only believe, and what to do next. The live queue and
handoff are in [TASKS.md](TASKS.md); completed narrative is in
[TASKS_ARCHIVE.txt](TASKS_ARCHIVE.txt).

## Start here

- **Agents and product:** [PRD_INDEX.md](PRD_INDEX.md), [PRD.md](PRD.md), [TASKS.md](TASKS.md), [PRD_FEATURES.md](PRD_FEATURES.md), [USER_FLOWS.md](USER_FLOWS.md), [../CHANGELOG.md](../CHANGELOG.md).
- **Architecture and runtimes:** [PRD_ENGINE.md](PRD_ENGINE.md), [PRD_REPO.md](PRD_REPO.md), [PRD_RUNTIMES.md](PRD_RUNTIMES.md), [PRD_SCALE.md](PRD_SCALE.md), [PRD_LIVE_DOCS.md](PRD_LIVE_DOCS.md), [LANE_DEFAULT.md](LANE_DEFAULT.md).
- **Codecs, lanes, SQL, extensions:** [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md), [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md), [PRD_CONNECTORS.md](PRD_CONNECTORS.md), [PRD_SQLITE.md](PRD_SQLITE.md), [PRD_SERVERLESS_WRITES.md](PRD_SERVERLESS_WRITES.md), [PRD_TEMPLATE.md](PRD_TEMPLATE.md).
- **Records and evidence:** [THEOREMS.md](THEOREMS.md), [LAWS.md](LAWS.md), [EXPERIMENTS.md](EXPERIMENTS.md), [DECISIONS.md](DECISIONS.md), [GLOSSARY.md](GLOSSARY.md), [COREFORGE_MIGRATION.md](COREFORGE_MIGRATION.md), [TASKS_ARCHIVE.txt](TASKS_ARCHIVE.txt).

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

## Current state (2026-12-28)

- **Default lane:** `packed-residual-e8` 6+5. T42/T52 record the maintainer decision to keep 6+5; no confirmed community roster or ballot exists (0 of 4 seats; nomination runs through the lane_vote_nomination issue
template).
- **SQL surface:** PostgreSQL 123/123, MySQL 107/107, and SQLite 70/70 corpora pass; shared conformance passes 15/15. Grammar covers `INSERT ... SELECT`, set operations, recursive CTEs, views, table functions, `LATERAL`, `ROWS FROM`, JSON operators and `JSON_TABLE`, dialect string aggregates, row values and `VALUES` queries, PostgreSQL arrays and casts, grouping sets, named windows, locking clauses, temporary tables, and calendar `generate_series` (`docs/SQL.md`).
- **Forage and pools:** official `mycelium-pools@1` catalog; `forage` commands for run, verify, pools, work, devices, keygen, colony join/status/publish/claim, and symbiont mode (local by default; `--publish` uses a separate compute chain); see `docs/FORAGE.md` and `docs/SYMBIONT.md`.
- **Release:** the published release is live on npm, PyPI, native PyPI (four wheels), and crates.io; the latest cut is in the release ledger ahead of registry publish. T161-T163 exercised the release lane, and `scripts/verify_release.py` stays a manual check.
- **Site and docs:** coreforge 1.11.3 builds 30 routes from `site.config.js` + `web/src` + `web/public`; `web/dist` is generated and ignored; docs deploy to `https://docs.creadev.org/mycelium`.
- **Shards and graph:** local key-hash and vector-aware shards, `search_workers`, read-only index-only handles, bounded `ShardedSearch`; 32-shard vector routing rejected as the next 10M build. Graph profiles and SIFT receipts stay in `LAWS.md` and `labs/reports/`.
- **Long soak:** the 24-hour gate passed in T228 (run `49800274737`, 86,400.048 s, 0 errors), and the local T461-DOCS-WE5NG run completed 86,400.045 s with 0 errors, 0 WAL repairs, 222.1 MB peak RSS, and p99 154.642 ms (report `labs/reports/T461_SOAK_24H.md`); resumable runs and hosts are in `docs/SOAK.md`.
- **Open:** S7 site/operations pilot, codec proposals (`docs/CODEC_PROPOSALS.md`), research fork T10 (T11 closed negative), and community roster seats.
- **History:** the earlier 2026-12-17 metric snapshot, task narrative, and coreforge migration checklist are archived in [TASKS_ARCHIVE.txt](TASKS_ARCHIVE.txt); pinned measurements remain in [LAWS.md](LAWS.md).
