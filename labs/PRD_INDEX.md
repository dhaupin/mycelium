# PRD index

**Status:** active
**Updated:** 2026-12-11
**Purpose:** entry point for agents and humans. Pick one PRD, respect its gates,
and leave the repo with evidence.

## How to use this index

1. Read this page.
2. Read the agent brief at the top of the chosen PRD.
3. Check the PRD is not blocked.
4. Add the task to `TASKS.md` before editing code.
5. Implement the smallest slice that satisfies the acceptance evidence.
6. Update `TASKS.md`, the PRD, and any ADR before stopping.
7. Stop at a gate. Do not cross a no-go to make a demo work.

If two PRDs disagree, the more specific PRD wins for its scope, and the conflict
goes into `DECISIONS.md`.

## Order

| Order | PRD | Builds | Status | Depends on | Start here |
| --- | --- | --- | --- | --- | --- |
| 0 | [PRD.md](PRD.md) | product contract and release bar | active | - | package quality bar |
| 0b | [PRD_REPO.md](PRD_REPO.md) | monorepo layout, `web/` root, OSS readiness | active (R0 done) | - | R1 after Phase 0 |
| 1 | [PRD_ENGINE.md](PRD_ENGINE.md) | shared core contract, then Rust byte core | active (Phase 0) | PRD.md | Phase 0 |
| 2 | [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md) | PostgreSQL SQL + `pgwire`; Supabase HTTP stage 2 | planned | engine contract | C0 corpus |
| 3 | [PRD_RUNTIMES.md](PRD_RUNTIMES.md) | packaging, local/server/serverless read/browser/site operations, sharding | planned | engine Phase 3/4 | R0 packaging |
| 3b | [PRD_SCALE.md](PRD_SCALE.md) | scale tiers, external benchmarks, p99/QPS, reliability gates | proposed | S0 can start now; S3+ engine Phase 4 | S0 contract |
| 4 | [PRD_FEATURES.md](PRD_FEATURES.md) | differentiated features | active (feature 0 shipped) | engine Phase 2/3 | P0 format decisions |
| 5 | [PRD_SERVERLESS_WRITES.md](PRD_SERVERLESS_WRITES.md) | managed single-writer serverless writes | decisions needed | runtimes + engine | S0 decisions |
| 6 | [PRD_SQLITE.md](PRD_SQLITE.md) | SQLite dialect and D1-style HTTP, separate lane | later | shared SQL core | S0 corpus |

## Current next action

**Engine Phase 0:** the format spec and `MYCS4` section plan are drafted in
[../docs/FORMAT.md](../docs/FORMAT.md) and
[../docs/FORMAT_PLAN.md](../docs/FORMAT_PLAN.md). The cross-language
conformance harness is in progress. Before freezing the format, decide the
section directory and byte ranges needed for range-readable snapshots.

R0 is complete: Pages root is `web`, output is `dist`, Functions are
`web/functions`. The active site migration from the Python-generated
`web/dist` tree to the coreforge shell is tracked in
[COREFORGE_MIGRATION.md](COREFORGE_MIGRATION.md); it supersedes ADR-36 after
cutover. Do not start the Rust spike until Phase 0 and Phase 1 are complete.

The scale contract is in [PRD_SCALE.md](PRD_SCALE.md). S0 and S1 are done.
S2's FAISS slice is measured; pgvector and Qdrant remain unrun because the
workspace has no Docker daemon. Do not claim million-scale or competitor parity
before S2 is complete and S5 reliability gates pass.

The community layer is paused behind ADR-53 and C1: roster, proposals, ballots,
and receipts must run on MyceliumDB and export a read-only `MYCS3` snapshot
before T42 real votes or T52 roster collection. B1, the browser benchmark arena,
is design-only: fixed local workloads and opt-in aggregate field reports, never
an automatic upload or a substitute for S1/S2.

## Gates

| Gate | Pass condition | If it fails |
| --- | --- | --- |
| Engine Phase 2 | Rust core matches Python bytes and is not slower than the JS codec | keep Python/JS, record no-go |
| SQL native compatibility | `pgwire`, `pg_catalog`, and `information_schema` pass the corpus | call it "Postgres-style SQL", not native |
| Serverless writes | durable commit, idempotency, lease fencing, crash tests | do not ship writable serverless |
| SQLite lane | documented subset passes corpus; no file-format claim | ship dialect only, or defer |
| Packaging | install works without a Rust/C compiler | fix packages before release |
| Scale claim | S1 report + baseline table + reliability gates | do not publish a million-scale or competitor claim |
| Community layer | C1 stores roster/proposals/ballots/receipts in MyceliumDB and exports a read-only snapshot | do not launch on a second database or ad hoc KV |
| Browser field reports | B1 is opt-in, aggregate-only, labeled `field`, and has no raw vectors, keys, IDs, IPs, or full UA | do not auto-upload or use field data as a scale claim |

## Definition of ready

A PRD is ready to start when:

- its agent brief is filled in;
- dependencies are satisfied or explicitly waived;
- the first task has a test or artifact;
- no open question blocks the first slice;
- the task is in `TASKS.md`.

## Definition of done

A PRD slice is done when:

- acceptance evidence is committed;
- tests pass in CI;
- docs and ADRs match the code;
- `TASKS.md` has the next unblocked task;
- no no-go was crossed silently.

## Lanes

- **Repo:** `PRD_REPO.md`. Monorepo layout, `web/` root, OSS files.
- **Engine:** `PRD_ENGINE.md`. Shared bytes, bindings, conformance.
- **Compatibility:** `PRD_COMPATIBILITY.md`. PostgreSQL first, `pgwire` gate,
  Supabase-style HTTP stage 2.
- **SQLite:** `PRD_SQLITE.md`. Separate lane. Do not block Postgres on it.
- **Runtimes:** `PRD_RUNTIMES.md`. Packages, local/server/serverless read,
  browser, and site/operations.
- **Scale:** `PRD_SCALE.md`. Tiers, external benchmarks, p99/QPS, reliability.
- **Serverless writes:** `PRD_SERVERLESS_WRITES.md`. Decisions before code.
- **Features:** `PRD_FEATURES.md`. Differentiators after the core is stable.

## No-go list

These are not allowed without a new ADR:

- a second storage engine for SQL or SQLite;
- claiming native Supabase/RDS before `pgwire` and catalogs pass;
- SQLite file-format compatibility;
- pure stateless writable serverless as a v1 promise;
- a Rust toolchain requirement for normal installs;
- arbitrary code execution in the grid;
- multi-writer consensus or cross-shard transactions;
- changing snapshot bytes without a succession plan;
- publishing under a package name the project does not own;
- claiming million-scale, competitor parity, or a safety/ISO certification
  without the harness, baselines, and evidence path;
- a community layer backed by a second database or ad hoc KV when MyceliumDB can
  serve it (ADR-53);
- automatic browser telemetry or a benchmark claim built from uncontrolled field
  reports.
