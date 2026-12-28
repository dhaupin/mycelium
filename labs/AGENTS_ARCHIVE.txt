# AGENTS.md - working conventions for agents on mycelium

This file is the agent cheat sheet and persistent memory. Humans are the primary
audience; this exists so the next session does not re-learn the same lessons.

Current notes (2026-12-27) - symbiont milestone

- `mycelium forage symbiont` is the opt-in idle-cycle forager. It uses a
  separate compute identity (`MYCELIUM_SYMBIONT_*`) and chain, a bounded
  `--share` duty cycle, an active-minute cap, and a receipt cap. It never reads
  the user's collection.
- `mycelium/gistory.py` now wraps the published `gistory-sync>=1.3.0`; Mycelium
  keeps the relay env, bounded 429/503 retries, and own-read semantics.
- Receipts bind to unit, spec, foray, corpus, pins, and shard; `forage verify`,
  `publish`, and colony merges reject an unbound or rehashed receipt.
- Official pools are shipped data at `mycelium/data/pools/official.json`, not a
  chain or a membership. `mycelium forage pools` lists them; `--pool '*'` is the
  catch-all and combines all four. `forage symbiont` is local by default and
  needs no token; `--publish` sends receipts to a compute colony. A colony is a
  Gistory chain; the relay has no pool object.
- Docs: `docs/SYMBIONT.md` and `docs/FORAGE.md`; see Read first. The design is
  recorded at `CreadevOrg/theorums/threads/mycelium-db/symbiont-mode/` and
  `threads/mycelium-db/official-pools/`.
- Release is still the maintainer's call; the local wheel includes
  `symbiont.py`, `forage.py`, `pools.py`, `colony.py`, and `gistory.py` plus the
  official pool catalog.

Read first:

- [HUMANS.md](./HUMANS.md) - human on-ramp, architecture, T36 operations
- [README.md](./README.md) - lander and docs router
- [DEPLOY.md](./DEPLOY.md) - deploy, Cloudflare Pages, release, coreforge
- [docs/PUBLISHING.md](./docs/PUBLISHING.md) - npm phone lane, PyPI, crates, OIDC, tag flow
- [labs/PRD_INDEX.md](./labs/PRD_INDEX.md) - agent entry point: PRD order, gates, first action
- [labs/PRD.md](./labs/PRD.md) - intent, users, runtime modes, cadence, lane program
- [labs/USER_FLOWS.md](./labs/USER_FLOWS.md) - hobbyist, developer, and agent onboarding, vocabulary, and shared marketing starter
- [labs/PRD_RUNTIMES.md](./labs/PRD_RUNTIMES.md) - local/server/serverless/browser/site runtimes
- [labs/PRD_SCALE.md](./labs/PRD_SCALE.md) - scale tiers, benchmarks, p99/QPS, reliability gates
- [labs/PRD_CONNECTORS.md](./labs/PRD_CONNECTORS.md) - engine adapters, connectors, connector x adapter matrix, `/srv`/EFI bridges
- [docs/SOAK.md](./docs/SOAK.md) - long soak checkpoint/resume, retention, 24h hosts
- [labs/TASKS.md](./labs/TASKS.md) - live task log and handoff
- [CHANGELOG.md](./CHANGELOG.md) - release history
- [docs/CODEC_PROPOSALS.md](./docs/CODEC_PROPOSALS.md) - find and submit a codec or lane (start here)
- [docs/FORAGE.md](./docs/FORAGE.md) - pinned forays, signed receipts, official pools, local views, and colony sync
- [docs/SYMBIONT.md](./docs/SYMBIONT.md) - opt-in idle-cycle foraging, consent caps, and the separate compute chain
- [labs/CODEC_SEARCH.md](./labs/CODEC_SEARCH.md) - lane/search framing and idea list
- [docs/CODECS.md](./docs/CODECS.md) - codec registry contract, submission checklist, promotion bar
- [docs/ALGORITHMS.md](./docs/ALGORITHMS.md) - data-only algorithm arena and proposal check
- [labs/LANE_DEFAULT.md](./labs/LANE_DEFAULT.md) - default lane + promotion
- [docs/SHARDING.md](./docs/SHARDING.md) - local shard contract and limits
- [docs/PROMOTION.md](./docs/PROMOTION.md) - lane promotion and T41 dry run
- [docs/VOTES.md](./docs/VOTES.md) - decision packet, maintainer path, COI, quorum, authority
- [docs/MIGRATION.md](./docs/MIGRATION.md) - lane migration and rollback
- [docs/BROWSER_COMPUTE.md](./docs/BROWSER_COMPUTE.md) - opt-in browser compute contract
- [docs/FORMAT.md](./docs/FORMAT.md) - shared byte formats: `MYCS3`, `MYCD3`, packed codes, checksums
- [docs/SQL.md](./docs/SQL.md) - SQL adapters, connectors, D1, and `/srv`
- [labs/PRD_SQL_ROW_VALUES.md](./labs/PRD_SQL_ROW_VALUES.md) - SL9: row
  values, target-list SRFs, and what must never be stored
- [srv/CONTRACT.md](./srv/CONTRACT.md) - sidecar `/health`, `/call`, `/stop`, and EFI
- [docs/FORMAT_PLAN.md](./docs/FORMAT_PLAN.md) - `MYCS4` section-directory plan
- [docs/HOSTS.md](./docs/HOSTS.md) - canonical host, direct Pages origin, shard fallback
- [docs/SUBAGENTS.md](./docs/SUBAGENTS.md) - parallel lane scout, break hunter, and Vant bridge agents
- [docs/TASK_IDS.md](./docs/TASK_IDS.md) - portable task-key grammar, nonce, allocation, migration
- [docs/NATIVE.md](./docs/NATIVE.md) - optional PyO3 codec and `MYCELIUM_NATIVE` modes
- [docs/EXTENSIONS.md](./docs/EXTENSIONS.md) - adapter, connector, and `/srv` contracts, schemas, and gates

## What this repo is

Mycelium is a 4D-geometry research project and a database/KV engine. The store
thread turns lattice geometry into fixed-width codec lanes, portable snapshots,
and cross-language delta journals. The geometry lab remains a separate research
fork.

The current public surface is a coreforge React site built from `site.config.js`
and `web/src` into `web/dist`, with Python and Node reference implementations
behind it. There is no production backend service.

## North star: the package is the product

The installed `mycelium` package is the product. Research lanes, browser jobs,
leaderboards, and community votes are inputs; they never excuse a slow, bloated,
or awkward dependency in a user's project.

Before calling a release good:

- `import mycelium` must not pull `experiments`, `web`, `functions`,
  `mycelium_ext`, `plot`, or `experiments` extras.
- `MyceliumDB`, `MyceliumKV`, `LaneSpec`, and `SearchSpec` remain the clean
  public surface.
- The default lane must be competitive and safe; a user can choose another lane
  without changing the API.
- `python -m examples.quickstart` must work with the base install.
- Measure import, put, search, flush, and export separately.
- The DB contract is pass/fail: one writer per path, context-managed close,
  closed-state errors, WAL replay, and atomic snapshot replace. See
  `docs/DB.md`.

See `docs/PACKAGE.md`. A frontier result does not override that bar.

## Contributing a codec or lane

Start with [docs/CODEC_PROPOSALS.md](./docs/CODEC_PROPOSALS.md). It is the one
path for a person or an agent who wants to test a lane or propose a new codec.
Ask one question first: does the idea need new bytes or a new decoder?

- **No, a registered codec with new parameters will do.** Run
  `mycelium lane bench <lane-id> --profile fixed-384 --output /tmp/lane-result.json`,
  verify it with `mycelium lane verify /tmp/lane-result.json` or validate it with
  `mycelium lane submit /tmp/lane-result.json`, and open an issue with
  `.github/ISSUE_TEMPLATE/lane_result.md`. The legacy worker
  (`python -m experiments.lane_worker --lane <lane-id> --output /tmp/lane-result.json`)
  and validator remain valid. Fixed profiles `fixed-64/128/384/768`, the
  optional `digits-64` holdout, `/lab`, and the `/ideas` hypothesis and
  negative-results archive are documented in `docs/CODEC_PROPOSALS.md`.
- **Yes, a new codec, kernel, transform, or fit is needed.** Copy
  `labs/data/algo_submission_example.json`, run
  `python -m experiments.algo_arena --check-submission /tmp/proposal.json`, and
  open an issue with `.github/ISSUE_TEMPLATE/codec_proposal.md`. Transform and
  fit proposals select allowlisted arena settings; `scripts/codec_scaffold.py`
  and `scripts/check_codec_parity.py` support in-process code. Follow the pull
  request checklist in `docs/CODECS.md`. Safe issue triage lives in
  `scripts/validate_issue.py` and labels valid/invalid/needs-json submissions
  without running the command field.

A JSON submission never runs code. A proposal is not a lane. A new codec enters
as an opt-in pilot after review, golden fixtures, Node parity, and fail-closed
tests. Only a recorded decision and a release can change the default lane
(`labs/LANE_DEFAULT.md`). Negative results stay documented. External
contributors do not invent a task key; a maintainer assigns one when the work is
picked up.

## Agentic development flow

The project runs on **OpenHands Cloud Canvas** at
[app.all-hands.dev](https://app.all-hands.dev). A conversation is a sandboxed
runtime with the repository checked out; the visible Canvas link is the audit
trail. There is no hidden local worker.

### Main thread vs subagents

- The **main thread** owns direction, reviews, merges, `staging`, and `main`.
  It follows the direct branch flow unless the user asks for a PR.
- A **subagent** owns one bounded investigation, runs in its own sandbox, and
  works on its own branch. It never merges and never writes `main`.
- Subagent definitions live in `.agents/agents/*.md`; see
  `docs/SUBAGENTS.md`. They are discovered at conversation start, not hot-reloaded.

### The three agents

| Agent | Surface | Branch | PR |
| --- | --- | --- | --- |
| `mycelium-lane-scout` | shapes, codec lanes, Pareto sweeps | `scout/...` | `staging` |
| `mycelium-break-hunter` | DB/WAL/snapshot/lock/shard/receipt failures | `hunter/...` | `staging` |
| `mycelium-vant-bridge` | Python/Node/Vant parity | `vant/...` | `staging` |

### Launch contract

Every subagent prompt must be self-contained and include:

1. `Repository: dhaupin/mycelium. Base branch: staging.`
2. `Read .agents/agents/<name>.md and follow it exactly.`
3. Its unique branch name and the branch prefix.
4. `Do not touch main. Do not force-push. Do not merge.`
5. `Commit, push, and open a PR whose base is staging. If auth is unavailable,
   commit and report the exact push/PR command.`
6. One bounded hypothesis and one reproducible result.
7. Local temp data only; no network beyond git/GitHub; no secrets.
8. `Task ID: T###-LANE-<nonce>`, allocated by the main thread. Do not choose
   your own ID. The PR title starts with the full key.

The Cloud API form is:

```http
POST https://app.all-hands.dev/api/v1/app-conversations
Authorization: Bearer $OPENHANDS_API_KEY
Content-Type: application/json

{
  "initial_message": {"content": [{"type": "text", "text": "<self-contained prompt>"}]},
  "selected_repository": "dhaupin/mycelium",
  "selected_branch": "staging",
  "title": "Mycelium <agent>: <bounded task>"
}
```

`POST` may return a start task. Poll
`GET /api/v1/app-conversations/start-tasks?ids=<start_task_id>` until
`app_conversation_id` exists. Check status with
`GET /api/v1/app-conversations?ids=<conversation_id>`. Event history is at
`GET /api/v1/conversation/<conversation_id>/events/search?limit=100`.
Never print or commit `OPENHANDS_API_KEY` or `GITHUB_TOKEN`.

### Task IDs

A new task key is `T<number>-<LANE>-<nonce>`. The lane suffix is part of the
key; the nonce is five Crockford Base32 characters. Legacy T1-T254 keys
without a nonce stay valid. Allocate before branching:

```bash
python scripts/task_ids.py next --lane SQL
python scripts/task_ids.py check
```

`next` scans `labs/TASKS.md`, reports, receipts, and open PR titles, bodies, and
changed files. It fails closed if GitHub auth is unavailable; `--offline` is the
explicit local-only escape hatch. `check` runs in CI and rejects duplicate full
keys, duplicate base keys, and new keys without a nonce.

The main thread allocates every key and puts the full key in the subagent
prompt. A subagent must not choose its own ID. Add the reservation row to
`labs/TASKS.md` before implementation, and start the PR title with the full key.
Unmerged work renumbers; merged IDs are frozen and get an alias note. The
portable protocol is in `docs/TASK_IDS.md`.

### Review and merge

- Read the agent's report and its PR before merging.
- Run the relevant Python, Node, and sidecar tests on the branch.
- Only the main thread merges. A subagent report is evidence, not authority.
- Prefer a squash/merge into `staging` after review, then fast-forward `main`.
- Do not let a subagent modify `site.config.js`, `web/src`, `web/public`,
  `web/functions/`, `pyproject.toml`, or the default lane without an explicit
  task.

### Concurrency

Run at most three subagents at once, one per branch prefix. They get separate
sandboxes; never let two agents share a worktree or branch. Poll at a human
cadence rather than tight-looping.

- Start all planned subagents in one call so they run in parallel. Do not wait
  for one subagent's result before you start the next. Use a new call only when
  a task needs the result of an earlier one.

### Parallel lane protocol (2026-12-12)

The active split is one integration lane and one hypha lane:

| Lane | Branch | Owns | Merge |
| --- | --- | --- | --- |
| Integration | `staging` | direction, shared docs, review, tests, merges, release sync | direct; fast-forward `main` only at a gate |
| Hypha | `hypha/<topic>` | one bounded task from its launch prompt and its feature files | PR base `staging`; squash merge; never merges itself |

The earlier hypha branch name is `hypha-linux-aarch64-wheel` (S3E). Check for
a stale remote `hypha` ref before creating `hypha/<topic>`; use
`hypha-<topic>` in the meantime.

Rules:

1. Hypha starts with `git fetch origin` and
   `git switch -c hypha/<topic> origin/staging`. Never reuse a branch after its
   PR is merged.
2. Before every push, rebase on `origin/staging`. Do not force-push a branch
   under review unless the main thread asks.
3. One writer per branch and worktree. Do not edit another lane's files.
4. These files are main-owned: `AGENTS.md`, `labs/TASKS.md`,
   `labs/PRD_SCALE.md`, `CHANGELOG.md`, `README.md`, `pyproject.toml`,
   `site.config.js`, `web/src`, `web/public`, `docs/`, and `web/functions/`.
   Hypha writes feature reports under
   `labs/reports/` and puts any shared-doc edit in the PR body; main applies it
   after review.
5. Main runs the full Python and Node suites on `staging` after each merge.
   Only main merges. A green PR is evidence, not authority.
6. After a merge, hypha starts a fresh branch from the new `origin/staging`;
   do not keep working on the merged branch.
7. Current integration scope: post-#63 staging verification, S3/S5 evidence,
   and release sync. Current hypha scope: the bounded task named in its launch
   prompt. Do not expand it without a new task.

## Layout

```text
.agents/agents/           reusable lane scout, break hunter, Vant bridge
mycelium/                 core Python package: DB, store, codecs, engine
  geometry/               duoprisms, Penrose, polytopes, projections
  lattice/                D4 / E8 quantizers
  store/                  KV, indexes, codecs, deltas, LaneSpec, sharding
  portable.py             MYCS1/2/3/4 writer + reader
  portable_reader.py      Python reader for Node snapshots + deltas
  db.py                   MyceliumDB facade
mycelium_ext/             optional adapters, connectors, and /srv package
  adapters/               engine adapter registry; SQL is one family
  adapters/sql/           PostgreSQL/MySQL/SQLite dialect semantics
  connectors/             engine connector registry; SQL and HTTP families
  connectors/sql/         pgwire, mysql_wire, D1 protocol surfaces
  connectors/http_api_server.py  stage-2 JSON HTTP surface
  connectors/http_replicas.py    read-only HTTP replica cluster
  srv/                    typed sidecar/EFI contract
srv/                      /srv contract + optional Julia sidecar
experiments/              reproducible benchmarks + legacy site builder
scripts/ops/              community audit runner + local soak/scale wrappers
integrations/vant/        Node/Vant connector and demos
sql/corpus/              committed PostgreSQL, MySQL, and SQLite corpora
site.config.js            site identity, routes, theme, docs URL
web/src/                  React pages and shell components; pages.css is site-owned
web/public/               static inputs, data, headers, redirects
web/functions/           Pages Function edge validator
packs/public/            site-owned extension packs; packstruct lints, poststruct can arm
tests/                    Python tests
labs/                     PRD, tasks, laws, decisions, reports, lane program
docs/                     findings + lane documentation
schemas/                  adapter, connector, and /srv JSON schemas
web/dist/                 generated site output; ignored, never committed
CHANGELOG.md              Keep a Changelog
DEPLOY.md                 deploy/release runbook
```

## Commands

```bash
python -m pytest -q
python scripts/check_docs.py
python scripts/task_ids.py check
python scripts/task_ids.py next --lane SQL
python scripts/check_release.py
python scripts/check_extensions.py
python scripts/check_published.py
python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py
python -m examples.quickstart
python -m experiments.package_vslice
python -m experiments.db_vslice
python -m experiments.filter_receipt
python -m experiments.sql_corpus
python -m mycelium --help
python -m mycelium serve-snapshots --help
python -m mycelium_ext.connectors.sql --help
node integrations/vant/bin/mycelium-db.js --help
npm ci && npm ci --prefix web && npm run build && npm run doctor
python3 experiments/scale_contract.py manifest
python3 experiments/scale_run.py --corpus synthetic --count 100000 --dim 64 --queries 100
python3 experiments/scale_run.py --corpus sift1m --data-dir /tmp/sift-128-euclidean.hdf5
python -m experiments.sql_bulk_insert --rows 12000 --chunk 1000
python -m experiments.sql_conformance
python -m experiments.lane_vote_packet --validate
python -m experiments.lane_vote_collect status
python -m experiments.vector_stream_scale --corpus clustered --count 1000000 --dim 64 --queries 100 --shards 8 --index flat --nprobe 1 --root /tmp/vector-1m --portable /tmp/vector-1m-portable --out /tmp/vector-1m.json
python -m experiments.search_gate --baseline labs/data/search_perf_baseline_20k.json --candidate /tmp/search-perf.json
python scripts/ops/audit.py doctor
python scripts/ops/audit.py soak --level smoke
python scripts/ops/audit.py soak --level 24h --resume
python scripts/ops/audit.py scale --profile sift100k --data-dir /data/sift.hdf5
python scripts/ops/audit.py scale --profile sift1m --data-dir /data/sift.hdf5
python scripts/ops/audit.py solve --jobs 20
python -m experiments.query_slo --help
python3 experiments/scale_shards.py --corpus sift1m --count 200000 --index e8ivf --nprobe 8
python -m experiments.range_read_receipt --count 2000
python -m experiments.remote_token_receipt --count 2000
python -m experiments.reliability --soak-seconds 60 --rss-interval 5 --window-seconds 10
python -m experiments.reliability --soak-only --soak-dir /tmp/soak --soak-seconds 86400 --retain-cycles 100 --checkpoint-interval 60
python -m experiments.reliability --resume --soak-dir /tmp/soak --soak-seconds 86400 --retain-cycles 100
python -m experiments.baselines --data /workspace/data/sift-128-euclidean.hdf5
python -m experiments.lane_sweep
python -m experiments.search_perf --count 100000 --dim 64 --queries 200
python -m experiments.replica_slo --out labs/data/s4_replicas.json
python -m experiments.replica_memory --count 100000 --dim 64 --workers 4
python -m experiments.sharded_db
mycelium lane bench e8.v1.d64.b8.q6.r5 --profile fixed-384 --output /tmp/lane-result.json
mycelium lane verify /tmp/lane-result.json
mycelium lane submit /tmp/lane-result.json
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5 --output /tmp/lane-result.json
python -m experiments.lane_submit --result /tmp/lane-result.json
python -m experiments.algo_arena --check-submission labs/data/algo_submission_example.json
python scripts/codec_scaffold.py --codec-id demo-lattice --dim-multiple 8 --out /tmp/demo-lattice
python scripts/check_codec_parity.py --all --json
python scripts/validate_issue.py --body-file /tmp/issue.md
node --test tests/lane_edge.test.mjs
node --check integrations/vant/lib/mycelium-snapshot.js
git diff --check
```

Parallel subagents are defined in `.agents/agents/`; see `docs/SUBAGENTS.md`.
Each works on its own branch and opens a PR to `staging`, never `main`.

To refresh `web/public/data` or the generated `web/public/js/codec-core.js`,
run `python -m experiments.build_web` deliberately, then `npm run build`. That
legacy builder also writes `web/dist`, which is ignored.

`web/dist/` is generated and ignored. Do not hand-edit it; edit `web/src`,
`web/public`, or `site.config.js`, run `npm run build`, and run
`npm run doctor`. `/` is the product home, `/hobbyist`, `/developer`, and
`/agent` are the audience lanes, `/research` is the geometry hub, and the
technical proof pages stay under `/d4-store`, `/lanes`, `/succession`, and
`/lab`. The Jekyll docs live in `docs/` and deploy to
`https://docs.creadev.org/mycelium`.

## Working rules

1. **One active task at a time.** The current task is the first `in_progress`
   row in `labs/TASKS.md`. Finish it, update the handoff, then stop.
2. **PRD is intent; TASKS is execution.** Start from `labs/PRD_INDEX.md`; read
   the chosen PRD's agent brief and no-gos before coding. Change `labs/PRD.md`
   only for product direction. Change `labs/TASKS.md` every session.
3. **Evidence over claims.** `labs/LAWS.md` holds measured regularities,
   `labs/THEOREMS.md` holds math status, and `labs/EXPERIMENTS.md` holds
   reproduce commands. Negative results stay.
4. **Durability is a gate.** A codec/lane that wins bytes but corrupts recovery
   is rejected. Storage, WAL, checksums, and snapshot compatibility are pass/fail.
5. **No arbitrary community code.** Lane results and codec proposals are
   data-only. `experiments/lane_submit.py` validates lane results and
   `experiments/algo_arena.py --check-submission` validates proposals; neither
   executes submitted data. Do not add `eval`/dynamic plugin execution. New
   codecs arrive as reviewed in-process code with tests (see
   `docs/CODEC_PROPOSALS.md`).
6. **Promotion is release-gated.** `labs/LANE_DEFAULT.md` is the checklist.
   Never silently rewrite an existing collection's lane.
7. **Version discipline.** A release bumps `pyproject.toml` and
   `mycelium.__version__`, updates `CHANGELOG.md`, and keeps the PRD/default docs
   truthful.
8. **Direct branch flow.** Commit to `staging`, fast-forward `main`, push both.
   The fast-forward leaves the working tree on `main`, so run
   `git switch staging` before the next edit; a commit made on `main` first
   pushes `main` ahead of `staging` and inverts the flow.
   No PR unless the user asks. Subagents are the explicit exception: they open
   PRs to `staging` under the flow above; the main thread reviews and merges.
9. **Coreforge is the site rig.** It is pinned at 1.11.0 and is a real
   dependency now. See `DEPLOY.md` and ADR-56 before changing the shell,
   docs lane, or deployment settings. Do not fork it casually.
10. **Stop cleanly.** Leave a handoff in `labs/TASKS.md`; do not invent scope.
11. **PRDs are agent contracts.** A PRD must state what to build, where to
    start, what not to do, and how to prove it is done. If a PRD cannot be
    picked up without asking a design question, fix the PRD first. Use
    `labs/PRD_TEMPLATE.md` for new PRDs.
12. **Task keys are allocated, not guessed.** The main thread runs
    `python scripts/task_ids.py next --lane <LANE>` before branching and gives
    the full `T###-LANE-<nonce>` key to every subagent. Do not reuse a base
    key from staging without checking open PRs. `python scripts/task_ids.py
    check` must pass.

## Current notes (2026-12-28) - pools, symbiont, and doc accuracy (T451-DOCS-MHDS6)

- The site builds 29 routes on coreforge 1.11.0; `/pools` shows the official
  `mycelium-pools@1` catalog. Root docs say 29 routes, corpus counts 116/102/64,
  and 56 default plus 6 opt-in browser lanes.
- `docs/CLI.md` covers every Python command and option plus the full Node CLI;
  `tests/test_cli_docs_coverage.py` and `tests/test_nav_coverage.py` guard the
  CLI docs, `docs/_data/nav.yml`, and the site menu.
- SQL corpora pass PostgreSQL 116/116, MySQL 102/102, and SQLite 64/64;
  conformance passes 15/15. `gistory-sync` is a base dependency; signing and
  colony commands need the `[forage]` extra. The release ledger and live frames
  match the committed data; the registry snapshot shows the published version
  live and the local cut behind until publish completes.
  `generate_releases.py --check` and `live_frame.py --check` pass.

## Current notes (2026-12-25) - a point UPDATE reuses the point read rule

- T394-SQL-BZVV7: `update` was the widest remaining 1v1 lane after T392
  (16 ms per 200 updates against sqlite's 9 ms), and a 100k profile put 29% in
  `_primary_key_rows` and 13% in compiling and evaluating a WHERE the key
  lookup had already proved. `Engine._point_key_row()` resolves
  `UPDATE t SET ... WHERE primary_key = <literal|param>` from the storage key
  and `_update` uses `_always_true` as its predicate on a hit. The guard is the
  point-read rule from T368: one `Binary` equality, one primary-key column, an
  unqualified reference, a literal or bound value whose Python type is exactly
  the declared key type. Coercing values (`id = '2'`), floats, nulls, composite
  keys, qualified references, and wider trees keep the general path. In one
  process with identical data: 50.36 -> 37.87 us per in-transaction update
  (1.33x), identical rows. `python -m experiments.sql_point_update` is the
  probe, because the 1v1 lane's 200 updates only resolve to the millisecond.
  Report: `labs/reports/T394_SQL_POINT_UPDATE.md`; tests:
  `tests/test_sql_point_update.py`; receipt:
  `labs/data/sql_point_update_t394.json`.
- Lesson: the worth of a fast path is argued by an *agreement harness*, not by
  a happy-path test.
- Board after T394 (`labs/data/sql_1v1_t394_after.json`, 100k rows, 200
  queries, mycelium versus sqlite): `range_count` 4.6x faster, `filter_agg`
  9.8x, `group_by` 67x, `join` 6.8x, disk 4.6x smaller; behind on
  `bulk_insert` 5.5x (13.9 versus 2.5 us/row), `bulk_insert_batch` 9.0x (8.5
  versus 0.95), `order_limit` 2.9x (52 versus 18 us), `txn_100` 1.7x, and
  `point_get` 1.6x. The write lanes are now bounded by the per-record JSON
  payload encode plus the WAL write, which every store write path shares; a
  further 2x there needs a binary batch payload representation, not another
  lane-local pass. `order_limit` decomposes as ~21 us fixed per query, ~4 us
  per emitted row, and ~17 us translating the WHERE, measured interleaved; the
  filter translation is the only clean target left in that lane.
- T395-SQL-MCEJ0 closes most of that gap: the ordered page reads a predicate
  that is nothing but bounds on the ordering column straight from the SQL tree
  (`_ordered_bounds_from_sql`, same kind rule as `range_pushdown_allowed`), so
  it no longer translates a filter it only reads bounds back out of, and
  `_ordered_page_keys` yields a run of one key without the sort or the
  reversal. 100k rows: range page 85.0 to 55.7 us, `OFFSET 100` 141.3 to 59.0,
  `BETWEEN` 73.6 to 42.2, no-predicate page 42.0 to 33.0; the 1v1 `order_limit`
  lane goes from 2.9x behind sqlite to 1.5x. `tests/test_sql_order_page_plan.py`
  is an agreement harness over 19 shapes. Still open and measured: a
  low-cardinality tie page (`ORDER BY qty DESC, id ASC LIMIT 10`, 4.4 ms) walks
  a 14k-key tie run and sorts it, where the first ten keys of the run in key
  order would answer it.
- T396-SQL-ND2DC fixes the affinity hole that the T394 note recorded as a
  declined case: the implicit `documents` table's untyped `id` made every bare
  `id` ambiguous, the affinity was dropped, and `WHERE id = '2'` compared an
  INTEGER key with text by storage class and matched nothing. A declared
  affinity now outranks an implicit one; two declared affinities that disagree
  stay ambiguous. `tests/test_sql_key_affinity.py` pins it against stdlib
  sqlite3. Still open: `id = '2.0'` because `apply_sqlite_affinity` keeps `'2.0'`
  as text instead of the real number 2.0.
- T397/T398 close that last case. T397 taught the point-read and write
  shortcuts to convert a text operand before building the storage key
  (`_key_text_value`), which is why `WHERE id = '2.0'` reached row 2. T398
  replaced the SQLite-only gate with `adapter.cast_value`, so the three dialects
  now answer differently on purpose: PostgreSQL raises `22P02` for `'2.0'` and
  `'abc'`, MySQL reads `'2.0'` as 2, SQLite keeps numeric affinity.
  `Engine(dialect=...)` over an embedded session's db and catalog is the way to
  measure the non-SQLite rules; `sql.embedded` always pins the SQLite adapter.
- T399-SQL-FSW77 made a tie run cheap. Profiling said ~45% of a
  low-cardinality ordered page was `tie_sort` called once per key, so
  `PayloadIndex.sort_keys()` now caches one tie key per ordered entry (dropped
  in `_invalidate_kinds()`, which every mutation path calls) and the page walk
  carries a run as entry positions so `nsmallest` indexes the ranks. 4.47 ->
  2.36 ms (1.89x) with identical rows; unique key 1.07x and `LIMIT 2000` 1.20x
  also improve. Selecting from `zip(ranks, run)` was the first attempt and it
  regressed the big limit 29% by allocating a tuple per entry. Report:
  `labs/reports/T399_SQL_TIE_PAGE_SORT_KEYS.md`; receipt:
  `labs/data/sql_tie_page_t399.json`. Open: `T400-SQL-XD6J6` profiles the write
  lanes before any `MYCW2` change.
- T400-SQL-XD6J6 answered that: no `MYCW2` change. At 100k rows one transaction
  writes one frame, so payload encode, frame build, and fsync never reach the
  profile; the batch lane is `_insert_fast` (32%), affinity coercion (24%),
  duplicate-key membership (11%), and an empty-vector `ndarray.copy` (6%).
  Exact-type fast paths in the affinity helpers cut 1.1M calls per 100k rows and
  lift the lanes 2.0% / 3.6%. Probe: `python -m experiments.sql_write_lanes
  --rows 100000 --batch 1000 --out labs/data/sql_write_lanes_t400.json`. Report:
  `labs/reports/T400_SQL_WRITE_LANES.md`. Open candidates, each no format change:
  `_insert_fast` body, one duplicate-key set per batch, and the vector copy.
- T401-SQL-RTYPK took all three. `MyceliumDB.key_checker()` and
  `Transaction.key_checker()` resolve the duplicate-key chain once per statement
  (the transaction closure keeps reading its live operations, so a staged put is
  seen and a staged delete still reports absent), one `(row_count, dim)` buffer
  gives each batch row its own view instead of a per-row `copy()`, and a text key
  with no coercer is used as is. Multi-row lane 119,325 -> 131,797 rows/s
  (+10.4%); row-at-a-time flat, because a one-row statement saves nothing.
  Remaining: `_insert_fast` own body, now 55% of the lane. Report:
  `labs/reports/T401_SQL_INSERT_BATCH_KEYS.md`; receipt:
  `labs/data/sql_write_lanes_t401.json`. Lesson: `tests/test_sql_insert_batch.py`
  already existed, and a draft that overwrote it dropped nine cases; the
  collected-test count is the cheap alarm for that.
- T403-SQL-YEF66: a multi-row insert converts the vector column once per
  statement (one `asarray`, one shape check, one finite pass) instead of once per
  row, with a guarded fallback so a JSON string, ragged list, or bad dimension
  still gives the per-row error. 100k rows at 64 dims: 67,254 -> 73,656 rows/s
  (+9.5%); row-at-a-time flat. `sql_write_lanes --vector-dim N` measures that
  lane. Report: `labs/reports/T403_SQL_VECTOR_INSERT.md`.
- The Rust core is `crates/mycelium-core`: codec (D4/E8), packed formats, CRC-32,
  `MYCS3`/`MYCS4`/`MYCD3`, WAL, manifests, `quantize_i8_f32`, and `nearest_l2*`
  (AVX2/NEON), exposed by PyO3 (`python.rs`) and a codec-only WASM build. There is
  no SQL in it (`grep -r sql crates/` is empty); `labs/PRD_REPO.md` records a
  `mycelium-sql` crate as deferred, not missing. This sandbox has no cargo and no
  `mycelium_core`, so SQL numbers measured here are the pure-Python path.
- The search perf baseline must be regenerated **on `staging`, with a clean
  tree**. Its `provenance.git_commit` must be an ancestor of HEAD, and a commit
  made on a PR branch is orphaned by the squash merge, so a baseline regenerated
  on a branch passes its own PR and then fails the gate for every branch after
  it. A dirty tree also records `git_dirty: true`. Verify locally with
  `experiments.search_gate --baseline ... --candidate <fresh receipt>` before
  pushing; exit 0 means the pinned plan and the tolerance are aligned.
 `test_key_path_agrees_with_the_general_path` runs every
  statement shape twice, once with `_point_key_row` swapped for a stub, and
  compares tag, `RETURNING` rows, final table, and error code. It immediately
  found that `items.id = 2` is a `42703` on the general UPDATE path, which the
  first cut of the fast path silently accepted. Fast paths must decline
  whatever the general path rejects, or the grammar widens by accident.

## Current notes (2026-12-25) - a rejected body still owes its caller a reply

- T393-HTTP-3AC8M: `windows` failed once on `d86c856` with
  `test_http_replication_auth_dim_and_guards` reporting
  `WinError 10053`-derived `status=None` instead of 403, then passed on rerun.
  A pre-body rejection (`401`, `403` scope, `405` method, `503` admission) sends
  the response and closes with `Content-Length` bytes unread; closing with
  unread received data sends an RST, and Winsock lets that RST destroy the
  response the peer is reading. Linux usually wins the race, which is why only
  Windows flakes. `_discard_unread_body()` now drains a single valid
  `Content-Length` (capped at `max_body`, 64 KiB chunks, `drain_timeout` 1 s)
  before the close from the `_dispatch` teardown, `do_OPTIONS`, and
  `_reject_method`. The close still happens, so the keep-alive invariant is
  unchanged. Tests:
  `test_rejected_write_drains_its_body_before_closing`,
  `test_unknown_method_with_a_body_is_drained`; both fail with `BrokenPipeError`
  on the old handler because the client send buffer is 16 KiB and the body is
  512 KiB. Report: `labs/reports/T393_HTTP_REJECTED_BODY_DRAIN.md`; docs:
  `docs/HTTP_API.md`. Lesson: a socket-level flake that only shows on Windows is
  usually a close-with-unread-data RST, not a test that needs retrying.

## Current notes (2026-12-20)

- T368-SQL-9N3HZ: comparative pass two plus a compiled point read. The
  primary-key plan now carries the row builder, the table prefix, the declared
  key type, and a result-column OID memo, and a quick memo answers
  `WHERE key = ?` without re-walking the statement; the predicate is re-checked
  only when the bound value's type differs from the declared key type. A point
  read goes from 21.07 us to 8.59 us (the `point_get` lane 0.023 -> 0.012 ms),
  which is parity with `sqlite3` and 16x ahead of PostgreSQL on the same host.
  The full point-plan memo compared shape keys with `is`, so it was dead for
  every shape-shared statement; the fix keys literal statements by their value
  node and uses the quick memo only for bound parameters, because a rebound
  literal is a fresh node per statement text. Fresh board at 100k rows / 200
  queries: `filter_agg` 0.328 ms, `group_by` 1.224 ms, `join` 0.554 ms,
  `range_count` 0.056 ms (all first of four engines), `order_limit` 0.184 ms
  (2nd), `txn_100` 44.6 ms (3rd), inserts 35.7k/37.8k rows/s (3rd), disk
  3.26 MB (4.6x smaller than sqlite, 8.8x than postgres). Remaining gaps ranked:
  `order_limit` needs an ordered walk of the payload index's sorted values;
  `txn_100` and the insert lanes are the store write path, not the SQL lane; the
  vector head-to-head needs `faiss-cpu`. At scale the two widest lanes hold and
  widen: `group_by` 9.7x at 10k to 64.5x at 1M (10.3 ms vs 663.8 ms), `join`
  0.64x at 10k (sqlite wins) to 9.1x at 1M, every result row verified identical
  with a 1e-9 relative tolerance. The exact 6-decimal digest is a within-engine
  check and can flip on a rounding boundary, so
  `experiments/sql_1v1_scale_probe.py` compares rows across engines instead.
  Report:
  `labs/reports/T368_SQL_COMPARATIVE_PASS2.md`; tests:
  `tests/test_sql_point_read.py`; receipt: `labs/data/sql_1v1_t368_2eng.json`.
  Full suite 3921 passed, 79 skipped. No tag.

## Current notes (2026-12-24)

- T366-OPS-K28D6: incoming lane PRs and issue follow-ups. Five draft PRs from the
  CreadevOrg/theorums OpenHands agent (#236 conformance grid, #237 rate floor,
  #238 lane control, #239 agent ergonomics, #240 macOS runner split) were reviewed
  and cherry-picked onto `staging` at `1974829f` with the PR #234 release-data
  trim (`cd1908f7`). Fixes on review: `lane_control --baseline` accepts a previous
  report and `coverage.grid` reports the selected extent; macOS timeout comments
  say `timeout-minutes` bounds run time only. Issue #235 is fixed by
  `search_perf --pin-baseline-plan` (used by `scale-gate.yml`) plus
  `plan_changed`/`--require-same-plan` in `search_gate`. Issue #241 is implemented
  as `.github/workflows/verify-lane-result.yml` + `scripts/verify_lane_issue.py`
  (trusted default-branch code recomputes via `verify_submission`, `actions/attest`
  signs the predicate, comment posts the outcome; no submitted commit or command
  runs) and a required negative-result `control` block (`matched: true`). Report:
  `labs/reports/T366_INCOMING_LANE_PR_ISSUES.md`. PR #242 (follow-up to #238)
  adds `lane_sweep --timing-free/--out/--scores-out` so sweep reports are
  byte-comparable; its 3 tests pass. Live Actions attestation posting is not yet
  exercised.

## Current notes (2026-12-25) - the 0.5 release shipped

- T391-PERF-9KQ3W shipped in the 0.5 release: single-row `INSERT`/`UPDATE` stage
  through the owned write door, the WAL packs vectors up to 64 components with a
  cached `struct.Struct` and writes flat payloads with a compiled encoder that
  matches `json.dumps(..., sort_keys=True, separators=(",", ":"))` byte for
  byte, and a compiled insert plan no longer shares one zero vector across
  staged rows. Board on 100k rows: `bulk_insert` 48,373 -> 64,493 rows/s
  (7.91x -> 5.93x of sqlite), `bulk_insert_batch` 81,324 -> 94,530
  (13.00x -> 11.18x), `txn_100` 9.26 -> 8.37 ms (2.21x -> 1.99x), `delete`
  10,641 -> 11,747 ops/s; every lane digest unchanged. Report:
  `labs/reports/T391_RELEASE_050.md`.
- The release is live: the 0.5 tag is at `9fbcb59`, publish run `51585980578`.
  npm `mycelium-db`, PyPI `mycelium-db`, PyPI `mycelium-db-native` (four
  wheels), and crates.io `mycelium-db` all serve it; the GitHub Release carries
  the wheel, sdist, npm tarball, crate, four native wheels, and both
  attestations. `check_published.py` agrees.
- The macOS native wheel lost its runner on the first attempt ("not acquired by
  Runner of type hosted", zero steps) and blocked `release` and `verify`;
  `gh run rerun --failed` published it in 1m09s. Capacity, not the tree.
- Cut lessons, in order of cost: run the full suite **after** the version bump,
  not before (three of the four red gates were version stamps:
  `lane_sweep_report_timing_free.json` pins `code_version` and the Pareto rows
  embed it, and `test_bench_web` pins every run in
  `labs/data/browser_bench_example.json`; regenerate both with their own
  commands). The coreforge version census reads `capi/Cargo.toml`,
  `srv/rust/Cargo.toml`, and three docs frontmatter `version` fields that
  `scripts/check_release.py` does not; `npm run doctor` is the only local gate
  that catches them. The native job is the only place the zero-width vector path
  runs: `_PACK_SMALL` must start at 0, because `encode_record` covers 0-64 even
  though the DB refuses `dim=0` at open.
- Local native parity is cheap to reproduce: `pip install
  mycelium-db-native==<version>` into a venv and run
  `tests/test_wal_native.py tests/test_native_bridge.py` from the repo root (the
  repo copy wins on `sys.path`), 62 passed.

## Current notes (2026-12-24) - post-PR #243 follow-ups

- T375-T382: eight parallel follow-ups landed on the integration branch. Report
  index: `labs/TASKS.md` and `labs/reports/T375_*.md` through `T382_*.md`.
  Highlights: edit-safe lane attestation with issue body hash, invalid-edit
  cleanup, artifact upload, and a manual self-test (`verify-lane-result.yml`);
  `scripts/preflight.py` plus `scripts/pr_contract.py` and named CI gate errors;
  verified-results ledger (honestly empty until a live attestation) on `/lanes`
  and `/ideas`; rate-floor fields, timing-free sweep gate, frontier data, and
  `experiments/lane_plan.py`; search-perf provenance with fail-closed stale
  baseline checks; full 224-lane browser-path conformance; `changelog.d/`
  fragments and PR/preflight conventions; SQL insert-plan cache, owned
  transaction batches, and ordered tombstone point delete with compaction.
  `labs/data/search_perf_baseline_20k.json` was regenerated after the SQL
  changes (source fingerprint `0560bd99...`). Live GitHub Actions execution of
  the edited-issue/self-test, PR-contract, and timing-free workflows has not yet
  been observed; `npm run eyes:check` is blocked in this sandbox by missing
  Chrome `libglib-2.0.so.0`. Issues #175 and #233 are addressed; #119 stays open
  (no roster or ballots invented).

## Current notes (2026-12-23)

- T349-SQL-GYH67: the SQL write and count floors. `range_count` now answers
  from the payload index: `PayloadIndex.window_count(field, bounds, low, high)`
  filters the ordered values for one table key window once per write, caches
  the sorted list (8-entry cap, cleared by `_invalidate_kinds()`), and each
  count is two bisections; `MyceliumKV.key_bounds()` (cached, invalidated with
  `_ordered_keys_cache`) lets a single-table store skip the window test without
  reading `ordered_keys()`. 100k rows, two tables: 1.856 -> 0.056 ms (SQLite
  0.288, PostgreSQL 1.890, MySQL 1.419). Point delete rewrites the key map once
  from the lowest hole instead of once per row: 4,158 -> 1,336 us at 20k, 1v1
  `delete` 2,733 -> 4,938 ops/s. A swap-with-last delete is O(1) but changes the
  physical row order that an unordered `LIMIT` observes; it is rejected, not
  pending. `WalAppendState` stops `wal.append_records()` re-stating and
  re-opening the log per record and trusts its cached magic only while the file
  is the length this writer left it: 89.5 -> 45.6 us per append, point INSERT
  127 -> 75 us. Still open and measured: the insert floor is the parse/plan
  path, `auto_flush=True` costs a snapshot write per statement (1,069 us), a
  point delete is O(n) in the position map, and a transactional update is
  296 us/op against 194 us outside one. Report:
  `labs/reports/T349_SQL_WRITE_COUNT_FLOOR.md`; receipts
  `labs/data/sql_read_write_floor_t349.json`, `labs/data/sql_1v1.json`.
- T338-DOCS-QDCWA: codec and lane contributor path. The front door is
  `docs/CODEC_PROPOSALS.md` (permalink `/mycelium/codec-proposals`). One
  question picks the track: a registered codec with new parameters uses
  `experiments.lane_worker --lane <id> --output /tmp/lane-result.json` and
  `experiments.lane_submit --result /tmp/lane-result.json` with the new
  `.github/ISSUE_TEMPLATE/lane_result.md`; a new codec, kernel, transform, or
  fit copies `labs/data/algo_submission_example.json`, runs
  `experiments.algo_arena --check-submission /tmp/proposal.json`, and uses
  `.github/ISSUE_TEMPLATE/codec_proposal.md` plus optional reviewed code.
  Every entry point links the guide: `AGENTS.md`, `HUMANS.md`, `CONTRIBUTING.md`,
  `README.md`, keys under `labs/`, docs pages, `docs/_data/nav.yml`, the
  subagents doc and lane scout agent, both issue templates, and `/lanes`,
  `/community`, `/developer`. Outside contributors do not invent a task key;
  they state `Task ID: none (external proposal)` in the PR body. Stale pins
  fixed to coreforge 1.10.4; the old release-run status block in `HUMANS.md` is
  replaced by current status. The committed community snapshot was rebuilt after
  `docs/PROMOTION.md` changed (roster still 0/4, no ballots). The legacy
  leaderboard uses the docs base URL for the guide, and the codec proposal
  template links the lane result template by full GitHub URL. GitHub template
  frontmatter and bodies were validated locally (the chooser needs sign-in and
  reads `main`); docs built locally with Jekyll 4.4.1 (`codec-proposals.html`,
  89 local links resolved). Report:
  `labs/reports/T338_DOCS_QDCWA_CODEC_CONTRIBUTOR_PATH.md`.
- T337-DOCS-69K9G: codec and lane submission intake. `/lanes` and `/community`
  now offer both paths: a lane result for a registered codec through
  `experiments.lane_worker` and `experiments.lane_submit`, and a new codec,
  kernel, transform, or fit through a data-only `mycelium-algo-submission@1`
  proposal. `experiments/algo_arena.py --check-submission PATH` validates the
  proposal shape without running corpora and reports whether `codec_id` is
  registered in-process. Example `labs/data/algo_submission_example.json` (site
  copy pinned by `tests/test_algo_arena.py`); issue template
  `.github/ISSUE_TEMPLATE/codec_proposal.md`; `docs/CODECS.md` adds the
  submission track and the pull request checklist for a new codec;
  `docs/ALGORITHMS.md` separates the two submission schemas. A proposal is not
  a lane: implementation, golden fixtures, Node parity, and fail-closed tests
  come before an opt-in pilot, and the default still moves only by the recorded
  decision and a release. Report:
  `labs/reports/T337_DOCS_69K9G_CODEC_SUBMISSION.md`.

## Current notes (2026-12-22)

- T341-SQL-9TA7Q: the INSERT floor and a compiled point read. `SqlAdapter.coerce_plan(data_type, declared_type)` resolves one coercer per column at insert-plan time (SQLite returns the affinity function; PostgreSQL and MySQL bind `coerce_value`), the row loop reads a positional tuple parameter directly, passes `NULL` through, and only scans accepted ids for an AUTOINCREMENT table: 100k rows 54,315 -> 63,072 rows/s single, 73,605 -> 87,084 with 500-row statements. A single-table `primary_key = <literal|param>` SELECT is compiled once per statement shape into `_PointSelect` and replayed; it re-applies the exact predicate to the row it read, and a miss, a moved column list, or DDL drops it: 57.45 -> 20.04 us parameterized, 63.87 -> 18.80 us literal. `experiments/sql_1v1.py` also reports `bulk_insert_batch`. A windowed exact count is still O(matches) in `_ordered_count`; the covering-prefix shortcut measured 24.7x and was reverted because a count must not read the ordered key list. Receipt `labs/data/sql_read_write_floor_t341.json`; report `labs/reports/T341_SQL_READ_WRITE_FLOOR.md`.
- T340-SQL-SRG0E: one parse per statement shape, and a range that builds its
  index. `literal_shape()` in `mycelium_ext/adapters/sql/parser.py` scans a
  statement into a literal-free key plus its values; `Engine._shape_cache` keeps
  one tree per key and `rebind_literals()` rebuilds only the path to each
  literal. A shape is stored only when the parser's literal order and types
  agree with the scan, unsafe text (comments, quoted identifiers, `$`, `:`,
  backslash) is refused, and a sign stays an operator, so `= 5` and `= -5` are
  different shapes. `_select_shape()` and `_insert_plan()` key on the shape, not
  the statement object. Inline single-row inserts 87.3 -> 42.9 us/row and a
  varying-text point read 175.0 -> 85.7 us; bound parameters are unchanged
  because they already hit the exact-text cache. `range_pushdown_allowed()` now
  builds the payload index for its kind check, but only after it finds an
  ordered comparison, so the first range on a fresh store no longer falls back
  to a row scan that never builds the index: `count(*)` with one equality and
  one range is 46 ms per call at 20k rows before, and a 280 ms one-time build
  then 1.26 ms after (1.4x faster than sqlite3 at 50k). Report
  `labs/reports/T340_SQL_STATEMENT_SHAPE.md`; receipt
  `labs/data/sql_statement_shape_t340.json`; tests
  `tests/test_sql_statement_shape.py`, `tests/test_sql_planner.py`.
- T339-SQL-71BJ3: a grouped join aggregate reads column views instead of rows.
  `Engine._column_join_aggregate` answers a two-table inner equi-join with
  `count`/`sum`/`avg`/`min`/`max`, grouped or not, from a table mask per side,
  a match array built by translating the right side's join-key codes into the
  left side's code space, and the same array reductions the single-table path
  uses. `PayloadColumns.key_coded(prefix, integer=)` reads a table's storage
  keys as codes, because a declared table keeps its key column out of the
  payload and a join key is usually the primary key. `Engine._column_group_result`
  is now the shared output stage for both column paths (group id back to key
  values, aggregate entry back to a scalar, then ORDER BY/LIMIT/OFFSET/OIDs).
  `Engine._join_output_estimate` replaces the cross-product join cap: 2000 x 600
  pairs used to raise `54000` even when the keyed output was 600 rows, so a fact
  table against a small dimension table now answers and a real fan-out still
  fails closed. LEFT/RIGHT joins, HAVING, DISTINCT, windows, extra `ON`
  predicates, ambiguous names, a duplicate right key, a mixed-side WHERE, CTEs,
  views, composite keys, and MySQL text group keys keep the row path. 100k rows
  / 20 categories: filtered grouped join 91.6 -> 0.71 ms (130x), unfiltered
  1,086.5 -> 2.06 ms (527x), `sum(a.price * b.weight)` 1,476.6 -> 2.47 ms
  (598x); the 100k 1v1 join op goes 92.97 -> 0.778 ms, from 24.8x slower than
  sqlite3 to 4.73x faster with an unchanged digest. Counts, `min`, `max`, and
  integer sums are exact; a float total accumulates in store id order while the
  row join accumulates in scan order, so a total can differ in its last digits,
  and a `GROUP BY` without `ORDER BY` emits key order. Report
  `labs/reports/T339_SQL_JOIN_COLUMNS.md`; receipt
  `labs/data/sql_join_columns_t339.json`; bench
  `python -m experiments.sql_join_columns`.
- T333-SQL-ENYQ0: grouped SQL aggregates read column views of the payloads.
  `mycelium/store/columns.py` (`PayloadColumns`) keeps a table mask, a float64
  numeric view and a coded int32 view per field, and the id-to-key-order rank
  map, all built in one pass per store revision and all dropped by the next
  write; a payload key spelled two ways, a non-scalar value, or more than
  4,000,000 rows makes the view report `None`. `Engine._column_group_aggregate`
  answers one table, a plain-column `GROUP BY`, `count`/`sum`/`avg`/`min`/`max`
  over one column, a pushed filter, `ORDER BY` over a select position, and
  `LIMIT`/`OFFSET` from a mask and array reductions; it runs after the scalar
  aggregate path and before the posting group paths, and declines `HAVING`,
  `DISTINCT` aggregates, CTEs, set operations, windows, MySQL text group keys,
  and anything else it cannot reproduce exactly. `_TransactionStore` reports no
  views so staged rows keep the exact row path. Group order, `NULL` rules, the
  ungrouped empty-match row, and float accumulation order (store id order) all
  match the row path bit for bit. 100k rows / 20 groups: `sum` 38.1 -> 1.18 ms,
  `min`/`max` 46.5 -> 1.75 ms, five aggregates 44.2 -> 2.82 ms, group count
  6.1 -> 0.93 ms, `WHERE n > 500 ... LIMIT 5` 17.0 -> 0.39 ms; 50k declared
  SQLite: `group_by_float` 46.1 -> 0.54 ms, `filter_agg_float` 4.5 -> 0.24 ms,
  digests unchanged. Cold first aggregate 132 ms (payload-index build included),
  1.0 ms warm. Still open: `HAVING` (5-17 ms), `count(DISTINCT ...)`, and
  `filter_agg_int_pref` (the scalar path's own `min`/`max`, 5.3 ms).
  `experiments/sql_index_counts.py` disables the column path in its fallback
  engine, so its `fallback_ms` column is the true row path again. Tests
  `tests/test_sql_column_aggregates.py` (40); reports
  `labs/reports/T333_SQL_COLUMN_AGGREGATES.md`; receipts
  `labs/data/sql_group_index_100k_t333.json`,
  `labs/data/sql_filtered_agg_50k_t333.json`.
- T329-SITE-QYDRZ/PR #225 merged into `staging` at `45cf6fc3` (`7b82d776`):
  `/community` is the front door for roster collection, ballots, tallies, and
  the sign-off path. The roster is 0 of 4 real seats and ballots are closed;
  the 2026-12-16 maintainer decision (`binding: true`, `community_vote: false`)
  stands. `lane_vote_collect` writes only `labs/data/lane_vote_packet.json`;
  after any recorded change run `python -m experiments.community_store` and
  commit the rebuilt snapshot, pointer, and receipt in `labs/data/community/`
  and `web/public/data/community/`. `tests/test_community_store.py` pins the
  committed snapshot to current sources, and `tests/community_flow.test.mjs`
  pins the form role and ballot option IDs to the packet. Report:
  `labs/reports/T329_SITE_QYDRZ_COMMUNITY_FLOW.md`.
- T326-SQL-0XRCN/PR #208 merged at `c4cc6a9`: a codec declares its fit at
  `float32`, the precision a snapshot stores, and encodes with it. Rounding
  lives in `fit()` (`declared_center`/`declared_scale` in
  `mycelium/store/packed.py`, `declareCenter`/`declareScale` in
  `shared/codec-core.js`); `fit_arrays()` and `describe()` report the stored fit
  unchanged, because a fit loaded from an existing artifact must be used
  exactly as that artifact declares it. Rounding in `describe()` instead made
  the native bridge build its codec from a float32 copy of a legacy float64
  manifest and broke the last bit against the Python path on the committed
  e8-hp/e8-e8 goldens. With one precision, `export_portable()` writes from the
  open store: 1.60x at 200k x 64D, 1.73x at 1M x 64D, identical bytes. Report:
  `labs/reports/T326_CODEC_FIT_PRECISION.md`. Full suite on staging: 3,366
  passed, 18 skipped; native wheel 3,337 passed, 16 skipped at `auto` and at
  `shadow`; Node 304; conformance 185/185. `native-wheel-matrix
  (macos-latest)` still needs the occasional third rerun: two attempts can be
  cancelled after ~15 minutes with `runner_name: ""` and zero steps.

## Current notes (2026-12-20)

- Head `4417403` includes the SQL key reads, residual key-range pushdown
  (T291-SQL-WNYDQ), exact pushed-filter parity (T293-SQL-PPM6T), the scan
  `LIMIT` fix (T294-SQL-TSXRN), core batch decode (T292-CORE-ZSCA2), the
  high-recall lane work, task-key nonces, and coreforge 1.9.0.
- Task keys from T255 onward use `T###-LANE-<nonce>`. `scripts/task_ids.py
  next --lane LANE` allocates; `check` runs in CI and rejects duplicate keys,
  missing lanes, and missing nonces. `--offline` is the local-only escape
  hatch. Protocol: `docs/TASK_IDS.md`.
- High-recall lanes (T273-T289): opt-in `e8-hp` and `e8-e8` at 6+10, 6+14,
  and 6+16; `select_lane()` and `lane-recommend --high-recall/--near-exact`;
  browser opt-in (`local-synthetic-62`), WASM conformance, one kernel table in
  Python and edge JS, native encode/decode speedups, and near-tie regression
  tests. Defaults stay `packed-residual-e8` 6+5. Docs:
  `docs/HIGH_RECALL.md`, `docs/LANES.md`, `docs/CODECS.md`.
- SQL key reads (T280-T290): a composite primary key or its leading prefix is
  read by storage key or prefix range; a case-sensitive `LIKE 'literal%'` and
  SQLite `GLOB 'literal*'` use the same range; a comparison on a one-column
  text key is a range; a key-ordered `LIMIT` reads one page; and `count(*)`
  over a key range or an exact payload plan skips row building. T291-SQL pushes
  the residual predicate into the key-range read, T293 makes pushed filters
  match SQL null semantics, and T294 gates the scan limit on one row per row.
  Guards and numbers are in `docs/SQL.md`. T296-SQL-MYVJM adds the reverse key
  walk for a descending `ORDER BY ... LIMIT` and T297-SQL-PHASF stops a
  `DISTINCT ... LIMIT` scan once the page is full; both were on the open list.
  T302-SQL-5APA3 answers `min(col)`/`max(col)` from the key order or the
  payload index: 100k rows, `min(n)` 353.8 -> 0.035 ms, a filtered
  `min(n) WHERE s = 's7'` 12.7 -> 0.107 ms. It refuses a mixed-type field, a
  conservative candidate set, a key prefix, and a transaction overlay.
  T303-SQL-5S37M makes the differential fuzz see it: `variants()` toggles
  `_fast_extreme`, `build()` builds a payload index on both sides, and the
  projections cover `min`/`max` over the key, integer, text, and boolean
  columns (3,600 statements, 0 differences; a wrong answer is caught).
  T305-SQL-WXK5N answers `GROUP BY` counts and `count(DISTINCT col)` from the
  index's posting lengths. Current 100k-row timings live in the generated `sql`
  frame (`web/public/data/live-frame.json`) and the
  [docs live measurements](docs/index.md#live-measurements) section. Groups sort
  by `min(posting)` so
  the row order matches the row path; a filtered group, another aggregate,
  `HAVING`, `ORDER BY`, or a transaction keeps the row path.
  T306-SQL-Z8E5X extends that to `sum`/`avg`/`min`/`max`: one index pass per
  column, 100k rows, five aggregates in one row 696.5 -> 0.839 ms, `sum(n)`
  382.1 -> 0.331 ms. Integer values only (a float sum depends on row order) and
  MySQL's four-decimal integer average is preserved.
  T307-SQL-K3Q7B closes the key-list items with measurements: a `NOT IN`
  complement walk pays the same O(list) setup as the scan and saves little row
  work, so 30-97% coverage measures 0.99-1.05x and the walk was reverted; a key
  `IN` sweep puts the crossover near 30% coverage (6.34x at 5%, 1.64x at 25%,
  0.97x at 50%), so the quarter-table rule stands. The MySQL/SQLite text-key
  prefix stays refused: a case- and accent-insensitive match is not a
  contiguous byte range, and a correct fast path needs a folded key column.
  Do not re-add either without beating `labs/data/sql_key_lists_t307.json`.
  T309-SQL-SR0MZ adds the ordered page: `_order_index_rows` answers a
  single-column `ORDER BY ... LIMIT` from the column's sorted `(value, key)`
  list and reads only the page's rows. 100k rows, `ORDER BY n LIMIT 10` 288.3 ->
  2.076 ms (138.9x), `DESC` 288.1 -> 2.367 ms, `LIMIT 100` 294.2 -> 3.077 ms,
  `OFFSET 5000` 313.7 -> 29.31 ms, filtered 11.49 -> 2.559 ms; a page covering
  the whole table declines. Ties keep key order both ways and NULLs follow the
  dialect default, both pinned by tests; the fuzz toggles the shortcut.
  T311-SQL-JZP9S answers `SELECT DISTINCT col ... ORDER BY col` from the same
  index: the distinct values are the posting keys, so 100k rows, `DISTINCT s
  ORDER BY s` 456.5 -> 0.060 ms (7,650x), `DISTINCT n` 519.0 -> 0.396 ms,
  `DESC LIMIT 5` 522.0 -> 0.360 ms, filtered 14.41 -> 3.431 ms. Without an
  `ORDER BY` the row path's first-seen order would change, so that shape, `1`
  against `1.0`, the key/vector column, and a folded text column keep the scan.
  The fuzz caught a `SELECT 1` tag where the row path returns `SELECT <rows>`;
  `test_the_command_tag_counts_the_rows` pins it.
  T313-SQL-KAH51 lets the primary key be the `ORDER BY` tiebreak: the index
  stores ties by key, so `ORDER BY n, id` and all four direction combinations
  are walk/reverse-run variants of one index order. 100k rows, `n, id LIMIT 10`
  440.7 -> 1.923 ms (229.2x), `n DESC, id DESC` 454.0 -> 1.904 ms, `n, id DESC`
  442.6 -> 2.117 ms. An integer key and a non-key second item keep the sort.
  T315-SQL-K9GV3 starts that page at a range on the same column:
  `_ordered_range_bounds` reduces `$gt`/`$gte`/`$lt`/`$lte`/`$eq` (flat or under
  `$and`) to bounds and `_ordered_bound_index` bisects, so no candidate set is
  built. 100k rows, `WHERE n >= 500 ORDER BY n LIMIT 10` 324.7 -> 0.160 ms
  (2,030x), `DESC` 324.8 -> 0.171 ms, text 119.5 -> 0.167 ms, `n >= 990`
  5.586 -> 0.167 ms. A two-range window still pays `build_select_plan`'s `$and`
  estimate: 16.9 ms against 0.05 ms for a single range.
  T317-SQL-JTXZJ removes that cost: `estimate_candidate_count` bounds a filter
  (single field exact, `$and` = smallest child, `$or` = sum) and
  `_scan_candidates` prefers it over `candidate_keys()`. 100k rows, two-range
  plan 13.267 -> 0.029 ms and the query 15.10 -> 0.233 ms; `$or` plan
  12.786 -> 0.028 ms, though its query still builds the union key set (13.4 ms).
  `EXPLAIN` reports an upper bound for multi-condition filters. The same task
  adds `tests/test_http_sql_paths.py`, which holds the four index-backed SQL
  paths to the row path over `/v1/query`, the surface a connector consumer uses.
- T318-SQL-45K78: `serve-http --portable PATH` and
  `python -m mycelium_ext.connectors.sql --portable` open a portable
  `MYCS3`/`MYCS4` snapshot with `open_portable` instead of refusing it, so a
  sidecar consumer can serve SQL read-only from the artifact it already holds.
  `/health` reports `portable`; `--workers` and `--warm-index` are refused with
  a reason. This is the Python/HTTP half of the `/srv` scenario
  `T316-SYN-P0QY8` opened for the Rust runtime. Tests:
  `tests/test_sql_portable.py`.
- T319-SQL-S2FQQ: `srv/rust/tests/fixtures/corpus.mycs3` (the `/srv` contract
  from `T318-SYN-R7HTM`) is also a SQL oracle. `tests/test_srv_fixture_sql.py`
  runs nine `WHERE` predicates (`=`, `<>`, `>`, `>=`, `<`, `<=`, `IN`, `AND`,
  `OR`) and requires the same keys as `mycelium.filters.compile_where`, the
  matcher the `/srv` `where` filter is defined by. The Rust `where` is
  equality-only today; this table is the contract to grow into, and it runs on
  every Python CI job. No engine or format change.
- T320-SQL-3TGG5: `ATTACH DATABASE` accepts a portable `MYCS3`/`MYCS4` artifact
  as a read-only schema, so one SQL session can join local rows with a shipped
  snapshot. `mycelium/portable.py` now owns the single `PORTABLE_MAGICS` tuple
  and `looks_portable()`; `db.py`, `collection.py`, and `cli.py` imported three
  copies before. A write to the attached schema answers `0A000` and the artifact
  stays byte-identical. Tests: `tests/test_sqlite_attach_portable.py`.
- T321-SQL-ZHZ03: a portable handle repackages its own artifact.
  `portable.export_store(store, ...)` is the writer body that
  `export_snapshot(path, ...)` now delegates to, and `export_portable()` writes
  from the in-memory store when `db.portable` is true (a class attribute now).
  `MYCS3 -> MYCS4` keeps keys, payloads, codes, and codec; `MYCS3 -> MYCS3` with
  a fixed `created` is byte-identical; a repackaged artifact still serves SQL.
  Tests: `tests/test_portable_reexport.py`.
- Two proposed lanes have contracts but no code (T322-CRYPTO-HP1PV,
  T323-GAMES-8XSVV). `labs/PRD_ENCRYPTION.md`: an opt-in `MYCE1` envelope over
  any artifact, chunked XChaCha20-Poly1305 so `MYCS4` range reads survive,
  Argon2id/X25519/Shamir wrapping, a detached receipt that needs no key, and
  client-side search so the host stays a dumb blob store. Threat models are T1
  (stolen media) and T2 (untrusted host). Hard no-gos: SSE, convergent
  encryption, plaintext routing with encrypted codes, and any change to the
  default run mode; it costs the native wheel, which is why it cannot be the
  default. `labs/PRD_GAMES.md`: six nouns (`World`, `Tick`, `Action`,
  `Heartbeat`, `Checkpoint`, `Replay`) over `BranchStore`, `ChangeFeed`,
  `Transaction`, and `MYCS4` packs, one WAL frame per tick, at-most-once
  actions through CAS, and a receipt that measures the real-time boundary. It is
  not an ECS and not netcode; Synmergia is the first consumer and the Godot 4
  slice comes before the C ABI for Unity/Unreal.
- Interop decisions (2026-12-21). Vant does not define an envelope; it defines
  Shamir shards (`index/total/threshold/payloadHash/data/shardHash`, GF(256),
  per-shard hash, named corrupt shards, quorum, strict read) and carrier lanes
  (`svg`, `qr`, `json`, `stone`, `nsc9`). So `MYCE1` stays Mycelium's envelope,
  shares copy Vant's shard record byte for byte, and carriers stay Vant's layer:
  a paper share of a sealed artifact needs no Mycelium stego code. Synmergia is
  on Godot 4.7.2, so the games demo pins 4.7 and Unity/Unreal wait behind the
  C ABI (`myc_*`, opaque handle, caller-owned `myc_bytes`, no callbacks,
  `cbindgen` header diff).
- T327-SQL-EERNJ: `UPDATE ... FROM` and `DELETE ... USING` matched the target
  with every source row (a 5,000 x 5,000 statement built 25M pairs, and
  `UPDATE` had no row-pair cap at all). `_source_equality_pairs()` reads the
  `t.col = s.col` conjuncts, `_source_index()` buckets the source once on
  `self._value_key`, and `_source_candidates()` gives each target row one
  bucket; the exact predicate still runs on every candidate, so answers are
  unchanged. 1,000 x 1,000: update 5.447 -> 0.0208 s (262x), delete
  2.944 -> 0.0216 s (136x); 5,000 x 5,000 runs in ~0.1 s. No equality pair
  keeps the cartesian path behind a `54000` cap. Tests
  `tests/test_sql_update_from_index.py`; experiment
  `python -m experiments.sql_update_from`; report
  `labs/reports/T327_SQL_UPDATE_FROM_INDEX.md`. Bulk `UPDATE` after
  T069-SYN-96MXM's `replace_many`: 144.4 -> 127.7 ms per 5,000-row statement
  (7.8/s), and the index-free profile is flat, so the next lever is the store's
  per-row `put_many`, not the executor.
- T324-SQL-0MMY0: `--portable` on the SQL runner is now pinned at the wire level
  for pgwire and MySQL (`tests/test_sql_portable_wire.py`: reads work, writes and
  DDL refuse, artifact digest unchanged, no sidecars created). MySQL maps
  SQLSTATE `25006` to `1290`; it used to fall through to `1105`. Report:
  `labs/reports/T324_PORTABLE_WIRE_EXPORT.md`.
- Export without a reload is a **negative result** (T324-SQL-0MMY0). Writing
  `handle.store` instead of reloading the snapshot is 1.64x faster at 200k x 64D
  (1.75x at 1M)
  and emits identical codes, but the two paths declare different codec fit
  parameters: a live store holds `base_center`/`base_scale` at full precision,
  the snapshot stores them as `float32`, so the reload hands back rounded
  values. `content_hash` follows the manifest, and
  `tests/test_vector_fanout.py` caught a last-bit `RemoteSnapshot.search`
  divergence between the chunked and whole paths. Reverted. Do not re-attempt
  without deciding which fit precision an artifact declares (T326-SQL-0XRCN).
  `python -m experiments.export_cost` measures both paths and reports
  `same_bytes`/`same_codes`/`same_fit`; measure from the handle that wrote the
  data, because exporting a *reloaded* store hides the divergence.
- T325-SRV-TDDJ0: the Rust `/srv` filter is no longer equality-only. It runs the
  `mycelium/filters.py` language (typed comparisons, `$in`/`$nin`/`$exists`,
  nested `$and`/`$or`), and a malformed or unknown operator matches nothing so a
  bad request narrows. `srv/rust/tests/filter.rs` pins the nine SQL-oracle
  predicates on `corpus.mycs3`. Rust is not installed in a fresh sandbox; the
  official rustup minimal toolchain is needed to run `cargo test --workspace`
  locally. Report: `labs/reports/T325_SRV_FILTER_LANGUAGE.md`.
- PR hygiene lesson (#186): a `git push -q` that fails plus a PR whose head is
  the already-merged commit produced an empty squash merge — the work never
  landed while the PR showed "merged". After opening a PR, confirm the head
  commit contains the new files (`gh pr view N --json headRefOid` and compare
  with `git rev-parse HEAD`), and never commit a task on local `staging`: create
  the `hypha/<topic>` branch first.
- T274-SQL-X48YA: join probes for a wide filtered side use storage keys or
  chunked payload-index filters, and calibrated recall is carried on `Engine`,
  the SQL wire servers, `serve-http`, and replicas. Report:
  `labs/reports/T274_SQL_WIDE_JOIN_PROBE.md`, `labs/reports/T275_SQL_CALIBRATION.md`.
- T291-DOCS-D8DR8 is the ninth docs accuracy pass: Node reads and writes all
  six registered codecs (`README.md`, `docs/API.md`, `docs/CLI.md`,
  `docs/LANES.md`, `docs/FORMAT.md`, `integrations/vant/README.md`); CLI docs
  cover the high-recall `init --codec` options, `--residual-bits`, and
  `lane-recommend --high-recall/--near-exact`; `docs/index.md` links
  high-recall, site security, task IDs, and subagents. The site copy pass
  makes Node read/write wording consistent on Home, Hobbyist, Developer, and
  Install (all six codecs), covers opt-in high-recall lanes on Home, Lanes,
  Lab, and route meta, fixes the Lab evaluation count, and labels the Lanes
  real-corpus holdout as a historical receipt. Site checks: `npm run build`
  (27 routes, 0 poststruct warnings), `npm run doctor` (40 gates, 1 skipped,
  0 fail), `npm run lint:packs` (1 pack), `npm run content`.
- T303-DOCS-CWBXW is the tenth docs and site accuracy pass: Home, Install,
  Developer, and Releases separate the local version from published registry
  versions; Bench states that the page does not upload benchmark results in
  the background and ties the memory estimate to the 355 MiB 1M tier at 32D;
  Agent scopes the one-writer lock to the Python DB and names the JSON error
  streams; Community lists all four manifest sources; D4Store labels its
  runtime scope and packed E8 run; route metadata and content-pack stale
  guards cover the replaced false claims. Checks: `npm run build` (27/27 routes, 0 poststruct
  warnings), `npm run doctor` (40 gates, 1 skipped, 0 fail), `npm run
  lint:packs`, `npm run content`, `scripts/check_docs.py` (323 files, 0
  drift), `scripts/task_ids.py check` (199 rows, max T303).
- Local 24-hour soak state lives in untracked `.soak-24h/` and was resumed on
  2026-12-20 from 32,602.7 s cumulative with 0 errors (target 86,400 s,
  `--retain-cycles 100`). Do not commit or delete `.soak-24h/`.

## Current notes (2026-12-22)

- **The current release is live.** Tagged at `b84d5d3`; publish run
  `51119248038` green on all nine jobs, and `check_published.py` plus
  `verify_release.py` agree on npm, PyPI, PyPI native (four wheels), and
  crates.io. The changelog needed a fold first: the version section had been
  drafted days earlier and everything after it piled into `[Unreleased]`, so
  two 39-item sections described one release. Fold them, keep the items
  byte-identical, drop the pointers that only point at the other section, and
  regenerate `releases.json` and both live-frame files before tagging.
  Report: `labs/reports/T336_OPS_040_RELEASE.md`.
- PostgreSQL has no `sum(text)`/`avg(text)`: `_refuses_non_numeric_aggregate()`
  gates the fast group path and `_require_numeric_aggregate()` raises `42883`
  on the row and window paths, while MySQL and SQLite still coerce. Two of the
  three aggregate paths could previously concatenate strings or leak a Python
  float message as `22023` (T334-SQL-W4BJG).
- macOS runners stall intermittently with `runner_name: ""` and zero steps;
  no step ever fails, and a rerun takes a runner. Rerun the job rather than
  chasing the tree.
- `scripts/check_release.py` wants the changelog to name the version (or
  `[Unreleased]`), and `scripts/check_docs.py` rejects a version literal
  outside its allowlist, so keep version numbers in `CHANGELOG.md`,
  `labs/TASKS.md`, and `labs/reports/`, never in `AGENTS.md`.

- T387-SQL-8GVFV: the write path stopped validating and cloning each row twice.
  `Transaction.commit` calls `MyceliumDB._write_batch_owned`, which hands the
  batch to `MyceliumKV._write_batch_owned`; both share the single
  `MyceliumKV._write_batch(operations, owned=)` body (public `write_batch`
  unchanged: still validates, clones, type-checks, and records the change).
  `Transaction._stage_owned` stages rows the SQL executor just built. `kv._all_finite` checks vectors of 32
  elements or fewer in Python; `np.isfinite(a).all()` replaces
  `np.all(np.isfinite(a))`. `_insert_fast_plan` now covers a repeated shape, so
  a multi-row INSERT reads each row's parameter slice from one descriptor
  (`row_count`, row `n` = row 0's slots + `n * arity`) instead of the general
  row loop; all rows are checked before any is written and applied with one
  `put_many`, so a statement that collides part-way writes nothing. 100k rows:
  `bulk_insert` 34,916 -> 46,082 rows/s, `bulk_insert_batch` 37,441 -> 78,408
  (28.3x -> 13.5x behind sqlite, and 2.2x the row-at-a-time lane where it used
  to be level); `join` 0.648 -> 0.540 ms. Every lane digest is unchanged and
  still equals sqlite's. The remaining gap is per-row WAL encoding and payload
  cloning in the store, which is a `MYCW` format question, not a SQL one.
  Reports: `labs/reports/T387_SQL_WRITE_PATH.md`, receipt
  `labs/data/sql_1v1_t387_2eng.json`. Tests: `tests/test_sql_insert_batch.py`.
  Core files touched (`store/kv.py`, `db.py`, `transactions.py`) for the owned
  paths; both are additive with `owned=False` defaults.

- T388-SQL-MRG24: PR #244 (T375-T382) landed an independent copy of the T387
  owned-batch idea, so the merge consolidated instead of pick-a-side. One body:
  `MyceliumKV._write_batch(operations, owned=)`. Two thin doors at each layer:
  `write_batch` and `_write_batch_owned`, with `MyceliumDB._apply_batch(writer,
  operations)` holding the single writable-check/record/BatchResult wrapper.
  `MyceliumDB._write_batch(operations, owned=)` and both `getattr` fallbacks are
  gone: `Transaction` is only ever built by `MyceliumDB.transaction()`, so a
  fallback could only fire on a rename and would then have silently routed
  commits through the copying public path. `Transaction._record_put` owns the
  staged-operation shape. Kept from the PR: tombstone point deletes
  (`_tombstones`, `_compact_deleted()`, keys read from `_key_to_id`), the
  `_schema_generation` plan invalidation (also clears `_order_plan_quick` from
  T385), the bigint `last_insert_rowid` fix, and the insert-plan cache. Merged
  board (`labs/data/sql_1v1_merged_2eng.json`): delete 4,962 -> 10,641 ops/s,
  bulk_insert +5%, bulk_insert_batch +4%, every other lane flat, every lane
  digest still equal to sqlite's. Gates: 4049 Python, 342 Node, site build and
  doctor clean.

- T391-PERF-9KQ3W: the write lanes moved off the two per-row costs that dominated
  them. Single-row `INSERT` and single-row `UPDATE` now stage through
  `_stage_owned` like the multi-row path, so the row the executor just built is
  not cloned and re-validated. `wal._write_vector` writes vectors of 64 or fewer
  components with a cached `struct.Struct`, because three NumPy dispatches cost
  more than the four bytes they write; larger vectors keep the NumPy path.
  `wal._write_payload` compiles a flat-JSON writer per payload key order and
  falls back to `json.dumps` for nesting, non-string keys, and non-finite
  floats, so the fast lane can only ever reproduce canonical bytes
  (`test_payload_encoder_matches_json_dumps_bytes` pins that, including `{}`,
  which the first version wrote as `}`). Board: bulk_insert 48,373 -> 64,493
  rows/s (5.93x of sqlite), bulk_insert_batch 81,324 -> 94,530 (11.18x), txn_100
  9.26 -> 8.37 ms (1.99x), delete 10,641 -> 11,747 ops/s, every lane digest
  unchanged. Also fixes a correctness bug from T387: `_insert_fast` staged one
  shared zero vector for every row of a vectorless multi-row INSERT, so all rows
  aliased one array; each row now copies it
  (`test_vectorless_batch_rows_do_not_share_one_vector`). Still open: the
  `_primary_key_rows` WHERE parse is 33% of UPDATE, and `_write_batch` builds
  two dicts per row.

- T392-SQL-T98SW: the two dicts per row in `_write_batch` are gone. A put-only
  transaction hands `(key, vector, payload)` triples to `MyceliumDB._commit_puts_owned`
  -> `MyceliumKV._write_put_rows`, and both that door and the mapping door share
  one `_apply_prepared` tail that encodes the frame and applies the rows; a
  mixed batch with a delete keeps the mapping path and the `batch` record.
  Projectors do the same for the read lanes: `_order_page_projector` builds an
  ordered page straight from `(payload, storage_key)` through
  `MyceliumDB._payload_refs` (no vector copies), and `_run_point_select` projects
  a typed key equality from the stored payload. Fast insert rows now merge the
  NOT NULL check into the payload build and hoist the plan-derived slots.
  Board (`labs/data/sql_1v1_t392_after.json`, repeat in `_repeat`): point_get
  69,134 -> 90,543 ops/s (1.59x -> 1.21x of sqlite), order_limit 9,939 -> 15,107
  (4.94x -> 3.25x), bulk_insert 64,251 -> 73,406 rows/s, bulk_insert_batch
  91,477 -> 112,704; every lane digest unchanged. Rejected on purpose: emitting
  `put_many` for a put-only batch (~2%, but six places pin the `batch` record
  shape and two of them are receipts) and caching the payload encoder by key
  count (insertion order is part of the bytes). Still open:
  `_primary_key_rows` is ~17% of a single-row UPDATE, and UPDATE evaluates its
  statements without a memoized plan.

## Current notes (2026-12-20)

- T441-SQL-HB1TX .. T446-SQL-VM51H close six grammar gaps: named `WINDOW`
  clauses, `GROUPING SETS`/`ROLLUP`/`CUBE` with `GROUPING()` (PostgreSQL only),
  `SELECT` locking clauses (accepted, locking nothing, because there are no row
  locks), `CREATE TEMPORARY TABLE` with session-close purge, `DEFAULT` inside
  `INSERT ... VALUES` (already worked; now pinned), and `VALUES` as an
  expression (`SELECT (VALUES (1))`, row `IN (VALUES ...)`), which closes the two
  gaps T440 recorded. Corpora: PostgreSQL 116/116, MySQL 102/102, SQLite 64/64;
  conformance 15/15; full Python suite 4450 passed, 82 skipped; Node 343 tests,
  342 passed. Every dialect difference is an adapter hook, so the parser
  dialect-site budget stays at 48. PR #292 merged into `staging` at `a1d5e3b`.
  Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`.
- Node cross-language tests spawn `python`; run them with the venv on `PATH`
  (`PATH=/workspace/venv/bin:$PATH node --test tests/*.test.mjs`), otherwise the
  codec-parity cases fail on a bare interpreter.

## Current notes (2026-12-18)

- T248/T247 merged through PR #147 (`c4b1453`); `main` and `staging` are aligned
  after the later SQL commits.
  The durability matrix is 23 scenarios, 0 failed. The local site pre-pilot is
  255 QPS at p99 6.73 ms, 8 acknowledged writes survived `SIGKILL`, 211
  operations ran with WAN sockets blocked, and an 18.72 MB backup restored
  100,219 records. Full Python suite: 1713 passed, 22 skipped; Node 255
  passed. Docs check: 275 files, 0 missing. Release check: green.
  `coreforge doctor`: 40 gates, 1 skipped, 0 failures.
- Workspace restore: Vant `axolotl` `8da71552` is installed at
  `/workspace/project/vant` (0.8.6), with `/usr/local/bin/vant` linked to its
  CLI. The Hypha brain was restored 22/22 from
  `horcrux/hypha-p_mycelium-lattice-2026.svg` (SHA-256 `f5b6a244...`) and
  re-anchored; `vant horcrux verify` and `vant health` report the brain root
  verified.
- T251-PERF/PR #148 merged at `cc96b5e`: `VectorShardedDB.search_batch(...,
  batch_queries=True)` routes all queries once and calls each routed shard's
  `nearest_batch()` once; `route_batch()`, guarded k-means training, and chunked
  `partition_records()` remove per-row loops. Batch search is 1.2-3.0x faster
  at identical keys and exact recall; training 2.1-2.6x, `route_batch()`
  7.5-10x, partitioning 4.8-5.3x; seeded spec hashes are unchanged. Report:
  `labs/reports/T251_VECTOR_SHARD_BATCH.md`.
- T250-PERF/T252-PERF/PR #149 merged at `abafd64`: filtered
  `MyceliumDB.search()` and `search_batch()` apply the payload predicate to the
  conservative candidate set before ranking, so filtered batch search is 9-21x
  faster with identical digests. Bulk `delete_many`/`delete_where` with a
  loaded payload index now compacts in one pass when the batch covers at least
  1/32 of the store; scattered-half deletes are 3.8-4.8x faster. Reports:
  `labs/reports/T250_FILTERED_SEARCH_PREFILTER.md`,
  `labs/reports/T252_BULK_DELETE_PAYLOAD_INDEX.md`.
- T253-PERF/PR #150 merged at `ce0027c`: exact payload-index plans skip the
  redundant compiled-predicate pass, while conservative plans still check each
  candidate. Single and batch filtered search improve 1.6-3.0x with identical
  digests. Report: `labs/reports/T253_FILTERED_SEARCH_EXACT_CANDIDATES.md`.
- T254-OPS: task keys are now `T###-LANE`, allocated by the main thread with
  `scripts/task_ids.py next --lane LANE`; CI runs `task_ids.py check`. The
  draft collisions were cleaned up as `T251-PERF` (from T249), `T250-PERF`,
  `T252-PERF` (from T251), and `T253-PERF`.
  Report: `labs/reports/T254_OPS_TASK_ID_PROTOCOL.md`.
- T255-OPS-W4ERA: new task keys are `T###-LANE-<nonce>` with a five-character
  Crockford Base32 nonce. Legacy T1-T254 keys without a nonce stay valid.
  `next` generates the nonce; `check` rejects duplicate full keys, duplicate
  base keys, and new keys without a nonce. The checker accepts `--root`,
  `--tasks`, `--artifact-dir`, `--lane-required-from`, and
  `--nonce-required-from` for other repositories. Portable protocol:
  `docs/TASK_IDS.md`. Next key: run the
  allocator. Report: `labs/reports/T255_OPS_TASK_ID_NONCE.md`; receipt:
  `labs/data/task_ids_t255.json`.
- T256-SQL-EVASZ: `_equi_join_keys()` returns every equality pair from an `AND`
  tree and supports multi-column `USING`. `_hash_join()` buckets on the tuple;
  `_join_index_filter()` emits one `$in` per key column under `$and`. `OR`
  subtrees and extra `ON` predicates stay exact. 5k x d8: composite `ON`
  156.63 -> 0.41 ms, `USING` 30.82 -> 0.42 ms, composite count 171.91 -> 17.86
  ms. Composite count uses the general hash path at T256; T257 adds the direct
  composite count. The single-key direct count is unchanged. Tests:
  `tests/test_sql_c4.py`; report:
  `labs/reports/T256_SQL_EVASZ_COMPOSITE_JOIN.md`; receipt:
  `labs/data/join_probe_t256_evasz.json`.
- T257-SQL-TVGD4: `_fast_join_count_direct()` accepts key-column lists and
  hashes tuple keys; `_fast_join_count_single()` keeps the scalar path so
  single-key joins do not regress. Composite `COUNT(*)` 5k x d8: 171.91 ->
  0.19 ms; 50k: 205.77 -> 0.75 ms. Single-key controls stay flat. Tests:
  `tests/test_sql_c4.py`; report:
  `labs/reports/T257_SQL_TVGD4_COMPOSITE_FAST_COUNT.md`; receipt:
  `labs/data/join_count_probe_t257_tvgd4.json`.
- T274-OPS-CWJ1A: coreforge moves to exact 1.9.0; `update`, `sync`,
  `publish declare --check`, and `doctor` pass (40 gates, 1 skipped, 0 fail).
  The re-rendered `publish.yml` carries the 1.9.0 registry probes, npm private
  guard, prerelease dist-tag, and GitHub prerelease flag. The why/what/how
  shared-page seams remain unseeded. The release lane is live: tag `011b061`,
  run 50582793223 green. npm, PyPI, native PyPI, crates.io, the GitHub Release,
  and verify all pass; native PyPI serves four wheels. The native fragment uses
  the PyPI action on Linux x86_64 and `scripts/pypi_oidc_publish.py` on
  arm/macOS/Windows because the action is Linux-only; the proof runs under
  bash.
- T405-SQL-408C1: dialect semantics live in `Dialect` **fields**, not executor
  branches, so a second execution lane reads the decision instead of restating
  it. Added `length_counts_bytes`, `greatest_nulls`,
  `ceil_floor_returns_integer`, `concat_nulls_propagate`, `pipe_operator`,
  `pipe_requires_text`; the executor's `dialect.name` sites fell 40 -> 33.
  `tests/test_sql_dialect_census.py` holds both counts as an exact ratchet
  (executor 33, parser 40): lowering is a win, raising is a deliberate edit.
  Report: `labs/reports/T405_SQL_DIALECT_FIELDS.md`.
- T406-SQL-2BQ0G: corpus cases carry an optional `lane`. `semantics` (default)
  means every engine lane must answer identically; `execution` marks a pinned
  plan or scan shape another engine may choose differently, which today is only
  the eight `EXPLAIN` cases (5/2/1). `load_corpus` rejects other values, the
  receipts report `lanes` counts, and a test requires an `execution` tag to be
  earned by an EXPLAIN step. Report: `labs/reports/T406_SQL_CORPUS_LANES.md`.
- T407-SQL-6NXZT (SL1 of `labs/PRD_SQL_LANES.md`): `tests/test_sql_function_coverage.py`
  sweeps every PostgreSQL (77) and MySQL (78) allowlisted name with seven
  argument shapes and fails if any name is entirely undefined; no name is, so
  the T404 class is closed. The sweep's other direction named the real gap:
  `DATE_FORMAT` now works with the documented token set (`%i` minutes, `%s`
  seconds, `%c`/`%e`/`%k`/`%l` unpadded, `%D` ordinal; unknown specifier
  `22007`), alongside `DATEDIFF` and the `YEAR`/`MONTH`/`DAY`/`DAYOFMONTH`/
  `HOUR`/`MINUTE`/`SECOND` extractors. Absent client functions live in
  `DOCUMENTED_MISSING` (19 MySQL, 16 PostgreSQL) and are asserted to answer
  `42883`; T412 fills them. MySQL corpus 93. Report:
  `labs/reports/T407_SQL_FUNCTION_COVERAGE.md`.
- `labs/PRD_SQL_LANES.md` is the contract for one dialect surface across more
  than one execution engine: semantics in `Dialect` fields, corpus
  `semantics`/`execution` tags, a shared plan (never a second parser), and
  `MYCELIUM_SQL_ENGINE=shadow` parity as the merge gate. SL1 is done; SL2/SL3
  are unblocked Python work; SL4/SL5 wait on a second-engine decision.
- T412-SQL-9W1PE: the MySQL and PostgreSQL function gaps named by T407 are
  filled except where a language feature blocks them. MySQL `STR_TO_DATE`,
  `TIMESTAMPDIFF` (complete units; the bare unit keyword gets a parser special
  case next to `EXTRACT`), `UNIX_TIMESTAMP`/`FROM_UNIXTIME`, `SUBSTRING_INDEX`,
  `FIND_IN_SET`, `ISNULL`, `TRUNCATE`, `BIN`, `CONV`, `BIT_LENGTH`,
  `DAYOFWEEK`/`DAYOFYEAR`/`LAST_DAY`; PostgreSQL `TO_CHAR`/`TO_TIMESTAMP`,
  `PG_TYPEOF`, `GEN_RANDOM_UUID`, `CLOCK_TIMESTAMP`, `JSONB_EXTRACT_PATH[_TEXT]`.
  The `_text` JSON variants return text, which also fixed a pre-existing wrong
  return type. Scalar helpers live in `mysql.py`/`postgres.py`; the executor
  name-site count stays 33. Still absent with reasons: `INTERVAL` grammar
  (`DATE_ADD`/`DATE_SUB`), a JSON path setter (`JSON_SET`/`REMOVE`/`KEYS`), and
  the array type system. Corpora 94/95/60. Report:
  `labs/reports/T412_SQL_FUNCTION_GAPS.md`.
- T413-SQL-5411P (SL6): MySQL `INTERVAL <expr> <unit>` parses inside
  `DATE_ADD`/`DATE_SUB`/`ADDDATE`/`SUBDATE` and is a syntax error anywhere else
  (MySQL rejects `SELECT INTERVAL 1 DAY` too), so no half-built interval can
  reach the projection. Units run `SECOND` to `YEAR`; month/quarter/year steps
  clamp through `calendar.monthrange` (`2024-01-31 + 1 MONTH` is
  `2024-02-29`), a date-only argument stays a date, an unknown unit is `42000`,
  and another dialect answers `42883` because the allowlist decides.
  `ADDDATE(d, 7)`/`SUBDATE(d, 7)` are day counts. MySQL corpus 96; tests
  `tests/test_sql_interval.py`. PostgreSQL `interval '1 day'` literals remain
  out of scope. Report: `labs/reports/T413_SQL_INTERVAL.md`.
- T415-SQL-B8DG9 (SL7): MySQL `JSON_SET`/`JSON_REMOVE`/`JSON_KEYS` on
  `mycelium_ext/adapters/sql/jsonpath.py`, a token-based walker that both
  spellings can use (MySQL `$.a[0]`, PostgreSQL one argument per step). A
  mutator only touches paths that exist, refuses a wildcard with `42000`, and
  returns a new document. The MySQL `DOCUMENTED_MISSING` set is **empty**; the
  coverage test now skips that check with a reason rather than passing
  vacuously. `JSON_LENGTH` also stopped returning `NULL` for a one-argument
  object or array. MySQL corpus 97. Report:
  `labs/reports/T415-SQL-B8DG9_SQL_JSON_MUTATORS.md`.
- T416-SQL-NQ02W (SL8, todo): PostgreSQL scalar and array completeness —
  `TO_DATE`, `AGE`, `POSITION(x IN y)`, `interval` literals, `ARRAY[...]`,
  `STRING_TO_ARRAY`, `ARRAY_LENGTH`, `ARRAY_AGG`, `ARRAY_TO_JSON`,
  `ROW_TO_JSON`. The array family is a type change (Python lists as the array
  value), `ARRAY_AGG` joins the existing aggregate machinery, and
  `GENERATE_SERIES` waits on a set-returning decision. Done means the PostgreSQL
  gap set is empty with a corpus case per name. See `labs/PRD_SQL_LANES.md`.
- T416-SQL-NQ02W (SL8, first slice, merged #263): PostgreSQL has
  `ARRAY[...]` (the lexer gained `[`/`]`; an array is a function node returning
  a Python list, not a new AST type), `STRING_TO_ARRAY`, `ARRAY_LENGTH`,
  `ARRAY_TO_JSON`, `ARRAY_AGG` (with `DISTINCT`/`ORDER BY`/`FILTER`, and it
  **keeps NULL elements** because its branch runs before the usual None filter),
  `POSITION(x IN y)` as grammar lowered to `strpos`, `TO_DATE` (inverse of the
  documented `TO_CHAR` subset), and `AGE`. The coverage test now has three
  categories: allowlisted, `DOCUMENTED_MISSING` (answers `42883`), and
  `SYNTAX_ONLY` (a plain call is a syntax error; currently only `position`).
  PostgreSQL corpus 95. Still open: `interval` literals (needs typed literals
  and date operators), `ROW_TO_JSON` (no composite value), `GENERATE_SERIES`
  (set-returning), and `::text[]` casts. Report:
  `labs/reports/T416_SQL_POSTGRES_ARRAYS.md`.
- T417-SQL-6CHQH (SL8, second slice, merged #264): PostgreSQL `INTERVAL`
  literals (`'1 day'`, `'1' DAY`, `'1-2'`, `'7 days 03:04:05'`, fractional
  units) plus `date`/`timestamp` `+`/`-` interval and `interval ± interval`.
  `Interval` subclasses `str` and keeps `months`/`days`/`seconds` apart, because
  a month is not a fixed length (`2026-01-31 + 1 mon` is `2026-02-28`); month
  steps clamp through `calendar.monthrange`. The unit vocabulary lives in
  `dialect.INTERVAL_UNITS` so the parser never mistakes a following `AS` for a
  qualifier. `interval * n` is refused with `42883`, and `timestamp -
  timestamp` still needs temporal typing. Parser dialect-site budget is now 41.
  PostgreSQL corpus 96. Report: `labs/reports/T417_SQL_POSTGRES_INTERVAL.md`.
- Next PostgreSQL slice: `DATE '...'`/`TIMESTAMP '...'` typed literals and
  `::text[]` casts share one typed-literal mechanism, and that is what
  `timestamp - timestamp` needs to become an interval. `ROW_TO_JSON` needs a
  composite value; `GENERATE_SERIES` needs the set-returning row-shape decision.
- T418-SQL-5BQ6Q (SL8, third slice, merged #265): PostgreSQL typed literals
  (`DATE '...'`, `TIMESTAMP '...'`), the `::` cast operator (the lexer emits one
  `::` token), casts to `date`/`timestamp`/`int`/`boolean`/`json[b]`, array
  casts (`'{1,2,3}'::int[]`, `ARRAY[...]::text[]`), and `date`/`timestamp`
  subtraction returning an interval. Two new pieces of machinery:
  `Adapter.cast_type()` (defaults to `column_type()`) so a cast keeps
  `date`/`timestamp`/`[]` while DDL storage mapping stays `text`, and
  `Temporal(str)` carrying `stamp`/`kind` so `-` can tell a duration from a text
  subtraction. Both the typed literals and `::` are PostgreSQL-only; MySQL and
  SQLite raise `42601`, so the parser dialect-site budget is now 43.
  `array + array` and `date + date` raise `42883`. PostgreSQL corpus 97.
  Report: `labs/reports/T418_SQL_POSTGRES_CASTS.md`.
- Correction to the T418 note above: `generate_series` **already works in
  `FROM`** (as do `unnest`, `json_array_elements`, `jsonb_object_keys`, and
  `regexp_split_to_table`, with a `MAX_TABLE_FUNCTION_ROWS` cap of 1,000,000 and
  error `54000`). The open gap is the *target-list* call shape, which multiplies
  rows and is a different semantic. `tests/test_sql_function_coverage.py` lists
  `generate_series` under `DOCUMENTED_MISSING` because a plain call answers
  `42883`; that entry is about the scalar call shape, not about `FROM`.
- 2026-12-27 close-out: PR #287 (`2870331`) merges the forage CLI fixes
  (`forage publish <foray-root>` reads `receipts/`, own reads use a stable
  observer identity, token parsing is case-insensitive), and the publish lane is
  fully rendered again (see the release-lane note). `staging` and `main` are
  aligned; the full suite is 4324 passed, 82 skipped; the site build renders
  28/28 routes with the prestruct, head, and shipped gates clean and
  `coreforge doctor` at 0 fails.
- T434-SQL-BMWA6 (merged #286) and T433-SQL-CATX1 (merged #284): the
  PostgreSQL array surface is readable now. `arr[1]` is 1-based and `NULL` out
  of range, `arr[2][1]` walks nested arrays, `arr[1:2]`/`arr[:2]`/`arr[2:]`/`arr[:]`
  clamp their bounds, `x op ANY|ALL|SOME (array)` uses three-valued logic folded
  through `_compare3`, `||` concatenates an array on either side, and
  `unnest(a, b)` zips with `NULL` padding (derived tables and CTEs resolve
  through a per-arity source shape). Two parser notes: the tokenizer treats `:`
  inside `[` `]` as a slice delimiter instead of a named parameter, and
  `any_all` is a `Dialect` field so the parser ratchet stays at 48. `ANY` over a
  subquery is a recorded `later` item; array lower bounds are `never`.
  `INTERVAL '90'` is seconds now too. Open follow-up: dropping an untranslatable
  `AND` conjunct from payload pushdown is logically safe but breaks the
  order/limit fast paths, which treat an exact plan as the whole predicate; it
  needs a partial bit through `payload_plan`. Reports:
  `labs/reports/T434_SQL_ARRAY_ACCESS.md`,
  `labs/reports/T432_SQL_CALENDAR_SERIES.md`.
- T432-SQL-JD7Q2 (merged #283): `generate_series(start, stop, interval)` walks
  `date`/`timestamp` with `shift_temporal`, so month ends clamp, a negative step
  descends, a step pointing away from the range returns nothing, a zero step is
  `22023`, and a temporal series without a step is `42883`. Works in `FROM`,
  `WITH ORDINALITY`, `ROWS FROM`, derived tables, and CTEs. Two latent bugs came
  out of it: a negative step was negated twice on the way to `shift_temporal`
  and ran into the row cap, and `interval '1 day -2 hours'` matched the `1-2`
  year-month branch while `Interval` rendered `-1 day 02:00:00` for the value
  `22:00:00`. `Interval` now normalizes days and time to one sign at
  construction, matching PostgreSQL at input. Report:
  `labs/reports/T432_SQL_CALENDAR_SERIES.md`.
- T430-SQL-1M32T (merged #282): `ROWS FROM (f(...), g(...))` zips table
  functions row by row, padding a shorter one with `NULL`, with `AS (a, b)`
  labels, `WITH ORDINALITY`, and an outer alias column list. The shape for the
  pre-row path comes from `TABLE_FUNCTION_SCHEMA`; `Dialect.rows_from` keeps the
  parser dialect budget at 48. Two functions of one name raise `42702` and name
  the fix (`AS (name)`), which is deliberate: PostgreSQL splits them by
  position, but a row here is a dict keyed by name, so the second value would
  silently replace the first. Report: `labs/reports/T430_SQL_ROWS_FROM.md`.
- T428-SQL-BJJMJ (merged #280): a table function works in a derived table or
  CTE `FROM`. `_source_columns` had no `TableFunctionRef` branch, so the same
  query worked at the top level and failed one level down; the shape now comes
  from `TABLE_FUNCTION_SCHEMA` because a subquery's arguments may read outer
  rows. A derived table also names its columns (`FROM (SELECT 1, 2) s(a, b)`),
  mismatch `42P10`, accepted in all three dialects since the form was a parse
  error before. Report: `labs/reports/T428_SQL_SUBQUERY_TABLE_FUNCTIONS.md`.
- T426-SQL-XNGXF (D3 close-out, merged #279): `(expr).*` expands a row. The
  select-item parser rewrites it, so no projection path sees a new node: a row
  constructor becomes one `FieldAccess` item per field (`f1`..`fn`), and a
  parenthesised table alias becomes `Star(name, composite=True)`. That flag
  keeps PostgreSQL's distinction: `(a).*` on a scalar column is `42809`, while a
  bare `a.*` stays `42P01`. `AS` on an expansion and `(ROW()).*` are `42601`.
  Report: `labs/reports/T426_SQL_FIELD_STAR.md`.
- T425-SQL-TMHM3 (SL9d, merged #278): a set-returning function in the
  target list expands one input row into several output rows.
  `_table_function_values` is shared with `FROM`; `_project_rows_raw` is the
  1:N seam. `LIMIT`/`OFFSET` count expanded rows, several SRFs expand in
  lockstep with `NULL` padding, and `generate_series` clamps to the remaining
  row budget, so `LIMIT 5` over 1M is 0.03 ms instead of 213 ms. The
  DISTINCT-adjacent paths moved to the seam; `plain_projection` excludes SRF
  items, which also switches off the scan `LIMIT` pushdown and
  `_distinct_stop`. Rejections: `0A000` for a misplaced SRF, an SRF beside an
  aggregate, ordering by an expanded alias, and multi-column SRFs; `42803`
  inside an aggregate argument; `42883` for MySQL/SQLite via the new
  `Dialect.select_srf` field. Report: `labs/reports/T425_SQL_TARGET_SRF.md`.
- T424-SQL-11M55 (merged #277): `(expr).field` parses after a column
  reference as well as a row constructor, so `(d).id` reads a field of a table
  row, including an alias, a CTE source, and a derived table. A scalar operand
  raises `42809`; the result column takes the field name. `(expr).*` and
  `(1 + 1).f1` stay documented divergences (`42601`). Report:
  `labs/reports/T424_SQL_FIELD_ACCESS.md`.
- T423-SQL-R8W2D (SL9c, merged #276): row JSON. `ROW_TO_JSON` uses `f1`/`f2`
  for an anonymous row and the column names in declared order for a table
  alias; a bare alias (`SELECT d`) is a row value, which meant disabling
  column narrowing for that name and compiling the alias into the source's
  columns. `json_build_object`/`json_build_array` (and `jsonb` forms) build
  nested JSON: built JSON is a `JsonRaw` `str` subclass so a nested builder is
  not quoted. `json_agg`/`jsonb_agg` keep `NULL`, and honour `DISTINCT`,
  aggregate `ORDER BY`, `GROUP BY`, and windows. Two pre-existing bugs fixed:
  window `array_agg`/`json_agg` raised `UnboundLocalError`, and nested JSON was
  double-encoded. The alias shortcut must not shadow a real column
  (`SELECT json_object_keys FROM json_object_keys(...)` is a column). Report:
  `labs/reports/T423_SQL_ROW_JSON.md`.
- T422-SQL-7YQ4M (SL9b, merged #275): PostgreSQL row values. `ROW(a, b)` and
  `(a, b)` build a `RowValue`; `(expr).f1` reads an anonymous field; comparison
  is lexicographic with SQL null semantics through the single `_compare3`
  funnel, so `=`, `<>`, `<`, `<=`, `>`, `>=`, `IN`, `ORDER BY`, and `DISTINCT`
  all gain rows; `::text` renders record text `(1,a)`. D1 ("a row is never a
  column type") is enforced at *every* route to storage, and three leaked:
  untyped payload columns, the primary key, and integer assignment coercion
  (which calls `coerce_value`, not `cast_value`). `RowValue` lives in
  `mycelium_ext/adapters/sql/values.py` because `base.py` cannot import
  `postgres.py`; it is a `str` subclass, like `Temporal`, and deliberately not a
  tuple, because arrays are lists. Report: `labs/reports/T422_SQL_ROW_VALUES.md`.
- T421-SQL-2K9VD (SL9a, merged #272): implicit cross join in the `FROM` list.
  `FROM a, b` had never parsed in `SELECT`; every comma was `42601`, so the
  commonest cross join in SQL was unavailable. `parse_select` now folds
  comma-separated items into `Join(..., "cross")`, mirroring `UPDATE ... FROM`.
  Adds `json_each`/`json_each_text`/`json_object_keys` beside the `jsonb_`
  spellings. Watch the parser's local names: calling the FROM list `items`
  shadowed the select list and made comma queries project the FROM items.
- Two corrections to the SL9 PRD found while building SL9a. `LATERAL` is
  **supported** (`JOIN LATERAL (SELECT ...)` and `LATERAL` table functions), so
  it is not a non-goal. The real divergence runs the other way: a PostgreSQL
  table function is always evaluated per outer row, so `FROM t, f(t.n)` works
  where PostgreSQL demands `LATERAL`. That is a documented superset, not a
  parity claim. Lesson: in a section headed "measured", infer nothing.
- T419-SQL-SCRSP (SL9 design, docs only): `labs/PRD_SQL_ROW_VALUES.md` is the
  contract for row values. D1 is the load-bearing decision: a row value is a
  **transient query value**, never a column type, so no snapshot, WAL, payload
  index, schema, or format digest changes. `RowValue` is deliberately not a
  `list` (arrays are lists) so `ARRAY[...]`, `unnest`, and `ARRAY_AGG` cannot
  silently accept rows. `LATERAL` is a non-goal; target-list SRFs are their own
  phase because they change projection from 1:1 to 1:N.
- CI note: `scale-gate` first failed on the search-perf candidate choosing a
  different plan (`nprobe=1`, 150 candidates) than the fixed baseline. A rerun
  was green; the search-perf gate remains sensitive to host timing.

## Current notes (2026-12-17)

- Post-pass7 merges (2026-12-17): PR #131 merges T231 SQL executor tuning;
  PR #133 merges T232 scalar and MySQL collation parity; PR #135 merges T233
  SQL edge and scan-cost gaps; T237-T239 add SQL compatibility rounds, table
  functions, and MySQL `JSON_TABLE`; T241 adds dialect string aggregates. The
  SQL corpora are 88/88, 88/88, and 56/56, and shared conformance is 15/15.
  PR #134 moves site page CSS from shell-owned `web/src/styles.css` to
  site-owned `web/src/pages.css`. PR #132 restores
  `integrations/vant/README.md` to the npm `files` allowlist (16 files in the
  tarball). PR #138 adds bounded `ShardedSearch` (T240). PR #137 is the seventh
  docs/content pass. `T233-SQL` and `T233-ROUTING` disambiguate the two
  T233 tasks.
- Pre-release hardening: `pyo3` 0.29.3 and the Rust `numpy` crate 0.29.0 clear
  RUSTSEC-2026-0176; PyO3 calls use `py.detach`. SQL `LIKE` uses a wildcard
  matcher, not a backtracking regex. `MYCS4` canonical JSON rejects integers
  outside the finite float range. Backup and branch readers reject symlinked
  directories and snapshots. HTTP replication caps success and error bodies at
  64 MiB. A second pass verifies backup checksums before restore, rejects
  symlinked backup/branch/lane manifests and branch `HEAD`, turns search-budget,
  SQL/planner, CLI-vector, timeout, and fit-threshold numeric overflow into
  validation errors, and validates canonical JSON keys before sorting. Gates:
  the Python suite with and without the native wheel, Node tests, the Rust
  workspace tests, and `cargo audit`.
- Community audit ladder: `scripts/ops/audit.py` wraps the S0 scale and S5
  soak harnesses. Work defaults to `~/.local/share/mycelium/audit`; raw
  receipts get a `mycelium-audit@1` host envelope. `sift100k` uses the first
  100,000 base vectors and recomputes exact truth; `sift1m` and `--level 24h`
  are opt-in, never init defaults. Wrappers: `scripts/ops/soak-24h.sh`,
  `scripts/ops/scale-sift-100k.sh`, `scripts/ops/scale-sift-1m.sh`. Docs:
  `docs/AUDIT.md`.
- Opt-in lane solves: `audit.py solve --jobs N` and `soak --solve-jobs N` run
  the existing data-only `lane_worker` after the soak target. The receipt
  reports measured solves/hour, a day estimate, and a parallel upper bound from
  CPU count. Nothing uploads; no submitted command executes.
- Hardening: backup, branch, and changefeed manifests reject unsafe paths;
  remote range reads require http(s) and reject scheme-changing redirects;
  `POST /v1/query` defaults to the 1000-row cap and a null `max_rows` cannot
  bypass it. Tests: `tests/test_backup.py`, `tests/test_branches.py`,
  `tests/test_changefeed.py`, `tests/test_remote_snapshot.py`,
  `tests/test_http_api.py`, `tests/test_ops_audit.py`.
- T231: shared SQL executor tuning keeps the dialect surface and adds cached
  key order until the next write, payload-built scan rows, hash-bucket
  equi-joins and join counts, faster aggregate paths, equality pushdown, and
  qualified-column resolution across joins and CTEs. Duplicate bare columns
  raise `42702`. Corpora stay 87/87, 85/85, and 55/55. The release ledger has
  no `generated_at` field; `registry_checked_at` moves only when registry facts
  change, and PyPI/crates probes read HTTP status codes rather than curl exit
  status.
- T141/T144: vector rows preserve `float32`; E8 IVF codes choose `int8` when
  they fit and promote to `int16`/`int32`/`int64` otherwise. On 1M SIFT steady
  RSS is 1.41 GB (from 2.63 GB), snapshot 224 MB (from 243 MB), build peak
  4.61 GB (from 7.82 GB), recall 0.973. Reports:
  `labs/reports/T141_COMPACT_STORAGE.md`,
  `labs/data/t141_compact_storage.json`.
- T143: `adaptive_nprobe`/`adaptive_extra` and `search_batch()`; HTTP
  `/v1/collections/{name}/search-batch`. Adaptive 1.4 raises 1M SIFT recall
  from 0.969 to 0.985 at fixed nprobe 4 / 150 candidates. Default stays fixed.
- T142: forked `HttpReplicaCluster` workers share arrays COW but must not use
  the parent's native Rayon pool. Workers disable native by default;
  `--native-in-workers` opts in. Four 1M workers share ~1.33 GB PSS.
- T139: `experiments/durability_drill.py` passes three 1M SIGKILL/replay/
  reader cycles. T228 completed the 24-hour soak (run `49800274737`, 86,400.048 s, 0 errors).
- T140: `tests/test_format_freeze.py` pins MYCS1/2/3/4, MYCD1/2/3, snapshot
  meta v1, and the default packed-E8/D4 descriptor digests. Report:
  `labs/reports/T140_FORMAT_FREEZE.md`.
- T145: `persist_index=False` drops the 1M snapshot from 224.0 MB to 178.5 MB
  (-20.3%) and rebuilds on open; `snapshot_compresslevel` accepts 0-9.
- Version: canonical in `pyproject.toml`; `scripts/check_release.py` guards
  every surface. The release tag is pushed at `a92c88e`. Release run
  `49229716769` is fully green; npm, PyPI, native PyPI (four wheels), and
  crates.io publish the release, and the `verify` job passed.
- T168: static docs and site source carry no product version. The release ledger
  and `check_published.py` read `pyproject.toml`; `check_release.py` also checks
  both lockfiles and rejects a version in `web/package.json`;
  `check_docs.py` rejects release-version literals outside
  `CHANGELOG.md`, `labs/TASKS.md`, `labs/DECISIONS.md`, and `labs/reports/`.
  Tests at that pass: 979 Python, 247 Node, 27 sidecar.
- Coreforge cutover (2026-12-13): `site.config.js` + `web/src` + `web/public`
  build all 27 routes; `web/dist` is generated and ignored. The docs lane is
  `.github/workflows/docs-deploy.yml` at `https://docs.creadev.org/mycelium`;
  `staging-ff-sync.yml` keeps `staging` a fast-forward mirror. ADR-56.
  Preview: D4, duoprism, Penrose, and research render; build 27/27; the site
  doctor gates pass; at that cutover the full suite was 996 Python with the
  native wheel, 247 Node, and 16 Rust; CI also runs the pure-Python path;
  geometry tests 15/15.

- T156 (2026-12-13): `/releases` is generated from `CHANGELOG.md` and the npm,
  PyPI, native PyPI, and crates.io APIs by
  `python scripts/generate_releases.py` into `web/src/data/releases.json`.
  `npm run releases:sync` refreshes it; `npm run releases:check` fails when the
  JSON no longer matches the changelog or local version. The build's prebuild
  re-reads the changelog offline, so version bumps cannot leave the page
  silently stale. Tests: `tests/test_releases.py`.
- T157 (2026-12-14): the site shell moves to coreforge 1.5.0. The docs layout
  now carries static `data-theme`/`data-scheme`/`data-schemes` and the generated
  scheme list; `docs/assets/site.css` is the site-owned stylesheet; the
  generated boot owns the bestiary default. The temporary
  `web/public/theme-default.js` shim is gone. This tree omits `docs/cli.md`
  because it collides with the product `docs/CLI.md`; T176 later adopted
  `docs/theme.md` and `docs/shell-cli.md` under a Site rig nav section, and
  `packs/README.md` now documents the local pack tree.
- T159 (2026-12-14): packstruct `1.1.5` and poststruct `1.5.0` are exact
  devDependencies (poststruct moves to `1.6.0` in T176).
  `packs/public/mycelium-content/` is the site-owned content pack: footer
  credit and links, the 20-app suite launcher, audience and legal copy, install
  surfaces, the release ledger, sitemap completeness, theme boot,
  and stale marketing claims. `npm run lint:packs` gates the pack tree;
  `npm run content` runs the pack lint plus the tree gates. Poststruct arms the
  site pack and its prose pack through `coreforge check-shipped`, so the baked
  site is audited for em dashes, AI cliches, filler, and code residue. The
  duplicate baked-content assertions moved out of `test_web_contract.py` and
  `test_web_marketing.py`; their source-wiring and static-host checks remain.
  The web CI job runs both lanes after the build.
- T161 (2026-12-14): the tag lane now creates the GitHub Release object.
  `scripts/release_notes.py` extracts only a dated, non-empty CHANGELOG
  section and refuses `[Unreleased]`. The `release` job has `contents: write`,
  creates or edits the Release, attaches the Python, native, npm, and crate
  artifacts, and is idempotent. Dry runs skip it. Tests:
  `tests/test_release_notes.py`.
- T162 (2026-12-14): post-publish verification reads the registries back.
  `scripts/verify_release.py` compares local artifact SHA-256 values with npm,
  PyPI, native PyPI, and crates.io metadata, checks the npm SHA-512 integrity,
  and requires all four native platform wheels. Tests:
  `tests/test_verify_release.py`. The rendered lane's `verify` job runs the
  coreforge npm and GitHub Release ladders; each publisher job proves its own
  registry, and `scripts/verify_release.py` is the manual cross-registry check.
- T158 (2026-12-14): the web and docs footers credit Creadev.org and link
  `https://creadev.org`; both app launchers list the full 20-app suite from the
  railyard chooser; the docs sidebar links back to `mycelium.creadev.org`.
  Stale coreforge version references, test counts, and the old "MYCS4 is planned"
  codec copy are corrected.
- T151 polish (2026-12-12): home CTAs now go to `/hobbyist` and `/developer`;
  internal route links use `Link`; the suite launcher lists the full family;
  docs add `/install` (no trailing slash) with Python, Node, and CLI
  quickstarts. `tests/test_web_contract.py` checks docs links against local
  permalinks. The `react-router-dom` adopter warning is fixed upstream in
  coreforge PR #183. Production crawl covers the 27 routes plus the 404, and
  the docs crawl covers the docs tree with no broken links; Python 894 passed,
  Node 247 passed.
- First tagged release: the tag is pushed at `74b6e31`. Dry run
  `48934381562` is green. Release run `48934572916` is fully green after the
  `mycelium-db` trusted publishers were fixed. npm, PyPI, PyPI native, and
  crates.io published it; npm and both PyPI projects carry provenance.
  Evidence: `labs/reports/T119_RELEASE.md`.
- R0 done: Cloudflare Pages root `web`, output `dist`, Functions
  `web/functions`; local Pages smoke passes.
- OSS: MIT; all four public projects are live at the current release. The first
  uploads were the untagged bootstrap: npm `mycelium-db`, PyPI `mycelium-db`,
  PyPI `mycelium-db-native` with three native wheels, and crates.io
  `mycelium-db`. `.github/workflows/publish.yml` is the version-gated
  multi-registry publish lane; `.github/workflows/release.yml` is the manual
  artifact-build lane. No long-lived registry token. A manual dispatch builds
  and installs all four native wheels (Linux x86_64, Linux aarch64, macOS
  arm64, Windows x86_64) and publishes nothing. The current release carries all
  four wheels. The GitHub environments `npm`, `pypi`, and `crates-io` exist and
  the publish jobs use them; the Trusted Publishers point at `publish.yml`;
  confirm before the next tag.
  `python scripts/check_published.py` compares all four public projects with
  the local version. First-upload checklist: `labs/reports/first-publish.md`.
- `npm pack` ships 16 files (library + CLI + shared codec + Vant README + README/LICENSE);
  CI installs the tarball in a clean directory and runs the CLI help. Checkout
  bootstrap is `scripts/npm-bootstrap.cjs`; the phone lane is
  `scripts/ship-from-download.cjs`; `prepublishOnly` runs
  `scripts/check-npm-package.cjs`. See `docs/PUBLISHING.md`.
- Registry names: `mycelium-db` is live on npm, PyPI, and crates.io; it is the
  Cargo package name too. The optional native wheel is `mycelium-db-native`;
  the library crate remains `mycelium_core`. PyPI `mycelium-core` belongs to
  `giskard09` and is not ours; crates.io `mycelium-core` is taken by an
  unrelated 2019 crate.
- Next product work: the S7 site/operations pilot. T228 completed the S5
  24-hour soak gate run (`49800274737`, 0 errors, `verify_ok=true`). The
  release is tagged and live; the bootstrap upload stays untagged and its
  registry READMEs are frozen snapshots. The earlier hand-edited `mode: dry-run`
  dispatch was green (run `49776685188`); the rendered lane's own dry-run
  dispatch is still open. A non-tag `mode: publish` dispatch is a re-run path,
  not a cut: each registry skips a version it already serves, and the release
  job requires the tag, so a dispatch for an untagged version publishes and
  then fails at the release. C1 now
  writes roster, proposals, ballots, receipts, and the lane decision to
  MyceliumDB and exports a read-only `MYCS3` snapshot for `/community` (26
  records). T42/T52 is `decided` by a single-maintainer decision to keep 6+5;
  `binding` is true for that decision, `community_vote` is false, and no roster
  or ballot exists. The lane leaderboard is live at `/lanes`; submissions are
  data-only through `experiments/lane_submit.py`. The native PyO3 bridge, Linux
  x86_64, Linux aarch64, macOS arm64, and Windows x86_64 wheel builds, base-E8
  JS/WASM decoding, and the PyPI OIDC release workflow are in place. The current
  release carries all four native wheels.
- Site discovery: `robots.txt` points at `sitemap.xml` (27 URLs) on the
  canonical host. Google Search Console submission is still manual.
- Lane visibility is lane-level, not codec-level. `LaneSpec` carries codec +
  `SearchSpec` + `visibility`; canonical JSON omits public visibility and the
  flat search default, so existing public codec-only hashes stay stable.
  Private lane ids end in `.private`; non-default search ids include
  `.search-v1-<policy>-c<budget>-n<nprobe>-r<rerank>`. `lane_visibility` gates
  portable export for the combined index + codec lane. Python and
  `web/functions/api/lanes/validate.js` must agree on canonical hashes, and the
  JS canonicalizer must sort nested objects recursively, not just top-level
  keys. Tests: `tests/test_lane_visibility.py`, `tests/test_lane_spec.py`,
  `tests/lane_edge.test.mjs`.
- E1 Phase 1: `shared/codec-core.js` is the one JS codec source. Node requires
  it; `web/public/js/codec-core.js` is generated by `experiments.build_web`;
  `tests/codec_shared.test.mjs` and `tests/test_codec_shared.py` guard parity and
  the generated copy. ADR-52.
- E1 Phase 2: Rust workspace `Cargo.toml` + `crates/mycelium-core` covers
  codec, packed formats, CRC, `MYCS3`, and `MYCD3`. `cargo test --workspace`
  checks golden parity. `serde_json` must keep `float_roundtrip`; without it
  manifest floats can differ by one ULP from Python. E8 exposes both `decode`
  (Python float64 order) and `decode_f32` (Node float32 order). PyO3 builds with
  `--features python`; codec-only WASM builds with `--no-default-features
  --features wasm`. Verdict and measurements: `labs/reports/e1-rust-spike.md`.
  Native/PyO3 is a go; browser WASM cutover is a no-go for now.
- E1 Phase 3: `mycelium/store/native.py` selects `MYCELIUM_NATIVE=auto|off|on|shadow`;
  `PackedD4Codec`, `PackedE8Codec`, and `PackedResidualE8Codec` use PyO3
  `NativeD4`/`NativeE8Base`/`NativeE8` when present and keep the Python path as
  fallback. Shadow mode compares bytes
  and float bits. `tests/test_native_bridge.py` covers fallback and parity; the
  `native-python` matrix builds and tests the Linux x86_64 and Linux aarch64
  wheels; `native-wheel-matrix` builds Linux x86_64, Linux aarch64, macOS
  arm64, and Windows x86_64, then runs the native bridge tests. All four
  platforms ship in the current native release. The PyO3 methods
  read contiguous NumPy buffers and return arrays. `nearest_l2` backs all store index searches;
  shadow mode checks its distances against NumPy. E8-PQ flat ADC is ~1.7x faster.
  Portable snapshots can carry `packed-e8`; Python and Node write it, and the
  WASM binding decodes it. Both readers reject a manifest code width or compact
  row width that disagrees with the codec instead of mis-slicing codes. Index
  publishing is not enabled yet. Reports: `labs/reports/e1-native-python.md`,
  `labs/reports/e1-packed-e8-node-write.md`,
  `labs/reports/e1-format-boundary-audit.md`.
- Codec registry: `mycelium/store/codec_registry.py` is the dispatch table;
  `scalar-int8` is a pilot with Python/Node golden parity, not a default lane.
  Contract and promotion bar: `docs/CODECS.md`.
- Text transform gate: the Hadamard lane transform is measured on digits, an
  outlier corpus, and a 1,071-chunk LSA text holdout. Text sits at the E8 recall
  ceiling and shows no gain, so Hadamard stays opt-in. Report:
  `labs/reports/T83_TEXT_TRANSFORM_GATE.md`.
- SQL stage 1: `python -m mycelium_ext.connectors.sql` serves a PostgreSQL-wire subset
  (`SELECT`, payload predicates, vector `<->`, `LIMIT/OFFSET`, catalog,
  aggregates, `GROUP BY`/`HAVING`, joins, and `INSERT`/`UPDATE`/`DELETE`).
  T97 adds writes; `--read-only` opts out. Trust auth only; no TLS.
  `docs/SQL.md`.
- Current suite: CI runs the Python suite with and without the native wheel,
  Node tests, sidecar tests, native-wheel builds, and clean installs of the npm
  tarball and Python wheel. SQL corpora: PostgreSQL 88/88, MySQL 88/88, SQLite
  56/56; shared conformance 15/15.
- C1: `experiments/community_store.py` writes 26 records to MyceliumDB and
  exports `labs/data/community/community.mycs` with a pointer and receipt.
  `web/src/pages/Community.jsx` reads it through
  `web/public/js/community-reader.mjs`; stale pointers, tampered bytes, and
  non-public lanes fail closed. `/community` is in the site nav and exposes the
  roster, ballot, and vote flow. Roster collection is open with 0 of 4 seats
  confirmed; roster and vote records stay empty until real people join. The
  decision record carries the T225 maintainer decision.
- B1: `web/src/pages/Bench.jsx` runs six fixed workloads at 1k/10k/100k/1M
  rows in `web/public/js/bench-worker.mjs`. Results are `field`, include
  p50/p95/p99 and QPS. Every tier is checked against a 512 MiB memory estimate;
  the 1M tier estimates 355 MiB at 32D, and a higher dimension or lower budget
  fails closed with `memory_budget_exceeded`. Example:
  `labs/data/browser_bench_example.json`.
- T33: 56 E8/D4 candidates, 15 Pareto lanes, 56/56 cache reuse.
- T34: `web/src/pages/Lanes.jsx`, data-only submission schema/validator,
  default lane and promotion checklist.
- T35: fixed-corpus worker emits reproducible submissions; the Pages Function
  edge validator is in `web/functions/api/lanes/validate.js`.
- Engine direction: `labs/PRD_ENGINE.md` now has a shared Rust core in
  `crates/mycelium-core`, used by Python through the optional PyO3 wheel.
  Browser WASM cutover is a no-go for now; Node stays on the JavaScript codec.
  Node and Python are both first-class. Runtime/package/sharding plans are in
  `labs/PRD_RUNTIMES.md`; scale, external benchmark, p99/QPS, and reliability
  gates are in `labs/PRD_SCALE.md`; differentiated features are in
  `labs/PRD_FEATURES.md`; SQL compatibility is in
  `labs/PRD_COMPATIBILITY.md` (PostgreSQL + `pgwire` stage 1, Supabase-style
  HTTP stage 2; ADR-48/49/60); SQLite/D1 is an active lane in
  `labs/PRD_SQLITE.md`, alongside PostgreSQL and MySQL; writable serverless
  decisions are in
  `labs/PRD_SERVERLESS_WRITES.md`; repo layout and OSS readiness are in
  `labs/PRD_REPO.md`. The runtime family now includes a site/operations profile
  for on-prem, business-backend, factory-floor, and automation deployments. It
  is a runtime profile over the same engine, not a second database. S1/S3
  receipts cover 1M and 10M on named corpora and hosts; do not turn them into a
  universal million-scale or safety-certification claim.
- T44g: production receipt store smoke **passes** (`npm run smoke:edge:prod`):
  readiness, write, idempotent duplicate, readback, unknown-id 404. The
  disabled/enabled kill-switch drill is `T44h` and **passes**: with
  `LANE_GRID_ENABLED=false`, readiness is `disabled`, POST 503, reads 200; after
  restore, readiness is `ready` and writes 200. T44 is done.
- T36: **production live** at `mycelium.creadev.org/api/lanes/validate` and
  `mycelium-pub.pages.dev/api/lanes/validate`; `/api/lanes/receipts` reports
  `status: ready`, `kv_bound: true`. Local preview proven
  (`npm ci && npm run smoke:edge`), including GET/POST/429/415/413. The staging
  preview is `degraded` because the current Pages UI exposes no Preview binding;
  preview is optional. Edge guards: 64 KiB streamed byte cap, JSON only, 60s
  cooldown, 3-failure 10-minute denylist, hashed client key. Pages bindings are
  dashboard-managed; `web/wrangler.jsonc` is local-preview only and omits
  `pages_build_output_dir` so the dashboard stays editable. See `DEPLOY.md`
  section 3.
- Hosts: canonical `https://mycelium.creadev.org`, direct Pages origin
  `https://mycelium-pub.pages.dev` with no forced redirect. `/data/*` is
  CORS-enabled and the CSP `connect-src` allows both hosts; shard manifests stay
  relative. Policy: `web/public/host-policy.json`, `docs/HOSTS.md`.
- T37: local shard contract in `mycelium/store/sharding.py`: SHA-256 key routing,
  per-shard snapshots, checksummed manifest, global top-k fanout.
- T38: portable shard export (`export_portable`) + Node `ShardedSnapshot`
  fanout. 4 shards, 93 B/code, 0.0506 MB, Node top-1 exact, recall 0.9958.
- T39/T40: real 20 Newsgroups LSA holdout frontier (2000 fit / 300 queries,
  22 Pareto) integrated into `/lanes`; D4 6 92.9%, E8 6+5 96.8%,
  E8 7+5 97.4%.
- T41: promotion dry run. 24 synthetic role votes, 13 keep / 11 promote,
  binding false; default unchanged.
- T43: local browser lab (`web/src/pages/Lab.jsx`,
  `web/public/js/lane-codec.mjs`, `web/public/js/lane-lab-worker.mjs`).
  56 lanes, 1-1000 runs, 5-run job 1.85 s, no upload path.
- Hadamard lane transform: seeded pre-rotation in `LaneSpec` and the JS core.
  Lane ids gain `.t1-hadamard-s<seed>`; identity ids and hashes stay unchanged.
  FWHT blocks are the largest power-of-two divisor of the dimension, so d64,
  d72, d384, and d768 all work without padding. The synthetic Gaussian corpus
  is rotation-invariant, so use the outlier fixture or the digits holdout to
  judge it. Gate report: `labs/data/lane_transform_gate.json`.
- T44b/c: `node experiments/browser_verify.mjs` reruns all 56 lanes and rejects
  metric/byte/network/run tampering; `python -m experiments.lane_grid` serves a
  data-only task and binds a receipt to `task_id`, corpus, and runs before it
  stores it. T44d adds explicit local submission (`experiments/lane_grid_submit.py`).
- T44e: `web/functions/api/lanes/receipts.js` stores bounded browser receipts in
  `MYCELIUM_LANE_EDGE_KV` with a canonical id, 30-day TTL, 60s per-client write gate,
  CORS, and fail-closed `503`. Production KV binding is live; staging preview is
  degraded and optional.
- T44 browser receipt calibration: browser jobs emit an optional `calibration`
  object (`float32-dot-64x1000`, ops, dim, elapsed_ms). Edge and Python validate
  and store it, but the receipt id excludes it so device speed does not split
  otherwise identical quality receipts.
- T57: payloads are strict JSON. `mycelium/jsonutil.py` rejects non-finite
  numbers and non-string object keys before WAL/snapshot writes; `verify()`
  reports the same failure instead of accepting Python's `NaN` extension.
- T58: the Vant sidecar takes the same `<path>.lock` as `MyceliumDB`; a second
  writer exits 3, `/health` reports the lost lock as 503, and `/search` returns
  stable 400 codes plus an echoed effective `top_k` (#37/#38).
- T59: a torn WAL tail is still truncated on writable open, but the repair is
  reported as `wal.repaired` in `stats()`/`verify()`; `verify()["ok"]` stays
  false until `acknowledge_repair()` (#41). `stats()["wal"]` is now a block,
  with the path at `stats()["wal"]["path"]`.
- T60: unreadable or truncated snapshots raise `ValueError("cannot read
  snapshot ...")` from `MyceliumKV.load` instead of leaking NumPy `EOFError`,
  `BadZipFile`, or a pickle probe error.
- T61: the sidecar authenticates before reading a body, compares tokens with
  `hmac.compare_digest`, answers 401 with `WWW-Authenticate`, and caps POST
  bodies at 1 MiB (`MYCELIUM_SIDECAR_MAX_BODY_BYTES`) with 413.
- T62: `restore()` refuses a source with a non-empty `<backup>.wal` instead of
  copying a stale snapshot prefix and reporting healthy.
- T63: the sidecar reports `store` as `open|closed|damaged`, refuses damaged
  reads with `MYCELIUM_STORE_DAMAGED` (503), adds `/verify` and `/backup`, and
  the Vant connector rejects an unknown contract with
  `MYCELIUM_CONTRACT_MISMATCH`.
- T64: sidecar contract 2 adds `/get`, `/get-many`, `/scan`, and `/count` with
  the Python read shapes; the connector exposes `getAsync`, `getManyAsync`,
  `scanAsync`, and `countAsync`.
- T65: the npm package exports `mycelium-db/vant`, `mycelium-db/vant/adapter`,
  and `mycelium-db/vant/snapshot`; `npm pack` must contain the connector and
  adapter, and the connector refuses an unsupported contract.
- T66: sidecar `/delete-many`, `/delete-where`, and `/delete-range` delete in
  one WAL frame; `/delete-many` reports `missing`, and an empty where filter is
  refused. Connector adds `deleteManyAsync`, `deleteWhereAsync`, and
  `deleteRangeAsync`.
- T67: `/search` accepts `where`, `prefix`, `after`, `before`, and `explain`;
  predicates run before ranking, the planner verdict returns when asked, and
  hit vectors are read from the store without an N+1 `get`.
- T68: the sidecar accepts `--index flat|ivf|e8-ivf` and `--nprobe`; `/health`
  reports both. Search returns `candidates`/`searched`, and `distance` is
  `1 - score` from the same cosine read. Recall and latency are recorded in
  `labs/reports/T68_SIDECAR_INDEX.md`.
- T69: `MYCELIUM_SIDECAR_TOKENS`/`--tokens` accepts `{token, role}` records for
  `read`, `write`, and `admin`; forbidden routes answer 403
  `MYCELIUM_FORBIDDEN`, and `/health` reports `auth` and `role` without the
  token. A single token remains an admin token.
- T71: the live Vant path requires the Python sidecar; Node snapshots were
  offline/read-only at T71. T61/T92 later added Node single-file writes and
  `MYCD3` delta appends, but portable shards stay read-only. `mycelium-db doctor`
  checks `/health` and fails closed with the start command. Measured HTTP search
  latency is in `labs/reports/T71_NODE_PATH.md`.
- T72: sidecar collections are namespaces with their own width, codec, index,
  and file (`index.<collection>.npz`); every POST accepts `collection`, and
  search/scan/count/delete stay inside it. `/health` lists collections. A
  collection is not a shard (`docs/SHARDING.md`).
- T70: sidecar writes cover `/put`, `/write-batch` (one WAL frame),
  `/compare-and-set`, `/update`, and `/delete-prefix`; CAS returns
  `applied:false` with the current value, and the backend lock makes racing
  CAS calls apply once. Connector adds `putAsync`, `writeBatchAsync`,
  `compareAndSetAsync`, `updateAsync`, and `deletePrefixAsync`.
- T56: payload filters live in `mycelium/filters.py` and
  `MyceliumDB.search(where=...)`, with `search --where` in the Python CLI and
  `search FILE|DIR --where` in the Node CLI. Predicates are JSON equality,
  `$eq/$ne/$in/$nin/$gt/$gte/$lt/$lte/$exists`, and top-level `$and/$or`.
  Filtering is a post-filter over the candidate set: flat is exact, approximate
  indexes keep their own candidate order. `python -m experiments.filter_receipt`
  writes `labs/data/filter_receipt.json`; `labs/reports/T56_FILTER_EDGE.md` has
  the break-hunt notes.
- T57: `mycelium/payload_index.py` adds a lazy in-memory payload index for
  equality, `$eq`, `$in`, `$exists`, and compatible `$and`/`$or`; T59 extends
  it to ordered and negative operators. `MyceliumDB.plan_filter` and
  `payload_index_stats` expose the plan, and `search --explain` exposes it in
  the Python CLI. T127 adds snapshot persistence and T128 keeps a loaded index
  current on writes, replay, and deletes. `python -m
  experiments.filter_index_receipt` writes `labs/data/filter_index_receipt.json`;
  `labs/reports/T57_INDEX_EDGE.md` records the conservative-candidate top-k bug
  found and fixed.
- T58: `MyceliumDB.scan` and `ScanPage` add key-ordered prefix/filter/reverse
  pagination with an exclusive `after` cursor. Python CLI `scan` and Node
  `scan FILE|DIR` share the contract. `docs/SCAN.md` documents the cursor and
  cost; `python -m experiments.scan_receipt` writes
  `labs/data/scan_receipt.json`. Scan is not snapshot-isolated.
- T59: `PayloadIndex` adds sorted numeric/string values and candidates for
  `$ne`, `$nin`, `$gt`, `$gte`, `$lt`, `$lte`; non-scalar operands still scan.
  `python -m experiments.range_index_receipt` writes
  `labs/data/range_index_receipt.json`.
- T60: `compare_and_set`, `delete_if`, and one-frame `delete_many` are in
  `MyceliumDB`; WAL op 6 replays batch deletes. Python CLI adds
  `compare-and-set`, `delete-if`, `delete-many`. See
  `docs/CONDITIONAL_WRITES.md`; receipt at
  `labs/data/conditional_write_receipt.json`.
- T61: Node `mycelium-db` adds `put`, `put-many`, `delete`, `delete-many`,
  `compare-and-set`, `delete-if` with full durable saves for single
  packed-residual-e8 `MYCS3` files. E8 base packing pads non-byte-aligned
  dimensions. Shards stay read-only. Receipt at
  `labs/data/node_write_receipt.json`.
- T62: `MyceliumDB.update` replaces or shallow-merges a payload and optionally
  creates with a vector. Python and Node CLI `update`. See `docs/UPDATES.md`;
  receipt at `labs/data/update_receipt.json`.
- T63: `delete_prefix`/`clear` delete key ranges in key order through one
  `delete_many` WAL frame; Python and Node CLIs. See `docs/PREFIX_DELETE.md`;
  receipt at `labs/data/prefix_delete_receipt.json`.
- T64: `get_many` preserves order, duplicates, and misses; Python and Node
  `get-many`, Node `get`. See `docs/READS.md`; receipt at
  `labs/data/get_many_receipt.json`.
- T55: `MyceliumDB` adds `backup`, `restore`, `import_portable`, and `verify`.
  `python -m mycelium` and the `mycelium` console script expose init/put/
  put-many/get/delete/search/stats/export/import/backup/restore/verify with
  `--json` and exit codes 0/2/3/4/5. The Node CLI
  `integrations/vant/bin/mycelium-db.js` adds read-only inspect/search/verify/
  inspect-shards. `python -m experiments.db_vslice` regenerates
  `labs/data/db_vslice_report.json`; the receipt crosses create, write, read,
  query, delete, export/import, backup/restore, and both CLIs. Contract remains
  one local writer, context-managed close, WAL replay; no SQL or distributed
  transactions.
- T54: `mycelium/store/succession.py` defines generations, migration, evidence,
  and a least-volatile policy. `python -m experiments.succession_proof` proves
  exact -> D4 -> E8 -> chained -> 4 shards -> portable, rollback, mutation, and
  tamper rejection; report at `labs/data/succession_report.json`. The verifier
  reads actual on-disk metadata, so a wrong codec/bits/shard label fails.
- T44f: `web/public/task-manifest.json` is versioned and content-addressed
  (`manifest_sha256`); local `--disabled` and edge `LANE_GRID_ENABLED=false`
  stop writes with `503`. Production receipt store is live; the T44h production
  kill-switch drill passes.
- T42/T52: evidence gates are clear and C1 supplies the MyceliumDB store. The
  maintainer recorded a single-authority decision to keep 6+5 on 2026-12-16;
  `binding` is true for that decision and `community_vote` is false. Roster
  collection is open at `/community` with 0 of 4 seats confirmed; ballots stay
  closed until four real people fill the seats. Issue #119 remains the future
  four-seat path. The packet validator checks roster-role match, roster
  recusal, tally counts against the recorded votes, and sign-off shape;
  `signoff` and `community-decide` close the community tally path.
- T50/T51: read-only shared readers use a read-only sidecar lock and never
  repair a torn WAL; Vant rejects mixed-lane portable shards. T52: decision
  packet is decided by maintainer; default remains 6+5.
- [Coreforge](https://github.com/dhaupin/coreforge) is pinned at 1.9.0
  (T274-OPS-CWJ1A, verified at T279-SITE-M6YYP). It is the React site shell and
  Jekyll docs rig; it explicitly has no server layer. 1.9.0 carries the
  `release.tagTrigger` and `release.environments` knobs, so
  `coreforge publish declare --check` reproduces `publish.yml` byte for byte;
  `check`, `sync:check`, `build`, and `doctor` (40 gates, 0 failures) are green
  on the pin. `update:check` still lists six site-owned seams it would seed
  (`why`/`what`/`how` pages); they are not adopted. The cutover is live (T150):
  the public site and `docs.creadev.org/mycelium` both serve the new build. See
  [DEPLOY.md](./DEPLOY.md).

- S0/S1: `docs/BENCHMARK.md` is the scale contract; `experiments/corpora.json`
  carries corpus hashes and licenses; `experiments/scale_contract.py validate`
  gates every result; `experiments/scale_run.py` measures exact recall and
  latency. SIFT1M (ann-benchmarks HDF5,
  `dd6f0a6e...ca5984`) flat measured 0.998 recall@10, p50 336.9 ms, 2.9 QPS,
  RSS 4.87 GiB on 4 cores. Results live in `labs/data/`; report is
  `labs/reports/T72_SCALE.md`. Flat is a baseline, not a scale claim.
- Vant/sidecar: a pre-body 403 must close the connection; otherwise unread JSON
  corrupts the next keep-alive request. Collection health walks every store and
  names the damaged one. `mycelium-db doctor --collection NAME` reports dim,
  count, and available collections. The connector's maintenance surface is
  `healthAsync`, `verifyAsync`, `backupAsync`, `flushAsync`, and `close`.
- T91: `MYCD3` journals merge across git branches with `scripts/merge-myc-delta.sh`
  and the `.gitattributes` rule in `docs/GIT_DELTA.md`. Replay is last-write-wins;
  Python `stats()["delta"]` and `verify()["snapshot"]`, and Node
  `delta_duplicates`/`delta_duplicate_records`, report repeated keys.
- T92: the writable Vant snapshot connector appends `MYCD3` deltas instead of
  rewriting `MYCS3`. `compact` defaults to `never`; `connector.compact()` is the
  explicit rewrite. Node replay matches Python for repeated keys.
- T93: lane vetting must read the artifact. `db.stats()["scanned"]` is
  `"vectors"` for an open writable DB and `"codes"` after `open_portable()`;
  `search(..., source="codes")` gives the artifact read without exporting.
- T94: portable shard manifests carry `lane`/`space`, and Python and Node reject
  a shard whose lane hash or space disagrees with the top manifest or another
  shard. Missing fields are unrecorded, so old manifests stay readable.
- T95: fit lifecycle is explicit. `db.refit()` (or `store.refit()`) refits,
  re-encodes every code, increments `fit_generation`, and saves atomically.
  `fit_policy` on the store/db is `warn` (default), `refit`, `error`, or
  `ignore`; it is checked before `put`/`put_many`/`write_batch` encodes, so
  `refit` prevents clipping instead of repairing it. A refit after reopen only
  has decoded vectors and records `fit_basis="decoded"`; pass `vectors=` to
  refit from originals. `MYCS3` and the native compact meta carry
  `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, and
  `reconstruction`. Tests: `tests/test_fit_lifecycle.py`.
- T96: `MYCS4` is the section-directory container. `export_portable(format="mycs4")`
  writes header + directory + manifest/record_index/key_blob/payload_blob/codes
  sections with CRC-32; `content_hash` uses 17-digit canonical numbers so
  Python and Node agree. Python `mycelium/portable4.py` exposes `RangeSource`,
  `read_record`, and `parse_snapshot`; Node exposes `parseMycs4` and
  `readMycs4Record`. `MYCS3` remains the default writer. Tests:
  `tests/test_portable4.py`, `tests/portable4_node.test.mjs`.
- T97: SQL L1 writes live in `mycelium_ext/adapters/sql/parser.py` and
  `mycelium_ext/adapters/sql/executor.py`. `INSERT` rejects duplicate keys, `UPDATE` rejects
  primary-key changes, values are coerced to catalog types, and pgwire returns
  standard command tags. `python -m mycelium_ext.connectors.sql` is writable by default;
  `--read-only` opts out. Tests: `tests/test_sql_engine.py`,
  `tests/test_sql_pgwire.py`.
- T98: Query budgets live in `mycelium/search_budget.py` and
  `MyceliumDB.search_with_budget()`. The result pairs matches with a
  `SearchExplain`; explicit budgets are requests, flat scans cannot honor
  candidate caps, and approximate recall is `None`. CLI: `search --budget
  JSON --source vectors|codes`. Docs: `docs/BUDGET.md`; tests:
  `tests/test_search_budget.py`.
- T99: `mycelium/lane_catalog.py` is the local lane catalog. It stores
  `private/<lane_id>/lane.json` and `public/<lane_id>/lane.json`, reads private
  first, verifies stored spec hashes, and releases by writing the public spec
  then removing the private directory. CLI: `lane-add`, `lane-list`,
  `lane-show`, `lane-release`. Docs: `docs/LANES.md`; tests:
  `tests/test_lane_catalog.py`.
- T100: `mycelium/remote.py` is the bounded HTTP/R2 reader for MYCS4.
  `HttpRangeSource` discovers size with HEAD, sends `Range` and `If-Match`,
  rejects ignored ranges/short reads/ETag changes, and `RemoteSnapshot` caches
  the header/manifest and fetches one record's index/key/payload/code ranges.
  CLI: `remote-info`, `remote-record`. Docs: `docs/REMOTE.md`; tests:
  `tests/test_remote_snapshot.py`.
- T101: `mycelium_ext/adapters/sql/planner.py` is the SQL planner. `build_select_plan()` chooses
  `vector_search` for one L2 `<->` order with a limit, otherwise `scan`;
  `to_json_filter()` translates supported SQL predicates for payload-index
  pushdown. `Engine` executes `EXPLAIN`/`EXPLAIN ANALYZE` as a JSON `QUERY
  PLAN` row and accepts `SearchBudget`. Docs: `docs/SQL.md`; tests:
  `tests/test_sql_planner.py`.
- T102: `integrations/vant/lib/mycelium-range.js` is the browser/Node MYCS4
  range reader. `HttpRangeSource` uses `fetch` and `If-Match`; `RemoteMycs4`
  caches the header/directory/manifest and fetches one record's ranges. No Node
  `Buffer` in the parse path. Docs: `docs/REMOTE.md`; tests:
  `tests/mycelium_range_node.test.mjs`.
- T103: `mycelium/branches.py` is the local branch store. Branches are
  immutable `snapshot.myc` copies plus `branch.json` under
  `<db>.branches/branches/<name>/`, with parent lineage and `HEAD`. Checkout
  uses `MyceliumDB.restore` into a new path. Python: `db.branch()`,
  `db.branch_store()`; CLI: `branch`, `branches`, `branch-log`,
  `branch-checkout`, `branch-delete`, `branch-gc`. Docs: `docs/BRANCHES.md`;
  tests: `tests/test_branches.py`.
- T104: `mycelium/lane_select.py` chooses a measured Pareto lane.
  `LaneSelector.from_default()` reads `labs/data/lane_real_report.json`; filters
  are dimension, `max_bytes`, `min_recall`, `max_mse`, and `kernel`;
  preferences are `bytes`, `recall`, `mse`, `balanced`, `latency`. The index is
  advisory (`flat`, `d4pq`, `e8pq`, `ivf`, `e8ivf`). CLI: `lane-recommend`.
  Docs: `docs/LANES.md`; tests: `tests/test_lane_select.py`.
- T105: `mycelium/vector_shard.py` is vector-aware sharding.
  `train_vector_shards()` fits deterministic k-means centroids;
  `VectorShardSpec.route(vector, nprobe)` returns nearest shards;
  `search_vector_shards()` fans out and merges top-k; `VectorShardedDB` is a
  local vector-partitioned database with a checksummed manifest and rebuilt key
  directory. Key-hash `ShardedDB` is unchanged. CLI: `vector-shard-train`,
  `vector-shard-route`. Docs: `docs/VECTOR_SHARDS.md`; tests:
  `tests/test_vector_shard.py`.
- T106: `mycelium_ext/connectors/http_api_server.py` is the stage-2 JSON API. `HttpApiServer`
  wraps one `MyceliumDB` and `Engine`; endpoints are `/health`, `/v1/tables`,
  `/v1/query`, `/v1/collections/{name}/search`, and record CRUD/pagination.
  Optional bearer token, CORS, read-only rejection. CLI: `serve-http`. Docs:
  `docs/HTTP_API.md`; tests: `tests/test_http_api.py`.
- T107: `BranchStore.diff()` and `BranchStore.merge()` in
  `mycelium/branches.py`. Merge is three-way over whole records; conflicts
  raise `MergeConflict` unless `strategy=left|right`. The merge manifest has
  `parent`, `parents`, `merged_from`, `strategy`, and conflict keys. CLI:
  `branch-diff`, `branch-merge`. Docs: `docs/BRANCHES.md`; tests:
  `tests/test_branches.py`.
- T108: `mycelium/replication.py` is one-way local replication.
  `compare(source, target)` returns a `ReplicationDiff`; `replicate()` applies
  puts/deletes through bounded `write_batch` frames. Supports `delete_missing`,
  `dry_run`, and `batch_size`; rejects dimension/path mismatches. CLI:
  `replicate`. Docs: `docs/REPLICATION.md`; tests:
  `tests/test_replication.py`.
- T109: `mycelium/transactions.py` provides `Transaction` and
  `MyceliumDB.transaction()`. Staged puts/deletes are visible to
  `Transaction.get()` only; `commit()` calls `write_batch` once, and
  `rollback()` discards. Context managers commit or roll back. Docs:
  `docs/TRANSACTIONS.md`; tests: `tests/test_transactions.py`.
- T110: `mycelium/backup.py` is `BackupStore` for named checksummed
  snapshots. `create()` flushes, copies, and writes a manifest; `verify()`
  recomputes SHA-256; `restore()` validates before touching the target;
  `prune()` keeps recent entries. CLI uses `backup-snapshot` (not the older
  single-file `backup` command). Docs: `docs/BACKUPS.md`; tests:
  `tests/test_backup.py`.
- T111: `POST /v1/collections/{name}/transaction` in `http_api.py`
  applies a bounded put/delete list through one `write_batch` frame. It
  validates all operations before writing and rejects read-only writes.
  Tests: `tests/test_http_api.py`; docs: `docs/HTTP_API.md`.
- T112: `mycelium/changefeed.py` provides opt-in `ChangeFeed` JSONL
  audit/tail logs. `MyceliumDB.open(change_log=True|path)` hooks public
  put/delete/batch paths; reads use exclusive `seq > after` cursors. CLI
  `changes`; env `MYCELIUM_CHANGE_LOG` enables writes from CLI commands. Docs:
  `docs/CHANGEFEED.md`; tests: `tests/test_changefeed.py`.
- T113: `HttpApiServer(api_keys={token: "read"|"write"|"admin"})`
  adds scoped bearer auth; `_writable()` rejects read-only scopes with 42501.
  `--token` remains admin. CLI `serve-http --api-key TOKEN:SCOPE` is
  repeatable. Docs: `docs/HTTP_API.md`; tests: `tests/test_http_api.py`.
- T114: HTTP `GET /v1/collections/{name}/stats` returns `db.stats()`;
  `GET /v1/metrics` returns Prometheus text gauges. Tests:
  `tests/test_http_api.py`; docs: `docs/HTTP_API.md`.
- T115: `HttpReplicationTarget` in `mycelium/replication.py` targets the JSON
  HTTP API transaction endpoint; `replicate()` applies ops in key order,
  supports `start_after`/`next_after`, and guards expected count/fit. CLI
  `replicate --target-url` with a token file or env var. Docs:
  `docs/REPLICATION.md`; tests: `tests/test_replication.py`.
- T116: `ChangeFeed` rotates into `<feed>.NNNNNN` checksummed segments with an
  atomic manifest, durable per-consumer checkpoints, `verify`, manifest rebuild
  after a crash, and `prune`. CLI `changes` exposes checkpoint/follow/verify/
  prune. Docs: `docs/CHANGEFEED.md`; tests: `tests/test_changefeed.py`.
- T117: `MYCS4` manifests carry an optional `codec_descriptor`
  `{id, version, params, digest}`. `MYCS3` stays frozen; legacy `MYCS4` files
  read through the string `codec`. Python `codec_descriptor()` /
  `validate_codec_descriptor()` and Node `validateCodecDescriptor()` /
  `normalizeCodecId()` reject unknown ids, bad versions, digest mismatches, and
  manifest disagreements. Tests: `tests/test_codec_contract.py`,
  `tests/test_portable4.py`, `tests/portable4_node.test.mjs`.
- T118: format readers raise `ValueError` for malformed `MYCS3`/`MYCS4`/
  `MYCD3`; manifests validate ranges, unique keys, and code width; zlib errors
  are normalized. HTTP rejects bad `Content-Length`, oversized bodies, limits
  above 1000, and unknown boolean query values. Negative corpus and seeded fuzz:
  `tests/test_format_hardening.py`; report: `labs/reports/T118_HARDENING.md`.
- T239: MySQL `JSON_TABLE(expr, path COLUMNS (...))` with typed `PATH`
  columns, `FOR ORDINALITY`, `EXISTS PATH`, recursive `NESTED [PATH] ...
  COLUMNS`, and `NULL`/`ERROR`/`DEFAULT` actions for `ON EMPTY` and
  `ON ERROR`. JSON paths support `$`, `$.key`, `$[n]`, `$[*]`, and
  combinations such as `$.items[*]`. A joined `JSON_TABLE` is implicitly
  lateral; PostgreSQL and SQLite reject it. Results cap at 1,000,000 rows.
  MySQL corpus is 87/87. Tests: `tests/test_mysql_json_table.py`.
- T230: SQL dialect completion. `INSERT ... SELECT` (CTEs, set ops, conflict
  clauses, `RETURNING`), `UNION`/`UNION ALL`/`INTERSECT`/`EXCEPT` with a final
  `ORDER BY`/`LIMIT`/`OFFSET`, `WITH RECURSIVE` (1,000 iterations / 100,000
  rows), and read-only views work in PostgreSQL, MySQL, and SQLite.
  `information_schema.tables` reports views as `VIEW`. Corpora: PostgreSQL
  87/87, MySQL 87/87, SQLite 55/55. Tests: `tests/test_sql_insert_select.py`,
  `tests/test_sql_set_ops.py`, `tests/test_sql_recursive_cte.py`.
- CI: `test.yml` groups push runs by commit and cancels superseded PR runs.
  A promotion pushes the same commit to `staging` and `main`; without the
  group the macOS wheel job queued twice. A single macOS job can still queue
  on GitHub runner capacity; that is not a tree failure.
- SQ13-SQ16: SQLite `journal_mode`, `synchronous`, and `foreign_keys` are
  functional. `synchronous` maps to `store.fsync` (`NORMAL` is conservative;
  `OFF` needs `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`). `journal_mode=wal` keeps the
  WAL; `delete`/`memory`/`off` remove it, `truncate`/`persist` leave a zero-byte
  marker; other modes snapshot-on-write. `foreign_keys` parses `REFERENCES`
  and `FOREIGN KEY`, enforces single-column `NO ACTION`/`RESTRICT`/`CASCADE`/
  `SET NULL`/`SET DEFAULT` (`NULL`), and exposes `foreign_key_list`/
  `foreign_key_check`. Schema v2 stores multiple tables with `<name>\x1f` key
  prefixes; `documents` keeps `""`; vectorless tables are allowed. Composite,
  deferred, non-primary-key targets, `ON UPDATE`, and writable attached
  databases are not implemented. Contract: `labs/PRD_SQLITE_PRAGMAS.md`;
  evidence: `labs/reports/SQ13_PRAGMA_SEMANTICS.md`; ADR-61.
- AC12: extension contracts are explicit. `mycelium_ext/adapters/base.py`,
  `mycelium_ext/connectors/base.py`, and `mycelium_ext/srv/contract.py` validate
  namespaced ids, family prefixes, versions, JSON-safe manifests, ports,
  bindings, and typed srv args/results. `schemas/adapter.schema.json`,
  `schemas/connector.schema.json`, and `schemas/srv.schema.json` are the
  machine-readable manifests; `scripts/check_extensions.py` gates the built-ins
  in CI. Guides: `docs/EXTENSIONS.md`, `docs/ADAPTERS.md`,
  `docs/connector-contract.md`, `docs/SRV.md`. Tests:
  `tests/test_extension_contracts.py`.
- AC13: the core and extension packages are separate. `mycelium/` owns the DB,
  store, codecs, and engine; `mycelium_ext/` owns `adapters/`, `connectors/`,
  `srv/`, `validation.py`, `connectors/http_api_server.py`, and
  `connectors/http_replicas.py`. `import mycelium` never imports
  `mycelium_ext`; `mycelium.adapters`, `mycelium.connectors`, and
  `mycelium.srv` do not exist. `mycelium serve-http` remains a core command and
  imports the extension classes lazily. Boundary tests:
  `tests/test_sql_layout.py`. The SQL runner is
  `python -m mycelium_ext.connectors.sql`.
- T195: `SqlAdapter` owns SQL dialect behavior. Concrete `MySQLAdapter` and
  `SQLiteAdapter` subclasses provide named-parameter prefixes, grammar gates,
  rowid and `sqlite_master`, coercion, comparison/IN/BETWEEN, system variables,
  SHOW surfaces, and version text. `parser.py`, `planner.py`, and `executor.py`
  call those methods; `dialect.name` remains only in error text. SQLite affinity
  comparison lives in `sqlite/affinity.py`; MySQL variables live in `mysql.py`.
  Tests: `tests/test_sql_dialects.py`. SQL corpora: 83/83, 21/21, 50/50; D1 11/11.
- T196: the adapter object must reach the parser, not only the executor.
  `Engine.execute`/`describe` and the pgwire, MySQL, D1, and HTTP query doors
  now pass `engine.adapter` to `parse`/`split_statements`. A custom
  `SqlAdapter` hook is therefore honored end to end. Planner helpers keep the
  `dialect=` keyword and resolve a name, `Dialect`, or adapter. Tests:
  `test_engine_uses_adapter_grammar_hooks`,
  `test_planner_keeps_the_dialect_keyword`.
- T197: C8 closes the SQL dialect completion pass. PostgreSQL adds
  `ON CONFLICT`, `ILIKE`, `DISTINCT ON`, JSON1 operators, window functions,
  aggregate `FILTER`, `CREATE TABLE`, `DROP TABLE`,
  `CREATE INDEX ... USING mycelium`, `ALTER TABLE ADD COLUMN`, and `TRUNCATE`.
  MySQL adds `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, `INSERT IGNORE`,
  `AUTO_INCREMENT`, DDL, JSON1, and windows. SQLite adds JSON1 `->`/`->>`,
  `WITHOUT ROWID`, `AUTOINCREMENT`, windows, savepoints, `CREATE INDEX`,
  `ALTER TABLE ADD COLUMN`, and the documented `PRAGMA` set. DDL is shared and
  write-gated; integer primary keys auto-generate when declared. Corpora pass
  PostgreSQL 83/83, MySQL 21/21, SQLite 50/50; the SQLite plan now carries
  0 planned features, 16 implemented features, and 5 non-goals. Tests:
  `tests/test_sql_completion.py`, `tests/test_sqlite_pragmas.py`,
  `tests/test_sqlite_foreign_keys.py`;
  docs: `docs/SQL.md`, `labs/PRD_COMPATIBILITY.md`, `labs/PRD_SQLITE.md`.
- T199: SQ8 adds read-only SQLite views. `CREATE VIEW [IF NOT EXISTS] name
  [(column, ...)] AS SELECT ...` and `DROP VIEW [IF EXISTS]` are SQLite-only,
  persist in `<database>.schema.json`, appear in `sqlite_master` as `type =
  view`, support nested views and column aliases, and fail closed on cycles.
  D1 accepts view DDL as a single statement and rejects it in a batch. Tests:
  `tests/test_sqlite_views.py`; report: `labs/reports/SQ8_SQLITE_VIEWS.md`.
- T200: SQ9 adds single-statement SQLite triggers. `CREATE TRIGGER [IF NOT
  EXISTS] name [BEFORE|AFTER] {INSERT|UPDATE|DELETE} ON table [FOR EACH ROW]
  [WHEN ...] BEGIN <one DML or SELECT>; END` supports `NEW`/`OLD`, persists in
  `<database>.schema.json`, appears in `sqlite_master` as `type = trigger`, and
  does not recursively invoke itself. `DROP TRIGGER [IF EXISTS]` removes it.
  D1 accepts trigger DDL as a single statement and rejects it in a batch.
  Tests: `tests/test_sqlite_triggers.py`; report:
  `labs/reports/SQ9_SQLITE_TRIGGERS.md`.
- T201: SQ10 adds `sql.embedded`, an in-process SQLite-dialect connector.
  `get_connector("embedded").connect(path, dim=...)` opens a `MyceliumDB`,
  builds `Catalog` and `Engine`, and returns a session with `execute`, `query`,
  `begin`, `commit`, `rollback`, `transaction()`, and context-managed close.
  `sqlite` aliases `sql.embedded`; `d1` remains the HTTP connector. The
  connector has no server, no SQLite file format, and keeps the one-writer lock
  and read-only mode. Tests: `tests/test_sql_embedded.py`; report:
  `labs/reports/SQ10_SQL_EMBEDDED.md`.
- T202: SQ11 adds `ATTACH DATABASE` over another Mycelium snapshot.
  `ATTACH DATABASE '<path>' AS <schema>` opens a `MyceliumDB`, builds an
  attached `Catalog`, and registers schema-qualified tables; `DETACH
  DATABASE <schema>` closes it. Schema-qualified `SELECT`, joins,
  `other.sqlite_master`, `PRAGMA table_info(other.table)`, and `PRAGMA
  database_list` work. At T202 the attached handle was read-only and writes or
  DDL failed with `0A000`; SQ19 adds writable attached DML and DDL.
  `.sqlite`/`.sqlite3` paths, the primary path, reserved or duplicate schema
  names, missing/invalid snapshots, and `ATTACH` inside a transaction fail
  closed. D1 and the stateless HTTP query endpoint reject `ATTACH`; embedded
  sessions close attached handles. The SQLite corpus gains
  `attach-database`, and corpus steps may use `{extra:<name>}` for an
  `extra_tables` path. Tests: `tests/test_sqlite_attach.py`,
  `tests/test_sqlite_http.py`, `tests/test_http_api.py`; report:
  `labs/reports/SQ11_ATTACH_DATABASE.md`.
- T203: SQ12 adds durable documented `PRAGMA` setters. `PRAGMA user_version`,
  `application_id`, `journal_mode`, `synchronous`, and `foreign_keys` accept
  assignments, validate their values, and persist in `<database>.pragma.json`
  across a reopen. `journal_mode` returns the new mode as a row; the other
  setters return no rows. Read-only stores (`25006`), transactions (`0A000`),
  attached schemas (`0A000`), and unknown or catalog-only PRAGMAs (`0A000`)
  fail closed. D1 and the HTTP query endpoint treat a setter as a write.
  `journal_mode`, `synchronous`, and `foreign_keys` are compatibility metadata;
  Mycelium storage remains its own WAL/snapshot path and foreign keys are not
  enforced. Tests: `tests/test_sqlite_pragmas.py`, `tests/test_sqlite_http.py`,
  `tests/test_http_api.py`, `tests/test_sql_embedded.py`; report:
  `labs/reports/SQ12_PRAGMA_SETTERS.md`.
- T121: the 1M crash was two indexes in one process, not disk. `scale_run`
  deletes the build DB and runs `gc.collect()` before `--reopen`; the observed
  RSS drops from 10.4 GB to 2.68 GB. IVF decodes in bounded chunks, gathers
  candidates only, and uses `int32` E8 codes / `float32` decoded chunks; the
  build matrix is handed over without a second copy. SIFT1M 1M `e8ivf`
  `nprobe=8`: recall 0.99799, p50 87.87 ms, p99 146.04 ms, 9.98 QPS, 10.4 GB
  peak RSS, 105.6 s reopen. `--max-rss-mb` aborts cleanly. Report:
  `labs/reports/T121_MEMORY.md`.
- ADR-55: `MYCS4` v1 is frozen. Header bytes 40-63 are a validated zero field
  in Python and Node; section CRC-32 is per section, not per record; `MYCS3`
  stays frozen; IVF list locality is not persisted in v1. E8 IVF codes are
  `int32`; D4 codes stay `int64`. `labs/DECISIONS.md`, `docs/FORMAT.md`.
- S3 slice: 200k SIFT1M, 4 key-hash shards, `e8ivf` `nprobe=8`: recall 1.0000,
  p50 17.32 ms, 58.91 QPS, 2.12 GB RSS. Bytes/query equals the full 36.9 MB
  snapshot: key-hash fanout reads every shard and `MYCS3` packs keys/payloads
  into the manifest. Vector routing + MYCS4 shard export are the next step.
  Report: `labs/reports/S3_SHARDS.md`.
- S5: the soak runner samples RSS, emits window summaries, and stops at
  `--max-rss-mb`. 60 s slice: 546 cycles, 41,770 operations, `verify()` true,
  RSS 46.4 -> 77.6 MB. MYCS4 fuzz is 200/200 rejected.
- S5b: the soak checkpoints and resumes. `--soak-dir` persists `soak.npz`,
  `soak-state.json`, and `soak-latencies.npy`; `--resume` continues the
  cumulative clock; `--segment-seconds` stops a CI segment cleanly;
  `--retain-cycles N` bounds the key space (15 net keys per cycle). A killed
  segment is recorded as `unclean`; a repaired WAL is recorded in
  `wal_repairs` and acknowledged. 24 h run:
  `python -m experiments.reliability --soak-only --soak-dir /tmp/soak
  --soak-seconds 86400 --rss-interval 30 --window-seconds 3600
  --max-rss-mb 512 --retain-cycles 100 --checkpoint-interval 60
  --out labs/data/s5_soak_24h.json`. Run it on a durable host that stays up;
  the 24-hour soak is small. The 16-24 GB host size belongs to the separate
  10M gate. Or use the T227 chained GitHub-hosted workflow below. A single
  GitHub-hosted job caps at 6 h; self-hosted caps at 5 days. Runbook:
  `docs/SOAK.md`.
- Range receipt: `python -m experiments.range_read_receipt --count 2000` reads
  2,022 of 128,856 bytes (1.57%) in 8 requests. `docs/REMOTE.md`.
- S2: `experiments/baselines_services.py` adds pgvector IVFFlat/HNSW and
  Qdrant HNSW on the same SIFT1M split as FAISS. Qdrant reaches 0.9668 recall
  at 1.14 ms p50 / 880 QPS; pgvector 0.973-0.975 at 4.53-5.39 ms; FAISS HNSW
  0.975 at 0.22 ms. Mycelium E8-IVF is 156 ms. `labs/reports/S2_BASELINES.md`,
  `/scale`, and `labs/data/s2_baselines.json` carry the table. pgvector HNSW
  needs `--shm-size=4g`. S2 is done.
- S5: `experiments/reliability.py` is the bounded slice. 17 scenarios
  (including shared readers and writer-blocks-reader), 600 fuzz cases, and a
  60 s soak passed with 0 errors; report is `labs/reports/S5_RELIABILITY.md`,
  raw `labs/data/s5_reliability.json`. T228 completed the 24 h soak (run
  `49800274737`, 0 errors, `verify_ok=true`); power-loss, disk-full on the WAL
  device, and concurrent readers across hosts remain out of scope.
  A bit-flipped compressed `.npz` leaked `zlib.error`; `_open_snapshot` now
  wraps it as `ValueError` (T60). The old fuzz run opened 181/200 mutated
  `MYCW1` WALs with at least one record; T126 adds per-frame CRC-32 in
  `MYCW2`, so new and upgraded logs reject a mutated body.
- Query path: compact snapshots persist `idx_*` arrays, and `load()` reuses
  them. `MyceliumDB.warm_index()` (or `warm_index=True`) builds and saves the
  index; `stats()["index_ready"]` reports it. CLI `warm-index`;
  `scale_run --warm-index --reopen` records `index_warm_s`, `reopen_s`, and
  `reopen_first_search_ms`. 100k x 64D E8-IVF pure Python: warm 20.5 s, reopen
  7.56 s, first search 3.97 ms, p50 3.63 ms. The SIFT1M warm run remains open;
  the prior attempt reached 9.0 GB RSS on a 15 GB host before the sandbox died,
  so cap and sample it rather than running it unbounded.

- T121/B5a/B8 (2026-12-12): `experiments/stream_scale.py` is the bounded-memory
  path for the 10M gate. It reads/generates fixed blocks, builds one shard at a
  time, computes exact truth in chunks, and writes a validated
  `mycelium-scale-run@1` receipt; `--max-rss-mb` writes a failure receipt. A
  20k SIFT subset, 4 shards, `e8ivf` `nprobe=8`, compact/warm: recall 0.9970,
  p50 1.75 ms, 568.4 QPS, 127.1 MB RSS, 5.0 MB snapshot. This is a smoke, not
  the 10M gate.
- `ShardedDB.export_portable(format="mycs4")` and
  `VectorShardedDB.export_portable(format="mycs4")` write per-shard MYCS4.
  `VectorShardedRemote` (Python and Node) opens headers/manifests only, routes
  to `nprobe` shards, reads each probed shard's code section once, and fetches
  keys/payloads only for local top-k. 2k x 64D, 4 shards, 100 queries: nprobe 1/2/4 reads
  18.1/36.1/71.9% of snapshot bytes at recall 0.396/0.672/0.996. Receipt:
  `labs/data/vector_fanout_receipt.json`; report: `labs/reports/S3_STREAM.md`.
- 10M synthetic native build (S3c): with the then-published native wheel, 8
  isolated key-hash shards, `flat`, compact: recall 0.9940, p50 1005 ms, 0.93 QPS, 4.6 GB
  peak RSS, 1.85 GB snapshot, 832.7 s of shard build time. A matched 20k run is
  22.7 s pure versus 1.4 s native. `--isolate-shards` was added because RSS
  accumulated to 8.6 GB in one process; each worker now peaks near 1.4 GB.
  `--resume` skips completed shards and removes a partial `.myc`/`.wal`/`.lock`.
  Report: `labs/reports/S3_10M_NATIVE.md`; receipt: `labs/data/stream_10m.json`.
- The true SIFT 10M probe is done (T211), and the 10M synthetic and SIFT 1M
  receipts exist. T228 completed the 24-hour soak. The measured 1M
  peak is 10.4 GB, so a phone is suitable only for the 60-second soak and small
  slices, not the gates. Use the native wheel for a practical 10M build.
- Tests after this batch: 888 Python, 246 Node; docs link check 144 files, 0
  missing.

- T122: `mycelium/snapshot_server.py` (`SnapshotServer`) and
  `python -m mycelium serve-snapshots` serve named `MYCS4` files read-only with
  `HEAD`, single `Range`, `ETag`/`If-Match`, `416`, and `read|write|admin`
  bearer scopes. `snapshot_acl` (`--snapshot-allow TOKEN=NAME,...`) restricts a
  non-admin token to named snapshots; an open server acts as admin.
  `HttpRangeSource`/`RemoteSnapshot.open` accept `token=`; `remote-info`/
  `remote-record` add `--token-file`/`--token-env` (default
  `MYCELIUM_REMOTE_TOKEN`); Node `HttpRangeSource`, `RemoteMycs4`, and
  `VectorShardedRemote` accept `token` and let an explicit header win. Tests:
  `tests/test_snapshot_server.py` and a Node bearer-token case. Docs:
  `docs/REMOTE.md`; report `labs/reports/T122_REMOTE_TOKENS.md`; receipt
  `python -m experiments.remote_token_receipt` writes
  `labs/data/remote_token_receipt.json` (2,022/128,856 bytes, 1.57%, 8
  requests; 401/403/200 auth checks).

- T123: query-path v1 adds `nearest_l2_f32` and `nearest_l2_subset_f32` to
  the PyO3 binding. The x86_64 kernel uses AVX2/FMA with a scalar fallback;
  Rayon parallelizes rows. `l2.nearest_subset` returns positions into `ids`, so
  `D4IVFPQIndex` scans only probed decoded chunks without gather/upcast and
  caches per-cell id arrays. `last_timing` and `query_breakdown_ms` expose
  scan/rerank/total. 1M SIFT1M `e8ivf` nprobe 8: recall 0.99849, p50 13.48 ms,
  p99 23.00 ms, 65.7 QPS, 9.62 GB peak (T121: 87.87 ms, 9.98 QPS). p50 target
  met. T132/T133 later closed the p99 gap; T164 confirms the current release at
  recall 0.998995, p50 5.60 ms, p99 6.65 ms, 4,815.7 MB peak. Reports:
  `labs/reports/T123_QUERY_FAST_PATH.md`,
  `labs/reports/T164_1M_P99.md`; receipts: `labs/data/t123_1m.json`,
  `labs/data/t164_1m_p99.json`.
- T164: 1M SIFT1M `e8ivf` nprobe 8 re-run under an 8 GiB cap: recall
  0.998995, p50 5.60 ms, p95 6.40 ms, p99 6.65 ms, 177.4 QPS, 4,815.7 MB peak
  RSS; shell guard peak 5.73 GB. The direct p99 20 ms gate is met. HTTP
  concurrency 4 at nprobe 8 is still p99 24.92 ms; T137's nprobe 4 setting is
  the measured service path. Compact reopen reranks decoded vectors and
  measured 0.9945 recall@10 on 1,000 queries, below the 0.995 lane floor; a
  100k control showed identical candidate lists, so this is the documented
  compact tradeoff. Report: `labs/reports/T164_1M_P99.md`; receipt:
  `labs/data/t164_1m_p99.json`.
- T165: streaming confirmations. 100k SIFT subset, 4 key-hash shards,
  `e8ivf`, nprobe 8, compact/warm: recall 0.9950, p50 2.39 ms, p99 3.92 ms,
  356.5 QPS, 318.3 MB peak RSS. 10M synthetic, 8 key-hash shards, `flat`,
  native: recall 0.9940, p50 1005.65 ms, p99 1098.04 ms, 0.92 QPS,
  3,971.9 MB peak RSS, 845.729 s build, 1,849,228,840 B snapshot, no failures.
  The 10M run used `--isolate-shards`, `--max-rss-mb 6000`, `--resume`, and an
  8 GB process-tree guard; the temporary shard tree was removed. Report:
  `labs/reports/T165_STREAM_030.md`; receipts:
  `labs/data/stream_100k_030.json`, `labs/data/stream_10m_030.json`.
- T166: the 1M read-only HTTP service now sets one native Rayon worker per
  request. `serve-http --native-threads 1` moved c4 p99 from 17.39 ms to
  14.15 ms and QPS from 340 to 401; `--nprobe`/`--candidates` override the
  stored IVF settings. `nlist=244, nprobe=12, candidates=150` measured recall
  0.9695, p99 13.42 ms, 504 QPS. The auto index profile now uses one list per
  4,096 vectors capped at 256 and probes about 9%; at 1M that is `nlist=244,
  nprobe=23`, recall 0.9890, p99 15.04 ms. Explicit indexes and existing
  snapshots keep their settings; `mycelium init` adds `--nlist`/`--nprobe`.
  Report: `labs/reports/T166_SERVICE_THREADS.md`; receipts:
  `labs/data/t166_*.json`.
- T124: the E8 parity repair now uses a stable sort in
  `PackedE8Codec._quantize_block`. When two clipped coordinates tie at the
  magnitude limit, Python, native, and Node all adjust the lower index. The
  soak shadow failure is gone; full `MYCELIUM_NATIVE=shadow` is 831 passed.
  Tests: `tests/test_native_bridge.py`, `tests/codec_golden.test.mjs`.
- T125: AArch64 gets a four-lane NEON f32 L2 kernel in
  `crates/mycelium-core/src/python.rs`; `l2_kernel()` selects NEON on aarch64,
  AVX2/FMA on x86_64, scalar elsewhere. `cargo check --target
  aarch64-unknown-linux-gnu --features python` is clean; ARM CI run
  `49024576161` passed the f32 parity tests and the aarch64 wheel. No aarch64
  latency claim yet. Report: `labs/reports/T125_AARCH64_NEON.md`.
- S3F: `experiments.stream_scale` labels a full 10M HDF5 `sift10m`, a subset
  `sift10m-subset`, and preflights train/test/neighbors shapes before a shard
  starts. Report: `labs/reports/S3F_CORPUS_LABEL.md`.
- S6: `experiments/cost_model.py` normalizes receipts to 1M vectors or queries;
  `experiments/scale_gate.py` and `.github/workflows/scale-gate.yml` fail on
  recall, latency, QPS, RSS, bytes, or build regressions. Docs:
  `docs/COST.md`; report: `labs/reports/S6_COST_MODEL.md`. PR #65 and #66 are
  merged on `staging`. S4a/S4b are in; next scale work is multi-process replicas,
  a larger host, or a smaller candidate budget.
- S4a: `HttpApiServer(max_concurrent=N)` and `serve-http --max-concurrent`
  cap in-flight requests; excess work gets `503`/`53300` with `Retry-After: 1`.
  `experiments/service_slo.py` records a 100k exact slice at ~46 QPS and a
  cap-2 overload drill (95/100 fast 503s). Docs: `docs/SERVICE.md`; report:
  `labs/reports/S4_SERVICE_SLO.md`. PR #67 is merged.
- S4b: read-only `HttpApiServer` instances now allow concurrent searches;
  writable instances keep the process lock. 1M SIFT1M, e8ivf nprobe 8, 1,000
  requests: concurrency 1/4/8 gives p99 21.15/98.13/193.48 ms and QPS
  69.02/68.93/67.78, with zero errors. The 20 ms p99 gate still fails; the
  native scan already saturates four cores, so more clients mostly add queueing.
  Report: `labs/reports/S4_QUERY_SLO.md`; receipt:
  `labs/data/s4_query_slo.json`. Tests: `tests/test_http_api.py`,
  `tests/test_query_slo.py`.
- S4c: `HttpReplicaCluster` and `serve-http --workers N` start read-only
  processes over one flushed snapshot with `SO_REUSEPORT`; a non-empty WAL is
  rejected. `--request-timeout` returns `408`/`57014` for a timed-out body.
  `/v1/metrics` adds per-process connection, in-flight, admission, error,
  duration, and response-status counters; `/health` reports `worker_id` and
  `request_timeout`. Replicas are POSIX-only. Tests:
  `tests/test_http_replicas.py`; docs: `docs/HTTP_API.md`, `docs/SERVICE.md`.
  Local 100k replica slice: 4 workers reach 402 QPS at concurrency 8 versus
  102 QPS for one read-only server, zero errors; report:
  `labs/reports/S4_REPLICAS.md`, receipt: `labs/data/s4_replicas.json`.
- S4e: `HttpReplicaCluster(preload=True)` opens and warms one read-only
  snapshot in the parent, then forks, so workers share arrays copy-on-write.
  `--no-preload` keeps the per-worker load path; `--warm-index` warms the parent
  before fork. Four 100k x 64D workers use 286.4 MB total PSS preloaded versus
  916.6 MB per-worker (68.8% saved); `experiments/replica_memory.py`, receipt
  `labs/data/s4_replica_memory.json`. Tests: `tests/test_http_replicas.py`.
- T126: WAL frames use `MYCW2` with a CRC-32 per frame. A checksum failure is a
  damaged tail: writable replay truncates at that frame and reports
  `reason: "checksum"`; later frames are not applied. Legacy `MYCW1` logs remain
  readable and are rewritten as `MYCW2` on the next append, so old records gain
  checksums without a manual migration. Tests: `tests/test_wal.py`; docs:
  `docs/FORMAT.md`, `docs/DB.md`; report: `labs/reports/T126_WAL_CHECKSUMS.md`.
- T127: the payload index persists in the snapshot as canonical postings plus
  a payload SHA-256. `MyceliumDB.build_payload_index()` and
  `python -m mycelium build-payload-index PATH` build and flush it; a valid
  state loads on open. `stats()["payload_index"]` reports the loaded index.
  Tests: `tests/test_payload_index.py`, `tests/test_cli.py`; report:
  `labs/reports/T127_PERSISTED_PAYLOAD_INDEX.md`.
- T128: a loaded payload index stays current through puts, updates, deletes,
  `write_batch`, and WAL replay. `PayloadIndex.add/replace/remove` update
  canonical postings and bisect-ordered entries without a full rebuild; writes
  stay lazy when no index is loaded. Duplicate ordered values are key-sorted so
  deletion is exact. Tests: `tests/test_payload_index.py`,
  `tests/test_filter_index_receipt.py`; report:
  `labs/reports/T128_INCREMENTAL_PAYLOAD_INDEX.md`.
- T129: snapshots write the payload index as a `MYPI` binary columnar state
  with varints, key indexes, and canonical value tags. `to_binary`/
  `from_binary` are the new path; legacy JSON states still load. The 10k
  receipt is 101,465 bytes versus 619,379 JSON bytes (83.62% smaller). Tests:
  `tests/test_payload_index.py`; report:
  `labs/reports/T129_PAYLOAD_INDEX_STATE.md`.
- T130: `integrations/vant/lib/payload-index.js` builds a Node payload index
  for search, scan, count, update-where, and delete-where. Candidate keys narrow
  `MyceliumSnapshot.search` rows; the compiled predicate still runs. Tests:
  `tests/payload_index_node.test.mjs`; report:
  `labs/reports/T130_NODE_PAYLOAD_INDEX.md`.
- T131: `MyceliumDB.scan_view()` captures keys, deep-copied payloads, and
  optional vectors for snapshot-isolated multi-page scans. `ScanView.page()`
  keeps the `scan` cursor rules. Live `scan()` remains non-isolated. Tests:
  `tests/test_scan.py`; report: `labs/reports/T131_SCAN_SNAPSHOT.md`.
- T132: `PackedE8IVFIndex` scans int8 candidate codes and releases the GIL
  around native scans, so concurrent searches overlap. `tests/test_native_bridge.py`,
  `tests/test_search_budget.py`; report: `labs/reports/T132_QUERY_FAST_PATH.md`.
- T133: native `quantize_i8_f32` computes per-dimension scales in parallel and
  writes int8 directly. On 1M x 128 it takes 0.256 s and adds 122.2 MB
  transient RSS versus NumPy's 0.323 s and 976.3 MB; q8 output is
  byte-identical. Cold reopen first search fell from 467 ms to 392 ms.
  SIFT1M `e8ivf` compact, nprobe 8, 200 queries: recall@10 0.9985, p50 5.14 ms,
  p99 9.23 ms, 179.2 QPS. Reports: `labs/reports/T133_NATIVE_QUANTIZE.md`,
  `labs/data/t133_q8.json`.
- T134/T135: SQL aggregates support `DISTINCT` arguments and `HAVING` select
  aliases; `SELECT DISTINCT` deduplicates projected rows before
  `LIMIT`/`OFFSET` and rejects vector ordering with `0A000`. Docs:
  `docs/SQL.md`; tests: `tests/test_sql_engine.py`.
- T136: after the q8 candidate view is built, the IVF index drops the decoded
  float32 code matrix and rebuilds it from stored codes on demand. Steady RSS
  on 1M x 128 falls by about 366 MiB. Report:
  `labs/reports/T136_DECODED_RELEASE.md`.
- T137: the IVF index reranks from the store's existing vector row list instead
  of a second exact float64 matrix. Combined with T136, steady RSS on the
  1M x 128 database is 2,316,744 KiB versus 3,691,568 KiB before, about 1.31 GiB
  saved; search stays about 6.6 ms at nprobe 8. Report:
  `labs/reports/T137_VECTOR_ROW_SHARING.md`.
- T138: new stores default to `index="auto"`. Below 50,000 vectors the index
  is exact `flat`; above, 8-aligned dimensions use `e8ivf`, 4-aligned use
  `ivf`, and other dimensions stay flat. The resolved index is persisted, so
  existing snapshots keep their stored index. E8/D4 batch encoding cuts a 1M
  SIFT index build from about 295 s to 54.8 s. The 1M SIFT auto profile gives
  0.971 recall@10, direct p50/p99 3.38/5.96 ms, HTTP concurrency 4 p99
  19.47 ms, and 2.26 GiB steady RSS; build peak is still 7.8 GiB. Report:
  `labs/reports/T138_AUTO_PROFILE.md`; receipt:
  `labs/data/t138_auto_profile.json`. T166 supersedes the 32-list auto setting
  for new large collections with a 256-list cap; T138 remains the historical
  first slice.
- T171: `experiments/search_perf.py` sweeps 71 fixed/adaptive E8-IVF plans with
  exact truth; `SearchCalibration` feeds `search_with_budget()`. The harness
  accepts `--index`, `--nlist`, `--cell-scale`, `--no-affine`,
  `--train-sample`, and `--index-seed`. Synthetic 100k and 1M data show a
  128-list knee, but SIFT1M (T166) keeps the 256-list-cap auto profile at
  `nlist=244, nprobe=23`; the branch does not change `kv.py`. Report:
  `labs/reports/T171_SEARCH_PERF.md`.
- T172: the calibration is usable from the operator surfaces. `mycelium search
  --calibration FILE` applies a measured plan to `--budget`; `serve-http
  --calibration FILE` loads one receipt for `/v1/collections/{name}/search`.
  `HttpApiServer`/`HttpReplicaCluster` validate index and dimension at startup
  and fail closed; `/health` reports `calibration: {index, dim, lane, rows}`.
  Without a recall target, `search_with_budget(calibration=...)` selects the
  lowest-latency measured fixed plan under the p99/byte limits. Report:
  `labs/reports/T172_CALIBRATION_SURFACE.md`; tests:
  `tests/test_search_calibration.py`, `tests/test_http_api.py`,
  `tests/test_cli.py`, `tests/test_http_replicas.py`.
- T173: the no-native top-k fallback uses `numpy.argpartition` plus a
  distance/index `lexsort` when `k < rows`, and a stable argsort when `k` covers
  the set. It keeps the native distance-then-index tie order. A 100k x 64
  top-10 microbenchmark measured 5.30-5.80 ms with argsort and 1.32-1.77 ms
  with the new path. Report: `labs/reports/T173_TOPK_FALLBACK.md`; tests:
  `tests/test_l2.py`.
- T174: WAL damage is visible to read-only readers, and a failed append rolls
  back. `read_records(repair=False, report=...)` reports `deferred: true` and
  `truncated_bytes: 0` without touching the file, so a read-only `verify()`
  fails closed instead of accepting the clean prefix. `append_records()`
  truncates a failed write/fsync back to its previous length, and `_replace()`
  removes its temporary file on failure. The bounded reliability runner has 14
  scenarios. Report: `labs/reports/T174_WAL_INTEGRITY.md`; tests:
  `tests/test_wal_integrity.py`.
- T175: the site rig is coreforge 1.5.1. The patch fixes the adopter
  paint-scheme gate to read `web/src/themes/active.css` instead of the
  shell-only `default.css`; no template surface changed. `package.json`,
  `package-lock.json`, and `.coreforge/stamp.json` carry 1.5.1. The shell
  `docs/cli.md` and `docs/theme.md` stay omitted; the first collides with the
  product `docs/CLI.md` and both describe coreforge. Report:
  `labs/reports/T175_COREFORGE_151.md`.
- T176: the site rig moved to coreforge 1.7.0. `check-lock` keeps the exact
  pins and their locks together; `update` refreshes a moved pin's lock in the
  same run. The docs lane pins freestruct 1.6.0 and the root audit pins
  poststruct 1.6.0. 1.7.0 moves the shell's own CLI reference to `shell-cli/`,
  so the product `/cli/` page is no longer a collision. `docs/shell-cli.md`
  and `docs/theme.md` are adopted under a Site rig docs section. Report:
  `labs/reports/T176_COREFORGE_170.md`.
- T215: the site rig moves to coreforge 1.8.1. The update adopts the active-nav
  fix in `docs/_layouts/default.html`, keeps this tree's four-scheme docs
  shape, and omits the five new shell docs pages (the generic `connectors.md`
  collides with the product `/connectors` permalink). `release.yml` no longer
  triggers on tags; `publish.yml` ports the 1.8.1 release-job fixes and the
  PyPI/crates proof steps install coreforge before calling it. No tag or
  publish. Report: `labs/reports/T215_COREFORGE_181.md`.
- T217: `publish.yml` added a verify-only recheck of every registry by
  downloading the GitHub Release artifacts and running
  `scripts/verify_release.py`; the dead tag-only `verify` job is removed from
  `release.yml`. Report: `labs/reports/T217_VERIFY_ONLY_ALL_REGISTRIES.md`. The
  rendered lane now runs `coreforge verify-release` for npm and the GitHub
  Release; the PyPI, native PyPI, and crates proofs belong to their publisher
  jobs, and `scripts/verify_release.py` is a manual cross-registry check.
- T218: `publish.yml` has a `mode: dry-run` dispatch that builds and checks
  npm, PyPI, native PyPI, and crates.io without publishing. It uploads workflow
  artifacts only and skips registry uploads, OIDC, the release job, and live
  verification. Coreforge issue #234 tracks upstream support. Report:
  `labs/reports/T218_DRY_RUN_LANE.md`.
- T219: `release.yml` drops the stale `dry_run` input, unused version output,
  and version read step; the Node CLI answers `--version`. `publish.yml`
  verifies the four registry artifacts before the coreforge ladders, splits the
  npm and GitHub Release ladders so both run, requires release success in
  verify, guards manual `mode: publish` against an untagged new version, and
  uses an unprotected `dry-run` environment. Docs and TASKS record the limits
  of `mode: verify-only` and the current dry-run artifact names.
- T220: schema migration is shared by PostgreSQL, MySQL, and SQLite. `DROP
  INDEX [IF EXISTS] [ON table]` removes a declared index and refuses
  `<table>_pkey`; `ALTER TABLE ... DROP [COLUMN] [IF EXISTS]` migrates payload
  rows and refuses the primary key, vector column, indexed columns,
  foreign-key columns, and columns referenced by a view or trigger. Rename
  table/column now has corpus coverage in all three dialects. At T220 corpora
  were PostgreSQL 84/84, MySQL 81/81, and SQLite 51/51 (151 steps); T230 later
  brings them to 87/87, 85/85, and 55/55. Tests:
  `tests/test_sql_migration.py`; report: `labs/reports/T220_SCHEMA_MIGRATION.md`.
- T221: the MySQL grammar corpus grows from 22 to 81 cases and 124 steps.
  It now covers filters, aggregates/`DISTINCT`, vector order, join variants,
  subqueries, CTEs, transactions/savepoints, `EXPLAIN`, JSON `->`/`->>`,
  `SHOW VARIABLES`/`COLUMNS`, `@@version_comment`, multi-row insert, windows,
  and DDL. `RETURNING`, `ILIKE`, and `ON CONFLICT` have explicit rejection
  cases. At T221 corpora were PostgreSQL 84/84, MySQL 81/81, and SQLite 51/51;
  current counts after T230 are 87/87, 85/85, and 55/55. Report:
  `labs/reports/T221_MYSQL_CORPUS.md`.
- T222: `HttpApiServer` serves the PostgREST-style read slice at
  `GET /rest/v1/{table}`. It builds a `SELECT` over the configured `Engine`
  and `Catalog`; no second parser or storage path. It supports `select`,
  `eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`like`/`ilike`, `in.(...)`,
  `is.null|true|false`, `not.`, `order`, `limit` (max 1000), and `offset`.
  Errors use `{code,details,hint,message}`; a missing table is 404 `42P01`.
  Writes, embedded resources, `or=`, counts, and Supabase Auth/RLS/Realtime/
  Storage remain deferred. Tests: `tests/test_postgrest.py`; docs:
  `docs/POSTGREST.md`; report: `labs/reports/T222_POSTGREST_READ.md`.
- T223: each implemented SQL dialect has an explicit
  `sql/corpus/<dialect>/unsupported.json` manifest. `experiments/sql_conformance.py`
  validates the manifests, runs 15 shared cases on PostgreSQL, MySQL, and
  SQLite, and records scan/vector `EXPLAIN` snapshots. All three pass 15/15;
  the receipt is `labs/data/sql_conformance.json`. Tests:
  `tests/test_sql_conformance.py`; report: `labs/reports/T223_SQL_CONFORMANCE.md`.
- T178: SQL transactions are real on pgwire. Each `PgConnection` forks a
  connection-local `Engine`; `BEGIN`/`START TRANSACTION`, `COMMIT`, `ROLLBACK`,
  `SAVEPOINT`, `RELEASE`, and `ROLLBACK TO SAVEPOINT` stage writes, and `COMMIT`
  applies one `write_batch` frame. `Transaction` now overlays `scan`,
  `search_with_budget`, `in`, and `len`, so SQL reads see staged rows; vector
  search inside a transaction scans exact staged vectors. `ReadyForQuery`
  reports `I`/`T`/`E`; an error aborts until rollback, and
  `ROLLBACK TO SAVEPOINT` recovers. The stateless HTTP `/v1/query` endpoint rejects
  transaction statements. Docs: `docs/SQL.md`, `docs/TRANSACTIONS.md`; tests:
  `tests/test_sql_engine.py`, `tests/test_sql_pgwire.py`,
  `tests/test_transactions.py`, `tests/test_http_api.py`; report:
  `labs/reports/T178_SQL_TRANSACTIONS.md`.
- T179: the PostgreSQL corpus is `sql/corpus/postgres/corpus.json` (36 cases at T179; now 84).
  Run `python -m experiments.sql_corpus`; it writes
  `labs/data/sql_corpus_receipt.json`. The dev extra includes `pg8000`, and
  `tests/test_pgwire_pg8000.py` certifies a real Python driver over pgwire.
  `Engine.execute` now marks a transaction failed on any statement error, so
  direct engine use and pgwire agree; `ROLLBACK TO SAVEPOINT` still recovers.
  Report: `labs/reports/T179_SQL_CORPUS.md`.
- T180: SQL reads support inner/left/right/full/cross/self and `USING` joins,
  derived tables, non-recursive `WITH` CTEs (including column aliases), and
  scalar/correlated/`IN`/`EXISTS` subqueries. `alias.*`, qualified columns,
  ambiguity errors (`42702`), and `EXPLAIN` nested-loop plans are covered. A
  catalog table may carry a read-only `db` for cross-collection joins; SQL
  writes stay on the primary collection. The corpus is now 59 cases with a
  `tenants` table. Nested-loop joins are capped at 1,000,000 estimated pairs
  (`54000`). Tests: `tests/test_sql_c4.py`; report:
  `labs/reports/T180_SQL_JOINS.md`.
- T181: `pg_catalog.pg_namespace`, `pg_class`, `pg_attribute`, `pg_type`, and
  `pg_tables` are compatibility views over the local `Catalog`. The public
  namespace OID is `2200`; table OIDs start at `16384` in table-name order.
  `pg_table_is_visible`, `pg_get_userbyid`, `format_type`,
  `has_table_privilege`, and `current_schemas` are supported. Shared type OIDs
  live in `mycelium_ext/adapters/sql/types.py`. The corpus is now 67 cases. Tests:
  `tests/test_sql_catalog.py`; report: `labs/reports/T181_SQL_CATALOG.md`.
- T182: every table exposes its implicit `<table>_pkey` primary-key index
  through `pg_index`, `pg_constraint`, and `pg_indexes`. Index OIDs start at
  `20000`, constraint OIDs at `21000`, and the index uses btree OID `403`.
  `pg_class` lists the index relation (`relkind = 'i'`), `pg_attribute` lists
  its key attribute, and `pg_tables.hasindexes`/`pg_class.relhasindex` are true.
  The corpus is now 71 cases. Tests: `tests/test_sql_catalog.py`,
  `tests/test_pgwire_pg8000.py`; report:
  `labs/reports/T182_SQL_INDEX_CATALOG.md`.
- T183: `INSERT`, `UPDATE`, and `DELETE` accept `RETURNING`, including `*`,
  `table.*`, expressions, and aliases. The result carries the write tag and the
  returned rows; an empty match keeps the columns with no rows. Returning
  expressions and duplicate keys are validated before writes, so an invalid
  returning column has no side effect. pgwire and HTTP expose the columns. The
  corpus is now 75 cases. Tests: `tests/test_sql_engine.py`,
  `tests/test_pgwire_pg8000.py`, `tests/test_http_api.py`; report:
  `labs/reports/T183_SQL_RETURNING.md`.
- T184: `mycelium_ext/adapters/sql/dialect.py` selects `postgres` or `mysql` grammar over the
  same engine. MySQL adds backtick/ANSI identifiers, `?` parameters, `#`
  comments, backslash escapes, `LIMIT offset, count`, `SHOW TABLES`, and
  `CONCAT`/`IFNULL`/`NULLIF`. `Engine(dialect=...)`,
  `python -m mycelium_ext.connectors.sql --dialect`, `serve-http --sql-dialect`, and the
  replica cluster thread it. This entry is grammar compatibility; the MySQL
  protocol door lands in T186. Corpus:
  `sql/corpus/mysql/corpus.json` (15 cases), receipt
  `labs/data/sql_corpus_mysql_receipt.json`. Tests:
  `tests/test_sql_dialects.py`, `tests/test_sql_corpus.py`,
  `tests/test_http_api.py`; report: `labs/reports/T184_SQL_DIALECTS.md`.
- T185: dialect capability contract. `Dialect` carries `returning`, a function
  allowlist, and `error_code()`. MySQL rejects `RETURNING` and PostgreSQL-only
  functions; PostgreSQL rejects MySQL-only functions. `VERSION()` is
  dialect-aware, and the parser accepts `SET NAMES` / `SET CHARACTER SET` /
  `SET SESSION|GLOBAL` startup probes. Tests: `tests/test_sql_dialects.py`.
- T186: first MySQL wire slice. `mycelium_ext/connectors/sql/mysql_wire_server.py` implements
  handshake v10, `mysql_native_password` trust auth, `COM_QUERY` text result
  sets, OK/ERR/EOF packets, `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`,
  `COM_RESET_CONNECTION`, `COM_SET_OPTION`, multi-statement status flags, and
  SQLSTATE-to-MySQL error numbers. `python -m mycelium_ext.connectors.sql --wire mysql`
  defaults to port 3306. `pymysql>=1.1` is in the dev extra. Tests:
  `tests/test_mysql_wire.py`, `tests/test_mysql_pymysql.py`; receipt:
  `labs/data/mysql_wire_receipt.json` (9/9); docs: `docs/SQL.md`; report:
  `labs/reports/T186_MYSQL_WIRE.md`.
- T187: MySQL wire hardening (C7b). `COM_STMT_PREPARE`/`EXECUTE`/`CLOSE`/`RESET`
  use typed integer, float, decimal, string, blob, bit, and null parameters and
  binary rows. `COM_FIELD_LIST`, `SHOW VARIABLES|COLUMNS|FIELDS|WARNINGS`,
  `@@variable`, `SET NAMES ... COLLATE ...`, and
  `information_schema.schemata` are live. TLS terminates at a proxy; the door
  does not advertise `CLIENT_SSL`. Cursors and long data fail with `1235`.
  `mysql-connector-python>=9.0` joins the dev extra. Tests:
  `tests/test_mysql_wire.py`, `tests/test_mysql_connector.py`,
  `tests/test_sql_dialects.py`; receipts: `labs/data/mysql_prepared_receipt.json`
  (6/6); docs: `docs/SQL.md`; report: `labs/reports/T187_MYSQL_HARDENING.md`;
  ADR-58.
- SQ0-SQ22: the SQLite dialect is registered, the 55-case corpus passes 55/55,
  D1 batches are atomic, read-only views are supported, single-statement
  triggers fire with `WHEN` and `NEW`/`OLD`, `sql.embedded` serves local SQL
  without HTTP, `ATTACH DATABASE` reads and writes another snapshot, durable `PRAGMA` setters
  persist in `<database>.pragma.json`, and SQ13-SQ16 make `journal_mode`,
  `synchronous`, and `foreign_keys` functional with multi-table storage. SQ20
  adds composite keys; SQ21 runs REPLACE parent actions; SQ22 adds real
  table/column rename and `PRAGMA recursive_triggers`. `SQLITE` enables
  `?`/`?NNN` and named parameters, block
  comments, `LIMIT offset, count` and `LIMIT -1`, `RETURNING`, ASCII
  case-insensitive `LIKE`, `CASE`, `typeof`, `sqlite_version`, `ifnull`,
  `INSERT OR REPLACE`/`IGNORE`, `ON CONFLICT DO NOTHING|UPDATE` with
  `excluded.*`, `CREATE TABLE [IF NOT EXISTS]` / `DROP TABLE [IF EXISTS]`,
  `sqlite_master`/`sqlite_schema`, `rowid`, `last_insert_rowid()`,
  `changes()`, `PRAGMA table_info|table_xinfo|index_list|database_list`,
  `EXPLAIN QUERY PLAN`, SQLite type affinity, JSON1 operators/functions,
  `WITHOUT ROWID`, `AUTOINCREMENT`, window functions, savepoints, and
  `CREATE INDEX`/`ALTER TABLE ADD COLUMN`/`ALTER TABLE ... RENAME`. A declared table needs one text or
  integer primary key and one vector column; `NOT NULL` is enforced and
  the schema persists in `<database>.schema.json`, including the original
  declared type. `rowid` is the primary key and is not part of `SELECT *`.
  The SQLite-only forms are rejected by PostgreSQL and MySQL. Receipts:
  `labs/data/sql_corpus_sqlite_receipt.json`,
  `labs/data/sqlite_corpus_plan.json`, `labs/data/sqlite_http_receipt.json`;
  tests: `tests/test_sqlite_corpus.py`, `tests/test_sqlite_dialect.py`,
  `tests/test_sqlite_ddl.py`, `tests/test_sqlite_sq3.py`,
  `tests/test_sqlite_affinity.py`, `tests/test_sqlite_http.py`,
  `tests/test_sql_completion.py`, `tests/test_sqlite_attach.py`; reports:
  `labs/reports/SQ1_SQLITE_SELECT.md`, `labs/reports/SQ2_SQLITE_DDL.md`,
  `labs/reports/SQ3_SQLITE_CATALOG.md`, `labs/reports/SQ4_SQLITE_HTTP.md`,
  `labs/reports/SQ5_SQLITE_AFFINITY.md`,
  `labs/reports/SQ11_ATTACH_DATABASE.md`,
  `labs/reports/SQ12_PRAGMA_SETTERS.md`.
- SQ4: `mycelium_ext/connectors/http_api_server.py` adds D1-style `POST /query` and `POST /execute`
  (plus `/d1/...` and `/v1/d1/...` aliases). They always use the SQLite
  grammar, return the D1 envelope `{success, errors, messages, result}` with
  per-page `results` and `meta`, and require write scope for writes. A JSON
  array body is a batch of up to 100 statements. SQ7 executes the batch in one
  transaction with rollback on failure; DDL is single-statement only.
  Transaction statements, `SHOW`, `SET`, `DISCARD`, and `EXPLAIN` are rejected.
  `meta.last_row_id` is the written text key. `python -m
  experiments.sqlite_http_receipt` passes 11/11.
- SQ5: `mycelium_ext/adapters/sql/sqlite/affinity.py` applies INTEGER, REAL, TEXT, BLOB, and
  NUMERIC affinity; non-numeric text stays text, and declared types survive a
  reopen. SQLite comparisons apply column affinity and order storage classes.
  Ordered range predicates fall back to an exact scan instead of a numeric
  payload-index pushdown. `EXPLAIN QUERY PLAN` returns `id`, `parent`,
  `notused`, and `detail`; `RETURNING` is covered for INSERT, UPDATE, and
  DELETE. PostgreSQL and MySQL keep strict coercion. SQ12 adds durable
  documented `PRAGMA` setters. SQ5 merged at `eec0610` (#100).
- Sequence: PostgreSQL, MySQL, and SQLite are all active. C7b, C8, and SQ0-SQ22
  are closed; no SQLite roadmap item is active.
- Visual regression: `eyestruct` 1.5.0 owns `labs/.eyes/`. The manifest captures
  `/`, `/install`, `/lanes`, `/lab`, `/bench`, and `/community` at 1280x800 and
  390x844 in dark and light. `web/index.html` accepts `?theme=dark|light` (and
  `?paint=<scheme>`) before first paint so the matrix can exercise real theme
  tokens; the community dynamic import needs Python's `.mjs` MIME, so
  `scripts/eyes.mjs` serves `web/dist` itself. `npm run eyes:check` walks and
  compares, `npm run eyes:update` copies changed candidates and appends one
  adopt wave, and `npm run eyes:gate` is the browserless ledger check. CI runs
  both in the `web` job and uploads candidates on failure. Docs:
  `docs/VISUAL.md`; candidates are gitignored.
- T188: `D4IVFPQIndex._scan_sorted` returns candidate ids as a NumPy array and
  `search` maps the whole array through `_decoded_order` in one vectorized
  operation. The rerank path and tie order are unchanged. Report:
  `labs/reports/T188_QUERY_HOTPATH.md`.
- T189: `D4IVFPQIndex.add(..., keep_vectors=False)` and `add_matrix` avoid
  retaining a second float32 copy when the caller already owns the row matrix.
  `MyceliumKV.flush()` writes `<snapshot>.tmp`, then atomically replaces the
  target; a failed replace removes the temporary file and leaves the prior
  snapshot intact. Report: `labs/reports/T189_BUILD_FLUSH.md`.
- T190: `VectorShardedDB.put_many()` groups by routed shard, writes one WAL
  frame per shard, keeps the last duplicate value, and deletes a moved key from
  its old shard. `open()` trusts the recorded shard assignment: compact
  snapshots store decoded vectors, and a decoded vector can cross a routing
  boundary; duplicate keys across shards still fail closed.
  `experiments/vector_stream_scale.py` builds vector shards from bounded blocks,
  exports MYCS4, and emits a `mycelium-scale-run@1` receipt. A 1M clustered,
  64D, 8-shard, `nprobe=1` run builds in 87 s at 2.57 GB peak RSS, writes
  118.9 MB, recalls 1.000 while writable and 0.949 after compact reopen, and
  reads 20.4 MB (17.1%) on the first range query. A `--no-compact` control
  keeps exact rows and reopens at recall 1.000 with a 322 MB local store.
  Report: `labs/reports/T190_VECTOR_STREAM.md`; receipt:
  `labs/data/vector_stream_1m.json` and `labs/data/vector_stream_1m_sweep.json`.
- T191: the bounded reliability slice now runs 17 scenarios, including shared
  read-only readers, writer-blocks-reader, and snapshot-flush failure. The
  600 s soak did 27,476 cycles / 2,649,435 operations with 0 errors,
  `verify()` true, and RSS 48.8 -> 59.7 MB. Report:
  `labs/reports/T191_RELIABILITY.md`; receipt: `labs/data/s5_soak_600.json`.
- T192: `experiments/search_gate.py` compares two `mycelium-search-perf@1`
  receipts on the selected plan (recall, p99, QPS, bytes/query); exit 0/1/2.
  `search_perf` now writes `chosen` into its receipt. `scale-gate.yml` builds a
  native-off 20k candidate and gates it. Baseline:
  `labs/data/search_perf_baseline_20k.json`; report:
  `labs/reports/T192_SEARCH_GATE.md`.
- T193: `d4.quantize_batch` is batched, `d4.encode_batch` vectorizes
  small-coordinate D4 keys with a scalar fallback above 100, and
  `D4ProductQuantizer.decode_batch` decodes unique keys per bounded chunk.
  `D4IVFPQIndex` drops the unused `_lists` posting-list build, and `l2` returns
  NumPy arrays to `_scan_sorted`. The 100k D4-IVFPQ build falls from 10.638 s
  to 0.556 s (19.1x); search p50 falls from 1.476 ms to 1.348 ms. Report:
  `labs/reports/T193_D4_BATCH_BUILD.md`; receipt:
  `labs/data/t193_d4_batch_build.json`.
- T194: `l2.nearest_ranges_arrays` scans contiguous IVF cell ranges with
  cached row norms and the dot-product distance, so the candidate scan no
  longer gathers rows or allocates an `N x dim` broadcast temporary.
  `D4IVFPQIndex` caches decoded norms and clears them with the decoded cache;
  the range path starts at 8,192 scanned rows, and the native q8 path is
  unchanged. 100k x 64D synthetic, native off, 200 queries: D4-IVF p50
  1.551 -> 0.481 ms (3.22x), E8-IVF 1.531 -> 0.483 ms (3.17x), with identical
  top-10 order. Report: `labs/reports/T194_IVF_RANGE_SCAN.md`; receipt:
  `labs/data/t194_ivf_range_scan.json`.
- T204: packed D4/E8/residual codecs batch encode/decode in 8192-vector chunks
  and stay byte-identical to the scalar path, including the E8 parity tie.
  Compact `put_many` at 5k x 64D falls from 2.50 s to 0.105 s (23.8x), compact
  WAL replay from 0.306 s to 0.063 s (4.9x), D4-PQ first-query index build from
  0.897 s to 0.100 s, and E8-PQ from 1.408 s to 0.112 s; recall is unchanged.
  `put_many_code` WAL replay decodes one batch per record, and D4-PQ/E8-PQ
  `add`/`load_state` use batch encode/decode. Report:
  `labs/reports/T204_CODEC_BATCH.md`; receipt:
  `labs/data/t204_codec_batch.json`; merged at `118b7b7` (#104).
- T205: WAL `put_many` and `put_many_code` frames build into one `bytearray`;
  `None` payloads use a shared prefix, and internal records carry NumPy
  vectors and raw code bytes instead of Python float lists and base64 strings.
  The format and frame bytes are unchanged, including `MYCW1`/`MYCW2`.
  Encoding 5k x 64D `put_many` falls from 30.05 ms to 18.64 ms (1.61x),
  `put_many_code` from 15.00 ms to 3.47 ms (4.32x), and a plain `put_many`
  write from 92.0 ms to 40.8 ms (2.25x). A legacy JSON-lines WAL still gets
  base64 codes through `_jsonable`. Report:
  `labs/reports/T205_WAL_BATCH.md`; receipt:
  `labs/data/t205_wal_batch.json`; merged at `c01a060` (#105).
- T206: a 4-core, 15.6 GB sandbox built 10M synthetic 64D vectors in eight
  compact key-hash shards with the published `mycelium-db-native`
  wheel. Build wall 420.6 s, snapshot 960.5 MB (96.05 B/vector), search peak
  2.3 GB RSS, recall@10 0.9930 at p50 506.03 ms; `--resume` skipped all eight
  shards. This is a synthetic sandbox probe, not the SIFT 10M gate. Report:
  `labs/reports/T206_NATIVE_10M_SANDBOX.md`; receipts:
  `labs/data/stream_10m_sandbox.json`,
  `labs/data/stream_10m_sandbox_resume.json`; merged at `1f2977f` (#106).
- T216: a warmed IVF index persists its int8 scan matrix (`q8`,
  `q8_scale`) in the compact snapshot. `load_state()` restores it in list order
  and skips the float32 decode; legacy snapshots still decode. On true SIFT 10M
  nprobe 40 the p50 is unchanged at 35.35 ms, but p99 falls to 45.27 ms (was
  89.76), max to 46.77 ms (was 3,883.89), QPS doubles to 27.76, and search RSS
  falls to 3.39 GB (was 5.48). Snapshot bytes rise 25.8% and build+warm wall
  rises 7.4%. `MyceliumKV.warm_search()` and `stream_scale --warmup` expose the
  warm step. Report: `labs/reports/T216_Q8_CACHE.md`.
- T226: optional graph lane. `mycelium/store/graph.py` wraps faiss HNSW behind
  `index="graph"` and `mycelium-db[graph]`; the base install never imports
  faiss. The serialized graph is `idx_index_blob`; exact vectors remain in the
  snapshot. True SIFT 10M M16 efC200 efS256: recall 0.998, p50 5.37 ms, p99
  7.74 ms, QPS 187.17, RSS 4.01 GB, index 4.11 GB, build wall 2,446 s;
  `--batch-queries` gives p50 2.01 ms and QPS 498.52. e8ivf nlist 1024 nprobe
  80 keeps 0.990 at p50 24.62 ms, p99 34.52 ms, QPS 39.14. `persist_q8=False`
  opts out of the q8 cache. Report: `labs/reports/T226_GRAPH_BATCH.md`.
- T227: `.github/workflows/soak.yml` chains five explicit
  `soak-segment.yml` jobs for the S5 24-hour soak. Each job runs
  `--segment-seconds 19800`, uploads `soak-state-N`, and the next job downloads
  it and resumes. The final job uploads `soak-24h-receipt` and fails unless the
  receipt is complete with zero soak errors. Manual dispatch only; the short
  smoke path is in `docs/SOAK.md`. Smoke run `49799017784` passed all five jobs:
  60.098 s cumulative, 2,580 cycles, 246,970 ops, zero errors; receipt
  `labs/data/t227_soak_smoke.json`; report `labs/reports/T227_SOAK_WORKFLOW.md`.
  T228 completed the real 24-hour run `49800274737`: `complete=true`, 86,400.048 s,
  4,182,770 cycles, 403,635,305 operations, 0 errors, p50 8.721 ms, p99 71.989 ms,
  and 242.6 MB peak RSS. Receipt `labs/data/t228_soak_24h.json`; report
  `labs/reports/T228_SOAK_24H.md`. The soak is tens of MB, so the workflow default is a 512 MB abort
  threshold; 16-24 GB is the 10M SIFT gate, not the soak. GitHub Actions
  expressions do not support arithmetic, so the previous artifact name is
  passed as an explicit `state_artifact` input.
- S3 true SIFT 10M is measured, not open: T211 (first 10M BigANN, exact truth,
  e8ivf nprobe 40 0.990 @35.33 ms p50, 5.5 GB RSS), T213 stability, T216 q8
  cache, T226 graph. A durable-host repeat is open. Host budget and the
  "not fetched" correction are in `docs/BENCHMARK.md`.
- S7 site/operations runbook and pilot plan are in `docs/SITE.md`. The pilot
  still needs a durable host; host profiles, offline/restart/replica/backup
  checks, and the `mycelium-site-pilot@1` receipt shape are ready.
- T42/T52 roster recruitment is in `docs/VOTES.md` and
  `.github/ISSUE_TEMPLATE/lane_vote_nomination.md`. Four distinct real people,
  one seat each, roster PR before `open`, ballots by PR, 3/4 quorum. No voters
  are generated.
- PRD_REPO R2/R3 are layout, not missing features. R2 is the `js/packages/*`
  workspace split; the Node API/CLI/npm package already ship under
  `integrations/vant`. R3's corpora and Python SQL engine already ship; the
  `mycelium-sql` crate would be a second Rust parser/planner, not a wrapper.
  Both are deferred until a second JS or SQL host exists. PRD_RUNTIMES R2/R3
  (read-only server and serverless range reads) are different and shipped.
- T229: graph profiles on true SIFT 10M. M8 efC128 efS256: recall 0.978,
  p50 3.63 ms, p99 5.01 ms, 276 QPS, batch 1.25 ms / 803 QPS, 3.69 GB RSS,
  3.76 GB index, 1,534 s build. M12 efC160 efS256: recall 0.996, p50 4.53 ms,
  p99 6.24 ms, 223 QPS, batch 1.77 ms / 564 QPS, 3.89 GB RSS, 3.95 GB index,
  1,969 s build. M16 efC200 efS256 remains 0.998 at 5.37 ms / 187 QPS.
  M8 trades 0.020 recall for 1.48x p50 and 1.59x build; M12 trades 0.002 for
  1.18x p50 and 1.24x build. Report: `labs/reports/T229_GRAPH_PROFILES.md`.
- T232/T233 SQL: shared scalar functions, MySQL collation and `LIKE` folding,
  `CAST(... AS SIGNED|UNSIGNED)`, `substr`/`round`/`power` edge behavior,
  PostgreSQL boolean/numeric rejection, a `LIKE` string-search fast path, and
  skipping vector payload reads when no expression references the vector.
  Shared conformance stays 15/15, corpora 87/87, 85/85, 55/55. Report:
  `labs/reports/T233_SQL_EDGE_PERF.md`.
- T233-ROUTING: 32-shard vector routing is rejected as the next 10M build. True SIFT
  1M, 32 vector shards, `e8ivf`: `nlist=256` per 31k-vector shard caps recall
  at 0.830 even at route 32; `nlist=32` route 8/16 gives 0.961/0.967 at
  10.49/20.28 ms; `index_nprobe=16` route 16 gives 0.993 at 19.73 ms. The
  graph control is 1.000 at 3.67 ms sequential / 1.80 ms bounded parallel. Routing and
  per-shard IVF probes are separate: `search_vector_shards(..., index_nprobe=N)`.
  `vector_stream_scale` now loads real HDF5 corpora, computes subset truth, and
  supports `--index-nprobe` and `--nprobe-sweep`. Report:
  `labs/reports/T233_VECTOR_SHARD_ROUTING.md`.
- T234: `experiments.stream_scale --search-workers N` loads one group of N
  shards, searches the group, releases it, then loads the next group. True SIFT
  1M, 8 compact graph shards, M12 efC160 efS256: sequential 3.67 ms p50 /
  280.73 QPS; 2 workers 2.53 ms / 395.91 QPS; 4 workers 1.80 ms / 557.57 QPS at
  1.03 GB RSS. True SIFT 10M: sequential 0.996 / 4.56 ms / 220.2 QPS / 3.79 GB;
  2 workers 3.14 ms / 319.9 QPS / 5.75 GB; 4 workers 2.86 ms / 345.1 QPS /
  9.66 GB. GC is paused during timed search; the loader raises `memory_budget`
  after each shard load. `--graph-index-only` calls
  `MyceliumKV.load(..., load_vectors=False)` and fits all eight 10M shards in
  8.76 GB: 2.48 ms / 388.43 QPS, or 1.69 ms / 593.03 QPS batch. It is
  search-only; `get()` and `nearest(keys=...)` raise. Batch stays sequential at
  1M (1.24 ms / 809.66 QPS). Report:
  `labs/reports/T234_PARALLEL_FANOUT.md`.
- T235: product shard fanout. `ShardedDB` and `VectorShardedDB` accept
  `search_workers`; routed shards search concurrently and the
  `(distance, key)` merge is unchanged. Read-only handles accept
  `load_vectors=False` for graph shards, so product search can use the
  index-only path. Tests: `tests/test_sharding.py`,
  `tests/test_vector_shard.py`; docs: `docs/SHARDING.md`,
  `docs/VECTOR_SHARDS.md`.
- T236-PERF: `experiments/product_fanout.py` opens an existing
  `ShardedDB` shard directory and measures the product `search_workers` path.
  True SIFT 1M, 8 compact graph shards, M12: 1.000 recall, 3.70 ms p50 / 279
  QPS at 1.87 GB RSS with one worker; 2.13 ms p50 / 477 QPS with four workers;
  index-only gives 2.14 ms p50 / 474 QPS at 0.95 GB RSS. True SIFT 10M,
  8 compact graph shards, index-only: 0.996 recall, 4.99 ms p50 / 205 QPS with
  one worker and 2.68 ms p50 / 375 QPS with four workers at 8.76 GB RSS.
  Receipts: `labs/data/product_fanout_sift1m_{vectors,index_only}.json` and
  `labs/data/product_fanout_sift10m_index_only.json`. Report:
  `labs/reports/T236_PRODUCT_FANOUT.md`.
- T240-PERF: `ShardedSearch` is the read-only bounded product handle.
  It keeps `resident_shards` shards decoded, fans a query batch to each group,
  merges by `(distance, key)`, and verifies checksum, count, dimension, codec,
  lane visibility, and key routing on load. True SIFT 10M, 8 compact graph
  shards, 0.996 recall: `resident_shards=4`, 4 workers, 2.17 ms p50 / 2.92 ms
  p95 / 446 QPS at 9.79 GB RSS; `resident_shards=3` gives 2.60 ms p50 / 385 QPS
  at 7.85 GB; `resident_shards=2` gives 2.87 ms p50 / 352 QPS at 5.93 GB.
  Index-only `resident_shards=4` uses 5.20 GB and reaches 448 QPS.
  The all-loaded full-vector handle still does not fit 15 GB. Receipts:
  `labs/data/product_fanout_sift10m_bounded_*.json` and
  `labs/data/product_fanout_sift10m_build.json`. Report:
  `labs/reports/T240_BOUNDED_PRODUCT.md`. Tests:
  `tests/test_sharded_search.py`, `tests/test_product_fanout.py`.
- T242-PERF: `ShardedSearch.search_batch(..., batch_queries=True)`
  sends the whole query list to each resident shard's `nearest_batch()`.
  True SIFT 1M, 8 compact graph shards, `resident_shards=4`, 4 workers:
  1.000 recall, 760 QPS / 131.5 ms batch wall at 1.08 GB RSS, 1.53x the
  per-query 496 QPS. True SIFT 10M same root: 0.996 recall, 552 QPS /
  181.0 ms batch wall at 9.81 GB RSS, 1.56x the per-query 355 QPS; the T240
  per-query reference was 446 QPS. Report:
  `labs/reports/T242_BATCHED_PRODUCT.md`; receipts:
  `labs/data/product_fanout_sift1m_bounded_batch.json`,
  `labs/data/product_fanout_sift10m_bounded_vectors_r4_batch.json`.
- T245: `ShardedDB.search_batch(queries, k, search_workers, batch_queries)`
  adds the same batch path to the all-resident product handle. The default is
  per-query; `batch_queries=True` calls each shard's `nearest_batch` once and
  merges per query. True SIFT 1M, 8 compact graph shards, 4 workers: 1.000
  recall, 928 QPS batch vs 594 QPS per-query at 2.49 GB RSS. The benchmark is
  `product_fanout --batch-queries`. Report:
  `labs/reports/T245_SHARDEDDB_BATCH.md`; receipts:
  `labs/data/product_fanout_sift1m_vectors_t245.json`,
  `labs/data/product_fanout_sift1m_batch_t245.json`.
- T241: dialect string aggregates. MySQL and SQLite `group_concat`, MySQL
  `SEPARATOR`, SQLite two-argument form, and PostgreSQL `string_agg`; nulls
  skip, `DISTINCT` and window aggregates work, and the result is capped at
  1,000,000 characters. Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56.
  Tests: `tests/test_sql_string_aggregates.py`; report:
  `labs/reports/T241_STRING_AGGREGATES.md`.
- T243: `Function.order_by` adds aggregate-local `ORDER BY` for PostgreSQL
  `string_agg`, MySQL `GROUP_CONCAT`, and SQLite `group_concat`. `ASC`/`DESC`,
  multiple keys, `DISTINCT`, `FILTER`, and window frames work; nested
  aggregates in the order key raise `42803`; MySQL rejects `NULLS FIRST/LAST`.
  The unordered path keeps its single-pass fast path. Corpora PostgreSQL 88/88,
  MySQL 88/88, SQLite 56/56; the PostgreSQL and MySQL wire tests cover the
  ordered form. PR #142 merged at `2da1f49`; its `_string_aggregate` conflict
  kept the pass-4 streaming distinct/text cap and added T243 ordering. Report:
  `labs/reports/T243_ORDERED_STRING_AGGREGATES.md`; bench receipt:
  `labs/data/sql_bench_t243.json`.
- PR #143 merged at `f7bcab0`: the Vant sidecar directory is a pytest testpath,
  so all Python CI jobs run its wire-contract suite; route/role sets and both
  README tables are pinned by tests.
- PR #144 merged at `8c7a28b`: `search_batch(where=...)` forwards `**kwargs`,
  `nearest_batch_keys` matches `nearest_batch` index options, and shard
  generation/lock/read-only docs are current. `861e103` fixes the soak resume
  test flake by targeting `first["cumulative_seconds"] + 0.4`. Full suite:
  1683 passed, 1 skipped.
- T244: MySQL `GROUP_CONCAT` accepts multiple expressions. Each row concatenates
  its non-null argument values with no separator, rows join with `SEPARATOR` or
  comma, `DISTINCT` keys the whole tuple, and `ORDER BY`/`FILTER`/windows still
  work. SQLite keeps the second argument as the row separator. Corpus, MySQL
  wire, and `tests/test_sql_string_aggregates.py` cover it. Report:
  `labs/reports/T244_MYSQL_GROUP_CONCAT_ARGS.md`.
- T246: join-side predicates use the payload index. `_collection_rows()`
  translates pushable conjuncts through `planner.to_json_filter()` and reads
  candidates with `db.scan(where=...)`; the exact SQL predicate still guards
  each row. `_fast_join_count_direct()` uses the same filtered entries and no
  longer disables itself for simple equalities. 50k rows, d8: filtered join
  83.71 -> 44.76 ms (1.87x), filtered join count 141.72 -> 26.78 ms (5.29x);
  a range matching half the table is unchanged. Receipts:
  `labs/data/sql_join_probe_t246.json`, `labs/data/sql_bench_t246.json`;
  report: `labs/reports/T246_SQL_JOIN_INDEX.md`.
- T247-SQL: bounded left-value join-key pruning. For an inner or left join where
  the left table is filtered to at most 10,000 rows, has at most 4,096 distinct
  join values, and the right side has no pushed predicate, the executor adds a
  join-key `$in` filter to the right payload-index scan before materializing
  it. The exact join still runs. Primary-key/vector keys, CTEs, views,
  right/full joins, non-finite or non-scalar values, and MySQL text collations
  fall back. The fast join count uses the same prefilter, guarded by
  `payload_candidates()` so a broad left range does not add a scan. 50k rows,
  d8: left-filtered join 67.92 -> 7.96 ms (8.53x); left-filtered count
  29.01 -> 5.70 ms (5.09x); right-filtered controls unchanged. Tests:
  `tests/test_sql_c4.py`, `tests/test_sql_dialects.py`; receipts:
  `labs/data/sql_join_probe_t247.json`, `labs/data/sql_bench_t247.json`;
  report: `labs/reports/T247_SQL_JOIN_KEY_INDEX.md`.
- T249-SQL: filtered-right-side join-key pruning. The join-key filter is
  symmetric now. An inner join with only the right side filtered materializes
  the right side first, then prunes the left side through its payload index. A
  left join prunes only its right side and a right join only its left side, so
  unmatched preserved rows stay. The fast join count does the same for a
  filtered right side. Primary-key/vector keys, CTEs, views, full joins,
  non-finite or non-scalar values, and MySQL text collations fall back. 50k
  rows, d8: right-filtered join 46.26 -> 6.94 ms (6.67x), right-filtered count
  28.47 -> 5.50 ms (5.18x); left-filtered controls flat. Tests:
  `tests/test_sql_c4.py`; receipts: `labs/data/sql_join_probe_t249.json`,
  `labs/data/sql_bench_t249.json`; report:
  `labs/reports/T249_SQL_REVERSE_JOIN_INDEX.md`.
- T213: SIFT 10M stability is steady across independent runs. Three passes
  each at nprobe 40/48: p50 35.69-36.09 / 41.69-41.87 ms, p99 84.07-86.88 /
  90.85-91.57 ms, recall 0.990/0.992, RSS 5.48 GB. The p99 gap is systematic,
  not noise; the cold first query is a repeatable 3.83-3.95 s. Report:
  `labs/reports/T213_STABILITY.md`.
- T212: `experiments.stream_scale --isolate-shards --workers N` runs
  isolated shard builds in parallel. The parent divides `--max-rss-mb` across
  workers (3 GB each at 2 workers / 6 GB) and fails on a non-zero child exit.
  True SIFT 10M e8ivf: build+warm wall 533.1 s vs ~1,223.6 s serial (2.30x);
  recall 0.990, p50 35.62 ms, p99 89.76 ms; peak 5.48 GB. Two workers are the
  documented safe setting; three would exceed the 6 GB guard at current RSS.
  Receipt: `labs/data/stream_sift10m_parallel_np40.json`; report:
  `labs/reports/T212_PARALLEL_BUILD.md`.
- T211: true SIFT 10M subset from the first 10M BigANN base vectors
  (128D, 1.32 GB, SHA-256 `8b2ab2f...`; HDF5 `29f3d56...`), 100 queries,
  exact squared-L2 truth. Eight compact `e8ivf` shards, nlist 256: nprobe
  8/16/32/40/48/56/64 recall 0.932/0.975/0.988/0.990/0.992/0.992/0.992 at
  p50 11.54/17.62/30.38/35.33/42.36/47.49/51.60 ms. Flat float32 was 0.992 at
  p50 260.94 ms, p99 293.92 ms. nprobe 32 misses a 0.99 floor; nprobe 40 is
  the floor point, and nprobe 48 matches flat recall at 6.2x lower p50. Build
  852.7 s, warm 370.9 s, snapshot 2.26 GB, search peak 5.49 GB under a 6 GB
  guard. Report: `labs/reports/T211_SIFT_10M.md`; PR #111.
- T209: `experiments/stream_scale.py --corpus deep10m` reads
  `deep-image-96-angular` (9,990,000 x 96 real image embeddings, normalized,
  so L2 order matches cosine; not SIFT). Eight compact shards, `e8ivf`
  `nlist=256`, 100 queries: nprobe 8/16/32/64/128 recall
  0.944/0.976/0.992/0.994/0.994 at p50 10.97/16.61/27.12/47.50/86.91 ms. The
  flat float32 control was 0.995 at p50 227.46 ms, p99 251.61 ms, 4.06 QPS, so
  nprobe 32 is 8.4x faster at p50 for a 0.003 recall loss. Build 710 s, warm
  308 s, snapshot 1.82 GB, search peak 4.23 GB under a 6 GB guard. nprobe 32
  is the candidate point; nprobe 64 is the higher-recall option. Report:
  `labs/reports/T209_REAL_10M.md`; receipts:
  `labs/data/stream_10m_deep_*.json`; PR #108.
- T208: `experiments/stream_scale.py` now forwards `--nprobe` and
  `--candidates` to `ivf`/`e8ivf` stores; before the fix a resumed run used the
  index defaults. A 10M synthetic 64D Gaussian `e8ivf` probe measured recall
  0.353/0.880/0.975/0.993 and p50 11.77/66.21/123.33/185.17 ms at nprobe
  8/64/128/256. The nprobe 8 row is not competitive; Gaussian data has no IVF
  cluster structure. Report: `labs/reports/T208_10M_E8IVF_GAUSSIAN.md`.
- T207: `FlatIndex` keeps float32 rows instead of casting them to float64. A
  compact float32 store no longer builds a second float64 matrix for exact
  search, and the native f32 kernel is used. 2M x 64 synthetic, 50 queries,
  top-10: p50 100.360 -> 39.229 ms (2.558x), matrix 1,024,000,000 ->
  512,000,000 B, identical top-k. The 10M T206 rerun measured p50 506.03 ->
  192.77 ms, p99 631.79 -> 304.52 ms, 1.74 -> 3.94 QPS, and 2,305 -> 1,842 MB
  search RSS at the same 0.9930 recall. Report:
  `labs/reports/T207_FLAT_F32.md`; receipts: `labs/data/t207_flat_dtype.json`,
  `labs/data/stream_10m_flat_f32.json`.
- AC9: adapters and connectors are engine-level peers of `/srv`, not SQL
  submodules. `mycelium_ext/adapters/` owns the generic `Adapter` contract and
  registry; `adapters/sql/` owns PostgreSQL, MySQL, and SQLite dialect
  semantics. `mycelium_ext/connectors/` owns `Connector`, `Principal`, `Binding`,
  `Session`, and `ConnectorSpec`; `connectors/sql/` owns pgwire, mysql_wire,
  and D1, while `connectors/http_api.py` is adapter-agnostic. Canonical ids are
  namespaced (`sql.postgres`, `sql.pgwire`, `http.api`) with short aliases.
  At AC9, `mycelium/sql/` still held the shared grammar/executor/wire code;
  AC11 later retires it. `mycelium_ext/srv/` remains the closed typed EFI
  registry; the Python Vant sidecar serves `/call`, and `srv/julia/` is the
  optional `l2_topk` spike. Matrix receipt:
  `labs/data/connector_matrix.json`; tests: `tests/test_connectors.py`,
  `tests/test_srv_efi.py`, `tests/test_connector_matrix.py`.
- AC11: `mycelium/sql/` is retired. `mycelium_ext/adapters/sql/` owns the SQL
  dialect table, types, parser, planner, catalog, and executor.
  `mycelium_ext/connectors/sql/` owns the pgwire and MySQL protocol servers, D1,
  and the SQL runner. The old package and the `affinity.py` shim are gone;
  `python -m mycelium_ext.connectors.sql` replaces `python -m mycelium.sql`.
  SQL corpora, D1, MySQL wire, and prepared-statement receipts remain green.
- Workspace memory: the original Canvas workspace had Vant `axolotl` at
  `/workspace/project/vant` (`52ab060d`, 0.8.6) with the CLI symlinked at
  `/usr/local/bin/vant`, the Hypha brain at `models/private/hypha`, and the boot
  stone at `models/public/hypha/boot/hypha-p_mycelium-lattice-2026.svg`. Check
  the current host before relying on these paths. The tracked source is
  `horcrux/hypha-p_mycelium-lattice-2026.svg`; the 2026-12-15 refresh is
  SHA-256 `a89187aea95e6ce7b6e692056df696f816ef22e45a119cd8096988d40d5b6e49`.
- SQ20: SQLite composite primary and foreign keys. `Table.key_columns` and
  `Table.primary_key()` are the source of truth; `key` stays the first column
  for compatibility. Composite storage keys are `\x1e` plus a compact typed
  JSON array (`s/i/f/b/x/n`), not delimiter-joined text. Schema version 3 writes
  `key_columns`; v1/v2 schemas load as `[key]` and keep their storage keys.
  `PRIMARY KEY (a, b)` and `FOREIGN KEY (a, b) REFERENCES p(a, b)` work through
  insert/update/delete/reopen, `ON DELETE`/`ON UPDATE` actions, deferred checks,
  `ON CONFLICT`, and `PRAGMA table_info`/`foreign_key_list`. `rowid` displays
  the first key component. Tests: `tests/test_sqlite_composite_keys.py`; docs:
  `docs/SQL.md`, ADR-62.
- SQ21: `INSERT OR REPLACE` and `REPLACE INTO` run the parent-side `ON DELETE`
  plan before reinserting the conflicting row. `CASCADE`, `SET NULL`, and
  `SET DEFAULT` act, `RESTRICT` fails with `23503`, and `NO ACTION` succeeds
  because the same parent key returns. The plan and replacements apply in one
  `write_batch`; child cascade triggers fire, while the replaced parent row
  does not fire a delete trigger, matching SQLite's default
  `recursive_triggers`. `PRAGMA legacy_alter_table` is a connection-local 0/1
  setting that now controls whether rename rewrites view and trigger body
  references. Tests: `tests/test_sqlite_foreign_keys.py` (32),
  `tests/test_sqlite_pragmas.py` (12); report:
  `labs/reports/SQ21_REPLACE_FK.md`.
- SQ22: `ALTER TABLE ... RENAME TO` moves a table's storage keys to the new
  prefix and updates foreign-key parents, indexes, view SQL, and trigger
  targets/bodies. `ALTER TABLE ... RENAME [COLUMN] old TO new` migrates
  payload keys, key/vector roles, composite key columns, indexes,
  foreign-key parent columns, and dependent SQL. `PRAGMA recursive_triggers`
  is connection-local: 0 suppresses active-trigger re-entry and 1 allows it.
  Tests: `tests/test_sqlite_rename.py` (9),
  `tests/test_sqlite_recursive_triggers.py` (2); corpus 50/50, 143 steps;
  report: `labs/reports/SQ22_RENAME.md`.
- T210: D1/HTTP multi-table foreign keys. `Engine.fork()` now copies the
  connection-local `_synchronous`, `_foreign_keys`, `_legacy_alter_table`, and
  `_recursive_triggers` values; a D1 batch forks
  the server engine, so before this fix `PRAGMA foreign_keys = ON` did not
  reach the batch transaction. `tests/test_sqlite_http.py` covers multi-table
  FK DDL, single-statement and batch rejection, atomic batch rollback, cascade
  delete, and `PRAGMA foreign_key_check`; `tests/test_sqlite_foreign_keys.py`
  pins fork inheritance. The D1 receipt is now 16/16. Report:
  `labs/reports/T210_D1_HTTP_FK.md`.
- T224: T42/T52 roster collection opened at
  https://github.com/dhaupin/mycelium/issues/119. The packet allows a partial
  roster while `status=awaiting-votes`; ballots are refused until all four seats
  are filled and `experiments.lane_vote_collect open` fixes the roster. The
  collection tool writes only explicit roster entries and ballots, never
  invented voters.
- T225: T224 was superseded by a single-maintainer decision. No four distinct
  real people exist, so `labs/data/lane_vote_packet.json` is `status=decided`,
  `binding=true` for `decision.authority=maintainer`, `community_vote=false`,
  `quorum_met=false`, and `default_changed=false`. The decision keeps
  `e8.v1.d64.b8.q6.r5` (6+5). `record_maintainer_decision()` and the
  `maintainer-decide` CLI refuse to override recorded ballots. Aliases and
  same-owner accounts are not a roster. Tests: `tests/test_lane_vote_collect.py`
  (9), `tests/test_lane_vote_packet.py`, `tests/test_lane_promotion_gate.py`.
- PR #117 is merged: release tasks are T217-T219 and SQL tasks are T220-T223.
  `publish.yml` supports `mode: dry-run` and `mode: verify-only`; the release
  lane gate passes. The browser lab is in the main nav (`/lab`).
- Release lane (2026-12-16): the lane is rendered again, end to end.
  `publish.yml` had been hand-edited for properties the renderer could not
  express, which made
  `coreforge publish declare` destructive here. The open coreforge#240 branch
  declares them (not yet merged or published): `release.tagTrigger` (fires on
  `v*`, serializes cuts per ref) and `release.environments` (every publisher
  job bound to an environment named for its registry, dry-run leg on the
  unprotected `dry-run` environment). The native job is the tree's own fragment
  and takes the `{{mode_name}}` token. `publish declare` is idempotent in the
  upstream branch: it reproduces the lane byte for byte, and `sync --check`
  passes with the pinned coreforge 1.8.1. Dropped with the hand edit, on
  purpose: the npm manual-publish gate, the `check:package` step, the
  `scripts/verify_release.py` call in `verify` (each publisher job proves its
  own registry; the script stays as a manual cross-registry check), and the
  `environment.url` links. `docs/PUBLISHING.md` follows the rendered lane, and
  `tests/test_release.py` follows it too: the manual gate test became the
  rendered gate's own test (a tag must equal the packaged version, a branch
  dispatch passes), the verify test asserts the two-leg ladder, and a new test
  holds each publisher job to proving its own registry. PR #122 merged at
  `0a350b2` with all 19 checks green on `881c20d7`; PR #123 merged at `a0ae3bf`
  fixed the `crates-io` environment in the rendered lane and made the PyPI and
  crates proofs install the tool they run. PR #124 merged at `ca35b80`: the
  `release` job now needs all four publisher jobs, and `verify` packs with
  npm@11 and looks for the flattened tarball basename. PR #125 merged at
  `5ef9397` (T230 SQL dialect completion); PR #126 merged at `da340d9`: the
  crates probe sends a User-Agent and stops on any status other than 200 or
  404, and the lane's version census covers all five release surfaces. PR #127
  merged at `969b8b6`: test CI groups push runs by commit and cancels
  superseded pull-request runs. Two things stay open on purpose for the
  re-rendered lane (the current live cut predates it): its own dry-run dispatch
  (it must publish nothing, fetch no credential, and reach no proof) and its
  first real cut. Both need `coreforge#240` merged, and neither can be proved
  by a render. The `native-wheel-matrix (macos-latest)` job is
  runner-capacity flaky: on the close-out commit two attempts were cancelled
  after ~15 minutes with `runner_name: ""` and zero steps, and a third rerun
  passed. A cancelled macOS job with no runner is capacity, not the tree.
  The wheel is back on and the last hand is off it: 1.11.0 carries
  `tagTrigger`/`environments`, and the native job's `timeout-minutes: 90` now
  lives in `lib/publish/lane/jobs/pypi.native.adopter.yml` where the renderer
  keeps the fragment, rather than only in the rendered file. `coreforge publish
  declare --check` PASSes and `doctor` reports `RELEASE LANE: PASS`, so a
  re-render is a no-op instead of a strip. Both open items above still need a
  dispatch, not a render: the lane's own dry-run run and its first real cut.

- T276-SQL-XVY73: `_primary_key_probe(table, keys, tuples)` probes a single or
  composite primary-key target by storage key. The vector join probes its right
  side per deepening round (`_probe_relation_rows()`) instead of materializing
  it: 50k x 64D over 2,000 keys against 200k tenant rows, `LIMIT 10`, 680.288 ->
  2.976 ms (`JOIN`), 673.034 -> 2.942 ms (`LEFT JOIN`), 120.816 -> 3.113 ms
  (composite `ON`), identical rows. A right side of at most 10,000 rows still
  gets one indexed scan. Fixed: a plain vector `ORDER BY` over a multi-table
  store returned another table's rows; `_visible_search()` filters with
  `_table_key_visible()` and deepens the fetch, and the vector join uses the
  same check. Tests: `tests/test_sql_vector_join.py` (79),
  `tests/test_sql_join_wide.py` (13); bench: `experiments/sql_vector_join_probe.py`;
  receipt: `labs/data/sql_vector_join_t276.json`; report:
  `labs/reports/T276_SQL_VECTOR_JOIN_PROBE.md`.
- T291-SQL-WNYDQ: a residual predicate over a key range no longer reads the
  range. `_split_key_bounds()` returns the bounds on the one key column plus the
  residual conjuncts (`_key_bounds_only()` is now "no residual"), and
  `_payload_filter()` turns the residual into one JSON filter.
  `_key_range_count()` passes it to `db.count(where=..., start=..., end=...)`
  so a count intersects the range with the payload plan, and `_key_range_rows()`
  passes it to `db.scan(where=...)` so `limit` counts matches instead of keys.
  A page is trusted only when the residual translated; `LIKE`, a pattern, a
  folding dialect's text, and SQLite ordered comparisons keep the read of the
  whole range, and the quarter-table guard stays on the unfiltered read because
  a pushed filter is never more expensive than the read it replaces. The exact
  SQL predicate still runs over the rows returned. 50k rows: residual count
  201.67 -> 6.85 ms, `BETWEEN` residual count 502.36 -> 4.86 ms, residual page
  246.20 -> 3.41 ms, at `OFFSET 100` 242.18 -> 3.91 ms, descending 234.92 ->
  3.37 ms; composite-key and untranslatable controls 1.0x. Tests:
  `tests/test_sql_count_plan.py` (24), `tests/test_sql_key_range.py` (60);
  report `labs/reports/T291_SQL_RESIDUAL_PLAN.md`; receipts
  `labs/data/sql_key_probe_t290*.json`. Remaining core-side cost:
  `payload_plan` materializes an exact match set, and `_visible_count` scans the
  key list for a table separator.
- T290-SQL-09BCN: `count(*)` counts a key range or an exact payload plan
  without building rows. `_counts_rows()` is the shared shape test (one item,
  no `GROUP BY`/`HAVING`/`DISTINCT`/`ORDER BY`/`LIMIT`/`OFFSET`/CTE/set
  operation, argument `*`, `1`, or a primary-key column).
  `_key_bound_expressions()` returns the comparison bounds on the one key
  column and `_key_bounds_only()` is its `is not None`;
  `_key_range_count()` reuses `_key_range_bounds()` (factored out of
  `_key_range_rows()`) and counts instead of reading, so the quarter-table
  guard no longer applies to a count. `_exact_payload_count()` counts
  `store.payload_plan()`'s exact match set and leaves conservative plans on the
  candidate loop, so filter semantics are unchanged. `_visible_count()` keeps
  both inside the queried table: a prefixed table filters by prefix, and the
  `documents` namespace scans the key list once above
  `EXACT_COUNT_VISIBILITY_LIMIT` or declines a key range when the store holds
  other tables' keys. 50k rows: full range count 183.80 -> 1.83 ms, 50% 183.47
  -> 1.81 ms, 4,167-row `BETWEEN` 489.38 -> 1.84 ms, `n > 500` 146.99 ->
  7.25 ms; residual, three-value `IN`, and composite controls 1.0x. Tests:
  `tests/test_sql_count_plan.py` (22), `tests/test_sql_key_range.py` (59);
  report `labs/reports/T290_SQL_COUNT_PLAN.md`; receipts
  `labs/data/sql_key_probe_t290*.json`.
- T287-SQL-RG50M: a key-ordered `LIMIT` reads only its page. `_key_range_rows`
  takes `stop_after`/`reverse` and reads one `scan(limit=..., reverse=...)`
  page; `_select_impl` sets `stop_after = offset + limit` only when there is a
  positive `LIMIT`, no `GROUP BY`/`HAVING`/`DISTINCT`/aggregate/window, the
  `ORDER BY` is exactly the one key column (`_key_order`, or absent), and the
  predicate is nothing but bounds on that column (`_key_bounds_only`). A
  residual predicate reads the whole range, because the filter runs after the
  read. The T284 quarter-table guard is skipped only for a bounded read, which
  walks `offset + limit` rows whatever the range covers. 50k rows: 100-row page
  193.17 -> 0.98 ms (197x), descending 208.60 -> 0.47 ms (449x), `OFFSET 500`
  195.75 -> 2.98 ms (66x), 8% range 9.8x, 25% 3.4x; 50%/full/composite controls
  0.95-1.01x. Tests: `tests/test_sql_key_range.py` (57); receipts:
  `labs/data/sql_key_probe_t287.json`, `labs/data/sql_key_probe_t287_50k.json`;
  report: `labs/reports/T287_SQL_KEY_PAGE.md`.
- T284-SQL-X99W5: a comparison on a one-column text key is a key range, and it
  is the only case where a range bound is exact. The storage key of such a key
  is the value's own bytes, so `>`, `>=`, `<`, `<=`, and `BETWEEN` seek through
  `_key_range_rows()` -> `scan(start=..., end=...)`. `start` is inclusive and
  `end` exclusive, so an exclusive lower bound is the value followed by NUL (the
  smallest string greater than it) and an inclusive upper bound ends the same
  way; no `end_inclusive` parameter is needed and no assumption is made about
  which bytes a key contains. `_tighter_lower`/`_tighter_upper` intersect bounds
  on one column (exclusive wins a tie), `_FLIPPED_COMPARISON` handles
  `'b' < id`, and an equality, `IN`, `LIKE`, or `GLOB` on the same column keeps
  its own tighter path. A composite key encodes a typed JSON array and a
  non-text key is coerced to text, so neither preserves value order and both
  keep the scan; a folding adapter does too. A range walks the rows it returns,
  so `MAX_KEY_RANGE_FRACTION = 4` declines past a quarter of the table, counted
  with `db.count(start=..., end=...)`. 12k rows: 8% range 39.96 -> 4.28 ms
  (9.3x), 100-row page 51.37 -> 0.75 ms (68.7x), 25% 3.3x, 50% and full ranges
  0.99x, composite control 0.99x. Tests: `tests/test_sql_key_range.py` (40);
  receipt: `labs/data/sql_key_probe_t284.json`; report:
  `labs/reports/T284_SQL_KEY_RANGE.md`.
- T283-SQL-G7FD3: SQLite `GLOB` is the case-sensitive spelling of the T282
  range, so the primary dialect now gets it. `GLOB` is a keyword at comparison
  precedence; `supports_glob()` gates it on the adapter (SQLite true, PostgreSQL
  and MySQL raise a syntax error). `_glob_tokens()`/`_glob_match_tokens()` are
  the greedy matcher for `*`, `?`, and `[...]` (ranges, `^`, a leading `]`
  literal, an unterminated class matches nothing); `_compile_glob_match()`
  collapses `==`/`startswith`; `_glob3()` ignores collations. The key probe
  reuses `_key_like_rows()` through `_glob_prefix_literal()`, and
  `_pattern_key_column(..., glob=True)` skips the `like_case_insensitive` gate.
  36k rows: narrow prefix 153.67 -> 0.29 ms (528x), wildcard-free 153.07 ->
  0.29 ms (535x); class, table-covering, and trailing-column controls at scan
  cost. 12k single key: prefix 14.83 -> 0.33 ms (45.5x). SQLite corpus is 57/57
  with a five-step `glob-pattern` case; the plan receipt has 22 implemented
  features. Tests: `tests/test_sqlite_glob.py` (41); receipt:
  `labs/data/sql_key_probe_t283.json`; report:
  `labs/reports/T283_SQLITE_GLOB_KEY_PREFIX.md`. Note the single-key benchmark
  engine must use `dialect="sqlite"`; `_build_single` defaults to PostgreSQL,
  which rejects `GLOB`.
- T282-SQL-AC9VH: a case-sensitive `LIKE 'literal%'` on a text key column
  reads the same key range as T281, and a wildcard-free pattern is an exact key.
  `_like_prefix_literal()` splits the pattern and declines `%literal`,
  `literal%d`, `_`, and escapes; `_encode_composite_like_prefix()` ends *inside*
  the text component (`\x1e[["s","s001`), which is why it is a separate encoder
  from `_encode_composite_prefix()`. Only PostgreSQL qualifies: SQLite and MySQL
  set `like_case_insensitive`, so both keep the scan, and a folding adapter
  (`plain_compare`) declines too. A pattern has no width bound, so
  `_key_like_rows()` counts each range with `db.count(prefix=...)` (0.003 ms, a
  bisect) and keeps the scan past half the table (`MAX_KEY_LIKE_COVERAGE = 2`);
  at full coverage the probe is 0.87x. 36k rows: narrow prefix 151.25 -> 0.26 ms
  (582x), 28%-wide prefix 155.59 -> 50.22 ms (3.1x), exact 146.39 -> 0.29 ms
  (500x); wildcard-inside, table-covering, and trailing-column controls stay at
  scan cost. 12k single key: prefix 14.02 -> 0.32 ms (44x). Tests:
  `tests/test_sql_key_probe.py` (34); receipt:
  `labs/data/sql_key_probe_t282.json`; report:
  `labs/reports/T282_SQL_LIKE_KEY_PREFIX.md`. Next: `GLOB` is SQLite's
  case-sensitive spelling of the same range and is unsupported; a leading range
  must still not become a key bound (the encoded array does not preserve value
  order).
- T281-SQL-XCHXK: a partial composite key (`WHERE sku = ?` on
  `(sku, region)`) now reads a key range. `_primary_key_rows()` counts the
  constrained leading columns; all of them keep the T280 exact-key path, some of
  them call `_key_prefix_rows()`, which pages `db.scan(prefix=...)` over the
  encoded key array. `_encode_composite_prefix()` strips only the array's
  closing bracket, so the component's own quote and bracket stay in the prefix
  and a value carrying `]` or `"` cannot straddle two values (pinned by tests).
  A folding adapter declines when a leading column is text, because the range
  compares bytes; a MySQL integer leading column still probes. A prefix tuple
  costs about a dozen scanned rows (36k rows: 50 tuples 3.1 ms, 600 tuples
  36.0 ms, 2,400 tuples 148.5 ms against a 162 ms scan, 3,600 tuples 228.6 ms),
  so the prefix guard declines past a sixteenth of the table
  (`MAX_KEY_PREFIX_FRACTION = 16`) while the full-key path keeps its factor of
  4. Leading equality 161.12 -> 0.29 ms (558x), leading `IN` 145.27 -> 0.36 ms
  (402x), equality plus payload predicate 165.56 -> 0.33 ms (497x); all-values,
  trailing-only, and range-predicate controls stay at scan cost. Tests:
  `tests/test_sql_key_probe.py` (24); receipt:
  `labs/data/sql_key_probe_t281.json`; report:
  `labs/reports/T281_SQL_KEY_PREFIX_RANGE.md`. Next: `LIKE 'abc%'` on a key
  column is a prefix in disguise. Do *not* translate a leading range
  (`WHERE sku < ?`) into a key bound: the encoded array does not preserve value
  order (`["i","10"]` sorts before `["i","9"]`, and JSON escaping reorders
  text), so a range needs a decoded comparison, which is a scan.
- T280-SQL-M6YYP: a composite primary key is the storage key, so a fully
  constrained predicate reads named keys instead of scanning; T277 did that for
  a single-column key only. `_primary_key_rows()` collects one constraint per
  key column (equality or `IN` list) and probes the product of those lists in
  chunks of `MAX_IN_KEY_VALUES`. A partial key, a `NULL` value that does not
  coerce, and a type mismatch fall back to the scan; the caller's exact
  predicate still guards the rows. A probe costs more per value than a scan
  costs per row, so above 1,000 values the executor compares the key count with
  the table row count (`len(db)` or `db.count(prefix=...)`, 0.01-0.31 ms) and
  declines past a quarter of it (`MAX_KEY_PROBE_FRACTION`); the measured
  crossover is about a third of the table, and the check runs before any value
  is resolved. 36k rows, composite `(sku, region)`: equality 171.88 -> 0.24 ms
  (704x), trailing `IN` 170.43 -> 0.33 ms (523x), leading `IN` 157.56 ->
  0.32 ms (495x), both-column `IN` 160.16 -> 0.38 ms (419x); a partial-key
  control (167.97 vs 167.08 ms) and an 11k-key control (62.95 vs 62.68 ms) keep
  scan cost. Tests: `tests/test_sql_key_probe.py` (17) patch both `db.scan` and
  `store.ordered_keys` so a silent fallback fails; receipt:
  `labs/data/sql_key_probe_t280.json`; report:
  `labs/reports/T280_SQL_COMPOSITE_KEY_PROBE.md`. Next: a partial composite key
  (`WHERE sku = ?` on `(sku, region)`) still scans; the storage key is
  `\x1e` + compact JSON of typed components, so a truncated component array is
  a safe prefix, with MySQL text folding to settle first.
- T278-SQL-4VB1D: the tokenizer was 58% of a literal-heavy parse. Comment
  prefixes are gated on `COMMENT_STARTS`, multi-character operators dispatch by
  first character (`MULTI_CHAR_OPERATORS`, longest first) instead of a
  twelve-way `startswith` ladder, identifiers/numbers use `IDENT_RUN`/
  `NUMBER_RUN`, and a string literal without `''` uses `str.find`. A character
  that matches no operator candidate must reach the `unexpected character`
  error, not the loop head: the first cut `continue`d without advancing
  `index` and hung on `SELECT #c` in the PostgreSQL dialect. `Parser.peek()`
  drops the per-read `min()` and `match()` compares before case-folding.
  Twelve 1,000-row `INSERT` statements, SQLite: parse only 336.662 -> 227.395 ms
  (1.48x), bulk `INSERT` 694.007 -> 594.220 ms, 1,000 single-row inserts
  1,316.546 -> 1,231.878 ms, tokenize alone 193.426 -> 113.502 ms (1.70x).
  Tests: `tests/test_sql_tokenizer.py` (24, including a deadline-guarded
  no-spin test); receipt: `labs/data/sql_bulk_insert_t278.json`; report:
  `labs/reports/T278_SQL_TOKENIZER.md`.
- T277-SQL-BNCFT: a single-column primary key is the storage key, so
  `WHERE id IN (...)` could not use the payload index and scanned with one
  comparison per row and value. `_primary_key_rows()` now reads a bounded
  `key IN (<list>)` with one `get_many()`, deduplicated and in key order;
  `MAX_IN_KEY_VALUES` (10,000), a `NULL` candidate, or a non-constant value
  falls back, and `UPDATE`/`DELETE` share the path. A constant `IN` list is
  folded once per statement into a `frozenset` lookup; mixed types,
  row-dependent candidates, and adapters that fold text keep the per-candidate
  comparison (`SqlAdapter.plain_compare`, False for MySQL). Parsing got the
  same treatment: `Parser._bare_literal()` skips the precedence ladder for a
  literal followed by `,` or `)`, and `_ast_is_immutable()` walks a stack with a
  per-type field cache. 12,000-row table, SQLite: `WHERE id IN (1,000 keys)`
  41,993 -> 5.863 ms (7,163x); bulk 12k-row `INSERT` 860.653 -> 694.007 ms;
  parse only 473.968 -> 336.662 ms. Tests: `tests/test_sql_in_list.py` (31);
  bench: `experiments/sql_bulk_insert.py`; receipt:
  `labs/data/sql_bulk_insert_t277.json`; report:
  `labs/reports/T277_SQL_IN_LIST.md`.
- T275-SQL-60JF7: `labs/data/sql_calibration_t275_60jf7.json` is a measured
  `mycelium-search-perf@1` receipt (20k x 64D clustered, `nlist` 32, 71 plans;
  chosen `nprobe` 2, 100 candidates, recall 1.0, p99 0.412 ms). `Engine`,
  `Engine.fork()`, `build_engine`, pgwire (pg8000), `/v1/query`, and
  `sql.embedded` all apply it; `build_parser()` is now separate from `main()`.
  A receipt for another dimension or index is ignored per database. A payload
  key path keeps the index defaults, and a transaction reads an exact overlay
  scan (`fallback: "transaction_scan"`, recall 1.0), so a DBAPI client with
  autocommit off never sees the calibrated plan; pg8000 opens a transaction per
  statement by default. Tests: `tests/test_sql_calibration.py` (9); report:
  `labs/reports/T275_SQL_CALIBRATION.md`.
- T248: the bounded reliability slice is 23 scenarios. It adds snapshot and
  backup `fsync` `ENOSPC`, read-only media, shard manifest commit failure,
  reader-blocks-writer, and restore-after-failed-backup checks. A failed shard
  manifest replace keeps the old manifest and replays acknowledged WAL writes;
  the manifest stays the commit point. Receipt:
  `labs/data/t248_reliability.json`; report:
  `labs/reports/T248_DURABILITY.md`.
- T247: `python -m experiments.site_pilot` is the local S7 pre-pilot. It builds
  a site database, searches, survives a `SIGKILL` writer restart, blocks WAN
  sockets for `--offline-seconds`, starts a read-only HTTP replica, and verifies
  backup/restore into one `mycelium-site-pilot@1` receipt. The 100k x 128D run
  is `labs/data/site_pilot_pre_t247.json` (255 QPS, p99 6.73 ms). This is not
  the durable-host S7 gate; the offline check is in-process socket blocking.
  Report: `labs/reports/T247_SITE_PREPILOT.md`.
- T385-SQL-KP3P4: the ordered page is compiled once per statement shape, the
  way the point read is. `_order_limit_select`/`_run_order_limit_select` hold
  the table, result columns, projection getters, row builder, ordered field, and
  index; the bound values and the page position stay per call. It engages only
  for one table, no CTE/view/virtual source, no
  `GROUP BY`/`HAVING`/`DISTINCT`/set ops, a `LIMIT`, and one or two `ORDER BY`
  keys whose first is an indexed payload column, with bare columns or `*` in the
  projection. The row builder is narrowed to the projected columns (`SELECT *`
  keeps the full row), and `emit()` now picks only the keys that can reach the
  page (`heapq.nlargest/nsmallest(limit, ...)`) instead of sorting a whole tie
  group. `order_limit` 0.206 -> 0.089 ms; the statement itself 161 -> 80 µs.
  Remaining cost is row materialization: `build` x10 is 20.7 µs, `_get_many_refs`
  9.2, projection 4.6, `to_json_filter` 6.1, `db.count` 2.5; sqlite returns ten
  tuples from C. A low-cardinality ordering column is still ~330 µs because the
  index stores ties in key text order, so a numeric tiebreak sorts the group; a
  numeric tie index would make it O(k) and is an index-format change. Ties with
  no declared order come back in storage-key text order (`10041, 10212, ...,
  1113`), not sqlite's numeric rowid order; verified identical on the pre-T383
  tree, so it predates this work and is documented in `docs/SQL.md`. Tests:
  `tests/test_sql_order_limit.py`; report:
  `labs/reports/T385_SQL_COMPILED_ORDER_PAGE.md`; receipt:
  `labs/data/sql_1v1_t385_2eng.json`.
- T383-SQL-96S90: an `ORDER BY` page tie-broken by an integer primary key never
  sorted. The index stores the full storage key (`items\x1f1225`), so `int()`
  raised, `emit()` swallowed it, and the run stayed in index order; text keys
  fail the same way, which is why the text-keyed tests passed. `tie_sort` now
  strips the table prefix and returns a `(0, int)` / `(1, key)` tuple so it
  never falls back silently. `emit()` needs two reversal rules: a run that is
  still in walk order turns around when `descending != tie_descending`, while a
  `sorted()` run is always ascending and turns around on `tie_descending`
  alone. The ordered page also built the null-key set difference on every
  query even when the column had no nulls: `ORDER BY price DESC LIMIT 10` at
  100k went 1.862 -> 0.099 ms. `_add_sorted_entries`/`_remove_sorted_entries`
  now splice at bisection points and copy runs as slices instead of walking the
  column per write; `txn_100` went 44.64 -> 9.89 ms (sqlite 4.11 ms). Verified
  against sqlite for all four tie directions, offsets, a range predicate, and a
  category predicate. 9 tests in `tests/test_sql_order_limit.py`; suite 3930
  passed. Report: `labs/reports/T383_SQL_ORDER_TIES_AND_INDEX_WRITES.md`;
  receipts: `labs/data/sql_1v1_t383_2eng.json`,
  `labs/data/sql_order_limit_t383.json`. Still behind: `order_limit` pays a
  ~117 us generic select preamble (the point read's compile-once treatment
  applies), and `bulk_insert`/`bulk_insert_batch` are bound by one WAL record
  per row.
- T294-SQL-TSXRN: a `LIMIT` may only be pushed into a scan when one scanned row
  is one output row (`row_per_row` in the executor gates both the scan limit
  and the `_primary_key_rows` key stop); `DISTINCT` with a `LIMIT` used to
  return fewer rows than asked for. The same flag decides the sort: an
  ascending `ORDER BY` on the single primary-key column is the storage order, so
  a page is `offset + limit` rows with no sort, while descending and
  multi-column orders still read every match. `DISTINCT ... LIMIT` without an
  order still reads the whole table; teaching the scan to stop when the
  distinct set is full is an open follow-up. T295-SQL-N58QY finished the
  reverse walk: a descending key page reads the store from the end, so
  `ORDER BY id DESC LIMIT 10` is 0.19 ms instead of 156.11 ms; the pagination
  continues with `before=` on a reverse walk, not `after=`, or it re-reads the
  same top keys. T297-SQL-PHASF stops a `DISTINCT` page once it holds
  `offset + limit` distinct projections (167.49 -> 0.06 ms at 50,000 rows), but
  only when the scan already applies the whole predicate and the order is the
  key order; the differential fuzz caught both a premature stop over an
  unpushed predicate and a forward walk for `ORDER BY id DESC`. T298-SQL-ZATFZ
  extends that fuzz to `UPDATE`/`DELETE`: it builds two databases from one
  seed and compares the result and the whole table after each statement, so a
  write that visits a different row set fails immediately. It found that a
  declared column a row never carried read as `NULL` only in an unaliased scan;
  `x.n`, `t.n`, `d.n`, write predicates, and `RETURNING` raised `42703`
  (T300-SQL-7BS87). The fill is on a copy: `_row_builder` fills the
  alias-qualified name, `_collection_rows(fill_columns=True)` is what joins
  use, and `_eval_row` is what writes use, so a payload never gains a field. The page reads through `db.scan`/`db.get`, so a
  transaction overlay stays visible; `Engine(transaction, ...)` is not a
  supported construction, use `BEGIN`/`ROLLBACK` on the engine. Report: `labs/reports/T294_SQL_SCAN_LIMIT.md`;
  receipt: `labs/data/sql_scan_limit_t294.json`.
- T293-SQL-PPM6T: a pushed SQL payload filter must answer exactly what the SQL
  predicate answers, because the exact count and the key-range page read the
  filtered key set directly. `to_json_filter` now translates `<>` to
  `$and` of "not null" and "not equal", drops null entries from `IN`, maps
  `IS NULL` to present-null-or-absent, and declines `= NULL`/`<> NULL`. The old
  `{"x": null}` for `IS NULL` dropped payloads that never carried the field
  (data loss on the plain row path); `$ne`/`$nin` and `= NULL` overcounted.
  `python -m experiments.sql_path_fuzz` is the differential check: every
  shortcut against the plain row path on a table with nulls, absent fields, and
  duplicates. `SQLSyntaxError` is now an `SQLError` with SQLSTATE `42601`, so
  the HTTP and D1 doors stop reporting syntax errors as `22023`. Corpora are
  PostgreSQL 90/90, MySQL 90/90, SQLite 59/59. Report:
  `labs/reports/T293_SQL_NULL_FILTER_FIDELITY.md`; receipt:
  `labs/data/sql_path_fuzz.json`.
- Site security boundary: `docs/SITE_SECURITY.md` has the threat model,
  authorization matrix, limits, path rules, test map, and residual risks.
  `tests/test_site_security.py` proves health and metrics never echo a token.
