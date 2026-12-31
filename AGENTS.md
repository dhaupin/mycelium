# AGENTS.md - working conventions for agents on mycelium

Agent cheat sheet and persistent memory: humans are the primary audience, so the
next session does not re-learn the same lessons.

Current notes (2026-12-27) - symbiont milestone

- `mycelium forage symbiont` is the opt-in idle-cycle forager: separate compute
  identity (`MYCELIUM_SYMBIONT_*`) and chain, bounded `--share` duty cycle,
  active-minute and receipt caps, and never reads the user's collection.
- `mycelium/gistory.py` wraps the published `gistory-sync>=1.3.0`; Mycelium
  keeps the relay env, bounded 429/503 retries, and own-read semantics.
- Receipts bind unit, spec, foray, corpus, pins, and shard; `forage verify`,
  `publish`, and colony merges reject an unbound or rehashed receipt.
- Official pools are shipped data (`mycelium/data/pools/official.json`), not a
  chain or membership. `mycelium forage pools` lists them; `--pool '*'` is the
  catch-all combining all four. `forage symbiont` is local by default and needs
  no token; `--publish` sends receipts to a compute colony (a Gistory chain; the
  relay has no pool object).
- Docs: `docs/SYMBIONT.md`, `docs/FORAGE.md`; design at
  `CreadevOrg/theorums/threads/mycelium-db/symbiont-mode/` and
  `threads/mycelium-db/official-pools/`.
- Release stays the maintainer's call; the local wheel includes `symbiont.py`,
  `forage.py`, `pools.py`, `colony.py`, `gistory.py`, and the official pool catalog.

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

Mycelium is a 4D-geometry research project and database/KV engine: the store
thread turns lattice geometry into fixed-width codec lanes, portable snapshots,
and cross-language delta journals, while the geometry lab is a separate research
fork. Its public surface is a coreforge React site built from `site.config.js`
and `web/src` into `web/dist`, with Python and Node reference implementations
behind it and no production backend service.

## North star: the package is the product

The installed `mycelium` package is the product. Research lanes, browser jobs,
leaderboards, and community votes are inputs; they never excuse a slow, bloated,
or awkward dependency in a user's project.

Before calling a release good:

- `import mycelium` must not pull `experiments`, `web`, `functions`,
  `mycelium_ext`, `plot`, or `experiments` extras.
- `MyceliumDB`, `MyceliumKV`, `LaneSpec`, and `SearchSpec` stay the clean public
  surface.
- The default lane must be competitive and safe; users can choose another lane
  without changing the API.
- `python -m examples.quickstart` must work with the base install.
- Measure import, put, search, flush, and export separately.
- The DB contract is pass/fail: one writer per path, context-managed close,
  closed-state errors, WAL replay, and atomic snapshot replace (see
  `docs/DB.md`).

See `docs/PACKAGE.md`; a frontier result does not override that bar.

## Contributing a codec or lane

Start with [docs/CODEC_PROPOSALS.md](./docs/CODEC_PROPOSALS.md), the one path to
test a lane or propose a codec. First question: does the idea need new bytes or
a new decoder?

- **No, a registered codec with new parameters will do.** Run
  `mycelium lane bench <lane-id> --profile fixed-384 --output /tmp/lane-result.json`,
  verify with `mycelium lane verify /tmp/lane-result.json`, and open an issue with
  `.github/ISSUE_TEMPLATE/lane_result.md` (or validate with
  `mycelium lane submit /tmp/lane-result.json`). The legacy worker
  (`python -m experiments.lane_worker --lane <lane-id> --output /tmp/lane-result.json`)
  and validator remain valid. It covers profiles `fixed-64/128/384/768`, the
  optional `digits-64` holdout, `/lab`, and the `/ideas` hypothesis and
  negative-results archive.
- **Yes, a new codec, kernel, transform, or fit is needed.** Copy
  `labs/data/algo_submission_example.json`, run
  `python -m experiments.algo_arena --check-submission /tmp/proposal.json`, and
  open an issue with `.github/ISSUE_TEMPLATE/codec_proposal.md`. Transform and
  fit proposals select allowlisted arena settings; `scripts/codec_scaffold.py`
  and `scripts/check_codec_parity.py` support in-process code. Follow the PR
  checklist in `docs/CODECS.md`; `scripts/validate_issue.py` labels
  valid/invalid/needs-json submissions without running the command field.

A JSON submission never runs code; a proposal is not a lane. New codecs enter as
opt-in pilots after review, golden fixtures, Node parity, and fail-closed tests;
only a recorded decision and release change the default lane
(`labs/LANE_DEFAULT.md`). Negative results stay documented. External contributors
do not invent a task key; a maintainer assigns one when picked up.

## Agentic development flow

The project runs on **OpenHands Cloud Canvas** at
[app.all-hands.dev](https://app.all-hands.dev). A conversation is a sandboxed
runtime with the repository checked out; the visible Canvas link is the audit
trail. There is no hidden local worker.

### Main thread vs subagents

- The **main thread** owns direction, reviews, `staging`, and `main`.
  It follows the direct branch flow unless the user asks for a PR. **Merge your
  own PR once CI is green.** Do not wait for the owner to merge it.
- A **subagent** owns one bounded investigation, runs in its own sandbox, and
  works on its own branch. It never writes `main`. When it opens a PR, it waits
  for all CI checks to be green and merges that PR itself; it does not merge
  another agent's PR.
- Subagent definitions live in `.agents/agents/*.md`; see
  `docs/SUBAGENTS.md`. They are discovered at conversation start, not hot-reloaded.

### The three agents

| Agent | Surface | Branch | PR |
| --- | --- | --- | --- |
| `mycelium-lane-scout` | shapes, codec lanes, Pareto sweeps | `scout/...` | `staging` |
| `mycelium-break-hunter` | DB/WAL/snapshot/lock/shard/receipt failures | `hunter/...` | `staging` |
| `mycelium-vant-bridge` | Python/Node/Vant parity | `vant/...` | `staging` |

### Launch contract

Every subagent prompt is self-contained and includes:

1. `Repository: dhaupin/mycelium. Base branch: staging.`
2. `Read .agents/agents/<name>.md and follow it exactly.`
3. Its unique branch name and the branch prefix.
4. `Do not touch main. Do not force-push. Merge your own PR once CI is green;
   do not wait for the owner to merge it.`
5. `Commit, push, and open a PR whose base is staging. If auth is unavailable,
   commit and report the exact push/PR command.`
6. One bounded hypothesis and one reproducible result.
7. Local temp data only; no network beyond git/GitHub; no secrets.
8. `Task ID: T###-LANE-<nonce>` assigned by the main thread (never your own); the PR title starts with the full key.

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

`POST` may return a start task; poll
`GET /api/v1/app-conversations/start-tasks?ids=<start_task_id>` until
`app_conversation_id` exists, then `GET /api/v1/app-conversations?ids=<conversation_id>`
for status and `GET /api/v1/conversation/<conversation_id>/events/search?limit=100`
for events. Never print or commit `OPENHANDS_API_KEY` or `GITHUB_TOKEN`.

### Task IDs

A key is `T<number>-<LANE>-<nonce>`: the lane suffix plus five Crockford Base32
nonce characters. Legacy T1-T254 keys without a nonce stay valid. Allocate
before branching:

```bash
python scripts/task_ids.py next --lane SQL
python scripts/task_ids.py check
```

`next` scans `labs/TASKS.md`, reports, receipts, and open PR titles, bodies, and
changed files; it fails closed without GitHub auth (`--offline` is the explicit
local-only escape hatch). `check` runs in CI and rejects duplicate full keys,
duplicate base keys, and new keys without a nonce.

The main thread allocates every key and puts it in the subagent prompt; add the
reservation row to `labs/TASKS.md` before implementation. Unmerged work
renumbers; merged IDs are frozen with an alias note. Portable protocol:
`docs/TASK_IDS.md`.

### Review and merge

- Read the agent's report and its PR before merging.
- Run the relevant Python, Node, and sidecar tests on the branch.
- **Owner rule (2026-12-28): merge your own PR once CI is green. Do not wait for
  the owner to merge it.** If CI fails, fix the branch and wait for green again.
  A subagent report is evidence, not authority.
- Prefer a squash/merge into `staging` after checks are green, then fast-forward
  `main`.
- Do not let a subagent modify `site.config.js`, `web/src`, `web/public`,
  `web/functions/`, `pyproject.toml`, or the default lane without an explicit task.

### Concurrency

Run at most three subagents at once, one per branch prefix; each gets its own
sandbox, and two never share a worktree or branch. Poll at a human cadence, not
a tight loop. Start all planned subagents in one call; do not wait for one result
before starting the next. Make a new call only when a task needs an earlier result.

### Parallel lane protocol (2026-12-12)

The active split is one integration lane and one hypha lane:

| Lane | Branch | Owns | Merge |
| --- | --- | --- | --- |
| Integration | `staging` | direction, shared docs, review, tests, merges, release sync | direct; fast-forward `main` only at a gate |
| Hypha | `hypha/<topic>` | one bounded task from its launch prompt and its feature files | PR base `staging`; squash merge your own PR once CI is green; never write `main` |

The earlier hypha branch is `hypha-linux-aarch64-wheel` (S3E). Check for a stale
remote `hypha` ref before creating `hypha/<topic>`; use `hypha-<topic>` in the
meantime.

Rules:

1. Hypha starts with `git fetch origin` and
   `git switch -c hypha/<topic> origin/staging`; never reuse a merged branch.
2. Before every push, rebase on `origin/staging`; do not force-push a branch
   under review unless the main thread asks.
3. One writer per branch and worktree; do not edit another lane's files.
4. Main owns `AGENTS.md`, `labs/TASKS.md`, `labs/PRD_SCALE.md`, `CHANGELOG.md`,
   `README.md`, `pyproject.toml`, `site.config.js`, `web/src`, `web/public`,
   `docs/`, and `web/functions/`. Hypha writes feature reports under
   `labs/reports/` and puts shared-doc edits in the PR body for main to apply
   after review.
5. Main runs the full Python and Node suites on `staging` after each merge.
   Merge your own PR once CI is green; do not wait for the owner. A green PR is
   evidence, not authority.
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

From a fresh checkout, create and activate a virtualenv and install the Python
and Node dependencies before running these commands:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,plot,experiments]"
npm ci && npm ci --prefix web && npm run build

python -m pytest -q
python scripts/check_docs.py  # links, release versions, corpus counts, coreforge version and routes
python -m pytest -q tests/test_nav_coverage.py  # docs pages need docs/_data/nav.yml entries
node node_modules/coreforge/lib/gates/check-changelog.cjs --root .
python scripts/task_ids.py check
python scripts/task_ids.py next --lane SQL
python3 scripts/preflight.py --changed
python3 scripts/generate_releases.py --check
python3 scripts/live_frame.py --check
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
npm run build && npm run doctor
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
node --test tests/*.test.mjs
node --check integrations/vant/lib/mycelium-snapshot.js
npm run content
npm run lint:packs
npm run sync:check
npm run releases:check
npm run eyes:gate
npm run smoke:edge
git diff --check
```

Node cross-language tests spawn `python`; put the Python 3 environment with the
package on `PATH` (e.g. `PATH=/path/to/venv/bin:$PATH node --test tests/*.test.mjs`)
or they fail on a bare interpreter.

To refresh `web/public/data` or generated `web/public/js/codec-core.js`, run
`python -m experiments.build_web` deliberately, then `npm run build`; that legacy
builder also writes `web/dist`.

Do not hand-edit `web/dist/`; edit `web/src`, `web/public`, or `site.config.js`,
then run `npm run build` and `npm run doctor`. `npm run content` gates site prose;
poststruct checks the baked tree for em dashes, AI cliches, filler, and code
residue. `npm run eyes:gate` is the browserless visual-ledger check;
`npm run eyes:check` and `npm run eyes:update` compare or adopt `labs/.eyes/`
candidates (see `docs/VISUAL.md`). `/` is the product home; `/hobbyist`,
`/developer`, and `/agent` are audience lanes; `/research` is the geometry hub;
technical proof pages stay under `/d4-store`, `/lanes`, `/succession`, and `/lab`.
The Jekyll docs live in `docs/` and deploy to `https://docs.creadev.org/mycelium`.
A new docs page needs `permalink`, `layout: default`, `title`, and `description`
frontmatter plus an entry in `docs/_data/nav.yml`; stage it before
`scripts/check_docs.py`, which reads tracked Markdown only.

## Working rules

1. **One active task at a time.** The current task is the first `in_progress` row
   in `labs/TASKS.md`; finish it, update the handoff, then stop.
2. **PRD is intent; TASKS is execution.** Start from `labs/PRD_INDEX.md`; read the
   chosen PRD's agent brief and no-gos before coding. Change `labs/PRD.md` only for
   product direction; change `labs/TASKS.md` every session.
3. **Evidence over claims.** `labs/LAWS.md` holds measured regularities,
   `labs/THEOREMS.md` math status, and `labs/EXPERIMENTS.md` reproduce commands;
   negative results stay.
4. **Durability is a gate.** A codec/lane that wins bytes but corrupts recovery
   is rejected. Storage, WAL, checksums, and snapshot compatibility are pass/fail.
5. **No arbitrary community code.** Lane results and codec proposals are data-only:
   `experiments/lane_submit.py` validates results and
   `experiments/algo_arena.py --check-submission` validates proposals; neither
   executes submitted data. Do not add `eval`/dynamic plugin execution. New codecs
   arrive as reviewed in-process code with tests (`docs/CODEC_PROPOSALS.md`).
6. **Promotion is release-gated.** `labs/LANE_DEFAULT.md` is the checklist.
   Never silently rewrite an existing collection's lane.
7. **Version discipline.** A release bumps `pyproject.toml` and
   `mycelium.__version__`, updates `CHANGELOG.md`, and keeps the PRD/default docs
   truthful. Keep release version literals out of docs and site source:
   `scripts/check_docs.py` allows them only in `CHANGELOG.md`, `labs/TASKS.md`,
   `labs/DECISIONS.md`, and `labs/reports/`. Never write one in `AGENTS.md`.
   The same docs check compares active Markdown corpus counts with
   `sql/corpus/<dialect>/corpus.json`, and site route counts plus the coreforge
   version with `site.config.js` and `package.json`.
8. **Direct branch flow.** Commit to `staging`, fast-forward `main`, push both.
   The fast-forward leaves the working tree on `main`, so run
   `git switch staging` before the next edit; a commit made on `main` first
   pushes `main` ahead of `staging` and inverts the flow.
   No PR unless the user asks. Subagents are the explicit exception: they open
   PRs to `staging` under the flow above; once CI is green, the agent that
   opened the PR merges it itself.
9. **Coreforge is the site rig.** It is pinned at 1.11.3 and is a real
   dependency now. See `DEPLOY.md` and ADR-56 before changing the shell,
   docs lane, or deployment settings. Do not fork it casually.
10. **Stop cleanly.** Leave a handoff in `labs/TASKS.md`; do not invent scope.
11. **PRDs are agent contracts.** A PRD must state what to build, where to start,
    what not to do, and how to prove it is done. If it cannot be picked up without
    a design question, fix the PRD first; use `labs/PRD_TEMPLATE.md` for new PRDs.
12. **Task keys are allocated, not guessed.** The main thread runs
    `python scripts/task_ids.py next --lane <LANE>` before branching and gives the
    full `T###-LANE-<nonce>` key to every subagent. Never reuse a base key from
    staging without checking open PRs; `python scripts/task_ids.py check` must pass.
13. **PRs, commits, and changelog.** External PRs target `staging` and stay
    rebased on `origin/staging`. Fill `.github/PULL_REQUEST_TEMPLATE.md`, start
    the title with the full task key (or write `Task ID: none (external
    proposal)` for an outside proposal), sign commits with `git commit -s`, run
    `python3 scripts/preflight.py --changed`, push the branch, and add a
    `changelog.d/<slug>.md` fragment for user-facing changes or write
    `no user-facing change`. Full rules: `CONTRIBUTING.md`.
14. **Merge your own PR once CI is green.** Do not wait for the owner to merge
    it. If CI fails, fix the branch and wait for all checks to pass again.

## Current notes (2026-12-31) - colony store and relay answers

- The colony store is `mycelium/colony_store.py`, wired through
  `--store`/`MYCELIUM_FORAGE_STORE` on `forage join|status|claim|publish|devices`
  and read by `forage store`. One directory per colony, chain checked on open.
  `journal.jsonl` is the truth (CRC per line, fsynced, sequence-ordered) and
  `state.json` is a checkpoint that is never trusted over the log. A torn last
  line is truncated and counted; a bad line anywhere else raises. Writers take
  the existing `FileLock` and replay other processes' lines first; readers take
  no lock. Readers open with `create=False`, so a wrong path is "no colony
  store", never an empty colony.
- It keeps hashes, ids, and the head, not payloads. Nothing is encrypted beyond
  the OS, recording happens after a command succeeds, and it does not push on
  its own.
- Relay answers are untrusted. `mycelium/gistory.py` requires the field each
  caller depends on (`serverSeq`, `seq`, `blobs`) so an empty 200 or a proxy
  page cannot read as an empty colony, and a blob that does not decrypt is an
  error in `_pull_colony`.
- Retry rule: the relay's windows are 60 s fixed and its `Retry-After` is the
  remaining window, so the client ceiling is one window (`_RETRY_CEILING_SECONDS
  = 60`). A shorter ceiling spends the budget inside the window that throttled
  it. Only 429/503 are retried; the relay returns those without applying the
  request, so a retried push lands once (proved against local D1: 131 push
  attempts, 121 rows, 121 distinct seqs).

## Current notes (2026-12-20) - SQL JSON records (T483-SQL-26F4A)

- `json_to_record`, `jsonb_to_record`, `json_to_recordset`, and
  `jsonb_to_recordset` read a JSON object into a record typed by a column
  definition list (`AS t(a int, b text)`). The list works in a FROM item, inside
  `ROWS FROM`, and with a bound parameter; after `LATERAL` the document may be
  built from the left row. A missing key and a JSON `null` are SQL `NULL`; each
  field converts through its declared type (`"7"` fits `int`, a JSON boolean or
  a fractional number is `22P02`, an out-of-range value is `22003`, an unknown
  type name is `42704`, a duplicate column is `42701`, a missing list is
  `42601`, a non-object element is `22023`). Unquoted column names fold to lower
  case, quoted ones do not. PostgreSQL only; MySQL and SQLite answer `42883`.
- PostgreSQL `json_object`/`jsonb_object` take one alternating array or two
  parallel arrays and render every value as a JSON string, because the declared
  element type is `text`; the variadic form stays on MySQL and SQLite. The
  choice is `Dialect.json_object_form`, not an executor dialect branch.
- `parse_type_name` accepts `character varying`, `bit varying`, and
  `timestamp`/`time [with|without] time zone` after any precision modifier.
  Corpora: PostgreSQL 127/127, MySQL 107/107, SQLite 70/70; conformance 15/15.
  Report: `labs/reports/T483_SQL_JSON_RECORD.md`.

## Current notes (2026-12-29)

- T479-FMT-XN3NC/T480-DOCS-AWSV3 merged through PR #332 at `7ea02a81`;
  `staging` and `main` are aligned. Residual decode is total: a
  `packed-residual-e8`, `-hp`, or `-e8` code whose stored float32 scale or
  reconstruction is non-finite raises `ValueError` on the pure and native
  paths and in `shared/codec-core.js` (`assertFiniteScale`,
  `assertFiniteDecoded`), and `MyceliumDB.verify()` decodes stored compact
  codes in 4,096-code chunks and names the first key that does not decode.
  No byte change: the encoder is untouched and valid codes decode
  identically. Full suite: 4,965 Python passed / 21 skipped, 393 Node tests.
  Report: `labs/reports/T479_FMT_XN3NC_DECODE_FINITE.md`; fragment:
  `changelog.d/decode-finite.md`.
- The `scale-gate` search-perf baseline pins a source fingerprint over
  `mycelium/db.py` and `mycelium/store/packed.py`. Any edit to either file
  fails the gate with exit 2 until the baseline is re-measured with the
  command the gate prints (`MYCELIUM_NATIVE=off python -m
  experiments.search_perf --corpus synthetic --count 20000 --dim 64
  --queries 50 --matrix quick --pin-baseline-plan
  labs/data/search_perf_baseline_20k.json ...`). This sandbox is the same
  hardware class as the runner (AMD EPYC 9B14, 4 cores, 15.6 GB), so a local
  regeneration keeps `--require-same-hardware` green. A pin made on a branch
  commit records that commit in `provenance.git_commit`, and a squash merge
  then drops it from `staging`, so the gate refuses the baseline as "not an
  ancestor of current HEAD". T481 hit this after T479 and re-anchored
  `814eabfc` to the squash commit `7ea02a81`, whose fingerprinted tree is
  identical; prefer pinning on a mainline commit, or re-anchor once the source
  fingerprint matches.
- Local Node tests spawn `python`; run them with the venv first on `PATH`
  (`PATH=/workspace/venv/bin:$PATH node --test tests/*.test.mjs`) or the
  Python-interop cases fail with `ModuleNotFoundError: numpy`.
- theorums evidence for the current release now lives where users read it: the 1M lane
  trade and fit-policy cost in `docs/LANES.md`, the code-domain ADC negative
  result in `docs/CODECS.md`, the refit cost in `docs/DB.md`, and the
  compatibility and decode rules in `docs/FORMAT_PORTABLE.md` §3.8/§3.9 and
  `docs/FORMAT_CODECS.md`. The theorums repository itself was left to the
  maintainer.

## Current notes (2026-12-28) - pools, symbiont, and doc accuracy (T451-DOCS-MHDS6)

- T475-OPS-KPV70 / T476-OPS-14HC2: coreforge is **1.11.3**. `publish declare`
  renders the npm job as a registry-state probe: it reads `versions` and `time`
  together, refuses a tombstoned version by name instead of printing a green
  skip, and settles a refused upload by asking the registry whether the version
  is installable now. Do not hand-edit that step; re-render it. The dependency
  sweep moved packstruct 1.2.0, poststruct 1.7.0, wrangler 4.177.0, vite 8.4.6,
  and plugin-react 6.4.0, and the docs lane to freestruct v1.7.0 - the pin the
  1.11.3 template carries, applied by hand because `docs-deploy.yml` is
  site-owned here. Two traps: installing a dependency from a `package.json` that
  still pins an older shell reconciles `node_modules` back to that shell (run
  `npm ci` after merging a bump, or `update --check` refuses with "an older
  shell cannot update a newer tree"), and `check-changelog` rejects any paragraph
  outside a `### <type>` section, so a fragment is bullets only.
- The site builds 30 routes on coreforge 1.11.3; `/pools` shows the official
  `mycelium-pools@1` catalog and `/colony` is the browser colony view. Root docs
  say 30 routes, corpus counts 127/107/70, and 56 default plus 6 opt-in browser
  lanes.
- `docs/CLI.md` covers every Python command and option plus the full Node CLI;
  `tests/test_cli_docs_coverage.py` and `tests/test_nav_coverage.py` guard the
  CLI docs, `docs/_data/nav.yml`, and the site menu.
- SQL corpora pass PostgreSQL 127/127, MySQL 107/107, and SQLite 70/70;
  conformance passes 15/15.
- T465-SQL-9F19F: PostgreSQL ordered-set aggregates are in.
  `Dialect.within_group` gates `percentile_cont(fraction)`,
  `percentile_disc(fraction)`, and `mode()` with
  `WITHIN GROUP (ORDER BY expr [ASC|DESC] [NULLS FIRST|NULLS LAST])`; MySQL and
  SQLite answer `42601`. `_validate_within_group()` runs in `_select_impl`
  before plan selection, because the counted and grouped fast paths never reach
  `_aggregate` and would answer a `WITHIN GROUP` query without its ordered
  input. Window frames, `DISTINCT`, hypothetical-set aggregates, and
  `percentile_cont` over `interval` are recorded as `later`. Report:
  `labs/reports/T465_SQL_WITHIN_GROUP.md`.
- T464-SQL-YEAPR: PostgreSQL standard paging is in. `Dialect.limit_all` and
  `Dialect.fetch_clause` gate `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, and
  `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`; `_parse_limit_offset()` is the one
  helper and both select paths use it. Paging words are matched by word, not
  added to `KEYWORDS`, so `AS only` still parses, but they must stay in
  `CLAUSE_KEYWORDS` or `FROM t FETCH ...` reads `FETCH` as a table alias.
  `FETCH ... WITH TIES` is `0A000` (manifest `fetch-with-ties`, later). Report:
  `labs/reports/T464_SQL_STANDARD_PAGING.md`.
- T462-SQL-KGDAX: `UPDATE t SET (a, b) = <row>` is PostgreSQL-only
  (`Dialect.row_assignment`). The parser desugars the source into one
  `RowField(source, index, width, column)` per column, so key renames, vectors,
  `NOT NULL`, duplicate targets, and `RETURNING` need no special case, and
  `ON CONFLICT ... DO UPDATE SET (a, b) = ...` shares the helper. A non-row
  source and a width mismatch are `42601`; `DEFAULT` inside a row is `42601`;
  the source runs once per assigned column. Report:
  `labs/reports/T462_SQL_ROW_ASSIGNMENT.md`.
- T458-SQL-WRATS: a positional `ORDER BY` over a `VALUES` list resolves against
  the generated columns; `_output_expressions()`/`_positional_expression()` take
  an `outputs` override that `_ordered()` threads through, and `_select_values()`
  and `_select_set_ops()` supply the names they have. MySQL names those columns
  `column_0`, `column_1` (`Dialect.values_column_base`), matching MySQL
  8.0.19+. A position past the row width stays `42P10`. Report:
  `labs/reports/T458_SQL_VALUES_ORDINAL_ORDER.md`.
- T461-SQL-978HA: a multi-column subquery is a row value under
  `Dialect.row_subquery` (PostgreSQL only), so `(a, b) = (SELECT x, y ...)`,
  `IS [NOT] DISTINCT FROM`, `ROW_TO_JSON(...)`, and `x op ANY|ALL (SELECT ...)`
  carry whole rows; the scalar rules stay (`21000`, unknown on empty, `42601`
  on a width mismatch, which `_subquery_terms()` checks against the left
  operand). `ROW(...) IS NULL` is all-fields-null and `IS NOT NULL` is
  all-fields-non-null; `_JsonObject` keeps duplicate `row_to_json` keys; a row
  operand to arithmetic is `42883`; `pg_typeof` says `record`. Two divergences
  are documented in `docs/SQL.md`: `(1, 2) = (SELECT 1)` is `42804` (the
  subquery cannot see the left width) and `((SELECT 1, 2)).f2` stops at parse
  time. Report: `labs/reports/T461_SQL_ROW_SUBQUERY.md`.
- T459-DOCS-4E6FP: the strict docs deploy failed on every staging push with
  `release-lanes/index.html -> /mycelium/publishing/`. `permalink: publishing`
  emits `publishing.html`, so a trailing-slash link is dead there.
  `scripts/check_docs.py` now resolves a trailing-slash link only against a
  directory permalink (`permalink_link_resolves()`), which is the local gate for
  that class; `tests/test_docs_links.py` pins it.
- `gistory-sync` is a base dependency; keygen, signing, signed-receipt
  verification, and colony commands need the `[forage]` extra. Release ledger
  and live frames match committed data; the registry snapshot shows the
  published version live and the local cut behind until publish completes.
  `generate_releases.py --check` and `live_frame.py --check` pass.

## Historical notes and durable lessons

Detailed 2026-12-17..25 task notes moved to `labs/AGENTS_ARCHIVE.txt` verbatim.
Every task key and its evidence live in `labs/TASKS.md`; all 182 `labs/reports/`
paths named there exist. Keep durable lessons here; do not paste task diaries back.

- **Fast paths:** argue one with an agreement harness against the general path,
  not a happy-path test; it must decline what the general path rejects.
- **Baselines:** regenerate the search-perf baseline on `staging` with a clean
  tree. `provenance.git_commit` must be an ancestor of `HEAD`; a dirty tree records
  `git_dirty: true`. Never regenerate on a PR branch: the squash merge orphans the
  commit and breaks later branches. Verify with
  `experiments.search_gate --baseline ... --candidate ...`; exit 0 means the pinned
  plan and tolerance align.
- **Tests:** behavior changes need a test that proves them; check the collected
  count. A draft that overwrote `tests/test_sql_insert_batch.py` dropped nine
  cases. A socket-level flake that only shows on Windows is usually a
  close-with-unread-data RST; drain a bounded, length-validated body before
  closing.
- **Release cuts:** run the full suite after the version bump. Usual red gates:
  version stamps (`lane_sweep_report_timing_free.json` pins `code_version`, Pareto
  rows embed it, `test_bench_web` pins every browser run) and the coreforge census
  (`capi/Cargo.toml`, `srv/rust/Cargo.toml`, three docs frontmatter versions);
  `npm run doctor` catches the census. Fold `changelog.d/` fragments into a dated,
  non-empty `CHANGELOG.md` section (release notes refuse `[Unreleased]`) and
  regenerate release ledger and live-frame files before tagging;
  `scripts/check_release.py` and `npm run releases:check` guard version surfaces.
  Native zero-width path needs WAL `_PACK_SMALL` start at 0 (`encode_record` covers
  0-64 though DB refuses `dim=0`). macOS runners stall intermittently with
  `runner_name: ""` and zero steps; rerun the job.
- **PR hygiene (#186):** after opening a PR, confirm the pushed head contains the
  new files; a failed `git push -q` plus an already-merged head produced an empty
  squash merge. Never commit a task on local `staging`; branch first.
- **Vant interop:** Vant defines Shamir shard records and carrier lanes, not an
  envelope; `MYCE1` stays Mycelium's envelope and shares copy Vant's shard
  record. Synmergia is on Godot 4.7, so games pins 4.7 and Unity/Unreal wait
  behind the `myc_*` C ABI.
- **Negative results stay negative** unless a new measurement beats the receipt:
  export without reload (`T324-SQL-0MMY0`, fit precision differs; T326); 32-shard
  vector routing (T233); `NOT IN` complement walks and key `IN` sweeps past ~30%
  coverage (`labs/data/sql_key_lists_t307.json`, T307); partial AND pushdown's
  dropped-conjunct variant (T434); covering-prefix windowed count (T341).
- **SQL rules:** undeclared key-order ties follow storage-key text order;
  `LIMIT` pushes into a scan only when one scanned row is one output row;
  pushed filters must match SQL null semantics; `Engine(dialect=...)` measures
  non-SQLite rules; `Engine(transaction, ...)` is unsupported, use
  `BEGIN`/`ROLLBACK`.
- **Soak:** local 24-hour soak state lives in untracked `.soak-24h/` (PID, log,
  state, receipt). Resume with the `--resume` command in `docs/SOAK.md`; do not
  commit or delete `.soak-24h/`.
- **Lanes and keys:** high-recall lanes (T273-T289, including T289) are opt-in
  `e8-hp`/`e8-e8` at 6+10, 6+14, and 6+16; defaults stay `packed-residual-e8` 6+5.
  SQL key reads (T280-T290, T296-SQL-MYVJM, T297) cover composite/prefix keys,
  `LIKE`/`GLOB` prefixes, key-ordered pages, reverse key walk, `min`/`max`/group
  counts from the index, and `DISTINCT ... LIMIT` early stop; details in
  `docs/SQL.md` and `labs/TASKS.md`. Python and
  `web/functions/api/lanes/_lane.js` must agree on canonical hashes; keep
  `canonicalJson` recursive (nested keys sorted).
- **Rust core:** `crates/mycelium-core` holds codecs, CRC-32, `MYCS3`/`MYCS4`/
  `MYCD3`, WAL, manifests, quantize, and nearest-L2; it has no SQL. Keep
  `serde_json`'s `float_roundtrip` feature; without it manifest floats can differ
  from Python by one ULP. `labs/PRD_REPO.md` records `mycelium-sql` as deferred.
  Local native parity: install `mycelium-db-native` in a venv and run
  `tests/test_wal_native.py` and `tests/test_native_bridge.py`.
- **Older workspace notes** (Vant axolotl path, Hypha brain restore, old suite
  counts) are superseded; use the current commands in this file.
