# HUMANS.md

A human-first on-ramp for **mycelium**. The [README](README.md) is the lander,
[AGENTS.md](AGENTS.md) is the agent contract, and [DEPLOY.md](DEPLOY.md) is the
operator runbook. This file is the missing middle: what to read, what is real,
what is blocked, and how to help without guessing.

Mycelium is a new OSS project probing a deliberately strange question: can 4D
geometry, lattice quantization, and portable codes become a useful database
primitive? It is a research preview, not a drop-in vector database.

## Read in this order

1. [README.md](README.md) — the one-screen lander.
2. **HUMANS.md** — this orientation.
3. [docs/FINDINGS.md](docs/FINDINGS.md) — what has actually been measured.
4. [docs/PROMOTION.md](docs/PROMOTION.md) — lane promotion and the T41 dry run.
5. [docs/BROWSER_COMPUTE.md](docs/BROWSER_COMPUTE.md) — opt-in browser compute contract.
6. [labs/PRD.md](labs/PRD.md) — product intent, runtime modes, and non-goals.
7. [labs/PRD_RUNTIMES.md](labs/PRD_RUNTIMES.md) and
   [labs/PRD_SCALE.md](labs/PRD_SCALE.md) — runtime family, scale tiers, and
   reliability gates.
8. [labs/TASKS.md](labs/TASKS.md) — current work queue and handoff.
9. [docs/SUBAGENTS.md](docs/SUBAGENTS.md) — the three parallel agents and their rules.
10. [AGENTS.md](AGENTS.md) — if you are an AI coding agent.
11. [DEPLOY.md](DEPLOY.md) — if you are deploying or releasing.
12. [docs/PUBLISHING.md](docs/PUBLISHING.md) — if you are publishing npm, PyPI, or crates.

## What is real today

- **Geometry:** duoprisms, intersections, Penrose tilings, regular 4-polytopes,
  projections, D4/E8 cell logic.
- **Store:** `MyceliumKV` and `MyceliumDB` with flat, D4, D4-PQ, E8-PQ, IVF,
  and E8-IVF indexes; WAL, compact snapshots, batch puts/deletes.
- **Portability:** `MYCS3` checksummed snapshots, `MYCD3` delta journals, Python
  read/write, Node read/write.
- **Lanes:** versioned data-only `LaneSpec` with `SearchSpec` and a
  public/private publication scope, fixed-corpus sweep, real-corpus holdout
  sweep, Pareto leaderboard, validator, community worker.
- **Edge:** a bounded Pages Function validator with cooldown and denylist.
- **Shards:** deterministic SHA-256 key routing, per-shard snapshots,
  checksummed manifest, exact global top-k fanout, portable `MYCS3` export, and
  a Node fanout reader.
- **Browser lab:** local opt-in D4/E8 sweep in a Web Worker; 56 lanes, 1–1000
  runs, no upload path. Synthetic 100% is not a real-corpus result.
- **Package:** `MyceliumDB`, `MyceliumKV`, `LaneSpec`, and `SearchSpec` import
  without research code. On the T45 512x64D slice: 0.35 ms open, 12.0 ms batch
  put, 0.092 ms search, 265.9 ms first compact flush, and 37.3 ms export. The
  flush includes fitting and encoding every vector.
- **Registries:** 0.2.0 is live on npm, PyPI, and crates.io; native PyPI is
  live with all three wheels (Linux x86_64, macOS arm64, Windows x86_64). CI
  now builds a fourth Linux aarch64 wheel for the next release; until then it
  remains a source build. npm and both PyPI projects carry provenance
  attestations. 0.1.0 was the untagged bootstrap.
- **DB contract:** one local writer per path, context-managed close, iteration,
  closed-state errors, WAL replay, checksummed export.

Not real yet: network shards, multi-writer replication, consensus, cross-shard
transactions, and online rebalancing. Local one-way replication and an HTTP
target exist; they are not a distributed cluster.

## Run parallel agents on OpenHands Cloud Canvas

Mycelium is developed in the **OpenHands Cloud Canvas runtime** at
[app.all-hands.dev](https://app.all-hands.dev). A Canvas conversation is a
sandbox with the repo checked out. Parallel agents are normal visible
conversations; there is no hidden local worker.

There are three reusable project agents in `.agents/agents/`:

- `mycelium-lane-scout` — shapes, lanes, and Pareto sweeps.
- `mycelium-break-hunter` — DB/WAL/snapshot/lock/shard failures.
- `mycelium-vant-bridge` — Python/Node/Vant parity.

### Do it in Canvas

1. Open [app.all-hands.dev](https://app.all-hands.dev) and start a Mycelium
   conversation on `dhaupin/mycelium`.
2. Use `staging` as the base branch.
3. Start **one new conversation per agent**. Do not run two agents in one
   conversation; they need separate branches.
4. Paste a self-contained prompt. Start it with:
   ```text
   Repository: dhaupin/mycelium. Base branch: staging.
   Read .agents/agents/mycelium-lane-scout.md and follow it exactly.
   Create your own branch from staging named scout/<short-slug>.
   Do not touch main. Do not force-push. Do not merge.
   When finished, commit, push, and open a PR whose base is staging.
   Keep this run bounded: one hypothesis, one reproducible result, one PR.
   ```
5. Give it one bounded task, not "improve everything".
6. Watch the Canvas conversation. Each agent reports its branch and PR.
7. Review the PR yourself, run the relevant tests, then merge to `staging`.
   Agents never merge.

### Good first tasks

- Lane scout: compare default E8 6+5 against 7+5 and one D4 alternative on the
  real holdout; report bytes, MSE, recall, and latency.
- Break hunter: kill a process after an fsynced WAL append but before the first
  snapshot; verify reopen recovers or loses data.
- Vant bridge: export 7+5 `MYCS3`, read it in Node, and compare codec, checksum,
  count, and top-k.

### Rules

- At most three concurrent agents, one per branch prefix.
- No agent pushes to `main`, force-pushes, or merges.
- No secrets in prompts, commits, or reports.
- Synthetic 100% recall and `verification:false` receipts are not evidence.
- If auth fails, the agent commits and gives you the exact push/PR command.
- `AGENTS.md` has the API/automation form and review rules.

## Try it

Installed package:

```bash
pip install mycelium-db
npm install mycelium-db
cargo add mycelium-db
```

From a checkout, `pip install -e .` and `python -m examples.quickstart` run the
same code plus the research tree.

```python
from mycelium import DatabaseLockedError, MyceliumDB
```

The package bar is in [docs/PACKAGE.md](docs/PACKAGE.md): clean import, no
research modules, and a competitive default lane. The DB contract is in
[docs/DB.md](docs/DB.md): one writer, context-managed close, WAL replay, and
checksummed export.

Research tree:

```bash
pip install -e ".[dev,plot,experiments]"

python -m experiments.package_vslice
python -m experiments.sharded_db          # local 4-shard fanout
python -m experiments.sharded_portable    # Python export + Node fanout
python -m experiments.lane_sweep          # E8/D4 Pareto sweep
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5
python -m experiments.lane_submit --result labs/data/lane_worker_submission.json
npm ci && npm ci --prefix web && npm run build   # static site in web/dist/
npm run doctor                            # site doctor gates
python -m pytest -q
node --test tests/lane_edge.test.mjs
```

Then serve the site:

```bash
python -m http.server -d web/dist 8000
```

## T36 bind-up checklist

T36 production bind-up is complete. The edge code and production KV binding are
live; this checklist is the repeatable rebuild path. The full operator version
is in [DEPLOY.md](DEPLOY.md#3-t36-preflight-and-deploy).

### What you need

- Cloudflare account and the Pages project for this repo.
- Project name, account ID, and a Pages/Workers API token for CLI work.
- Permission to create and bind a KV namespace.
- Dashboard access for rate limiting / Bot Fight Mode.

Never commit the token. The automation environment has no `wrangler` install and
no Cloudflare credentials, so the production binding is done manually in the
dashboard.

### Bind it

1. Confirm the Pages project `mycelium-pub` (`mycelium-pub.pages.dev`) and
   attach the custom domain `mycelium.creadev.org`:
   - root directory `web`
   - production branch `main`
   - preview branch `staging`
   - build output directory `dist` (relative to `web`)
   - build command `npm run build`
   - `web/functions/` present beside the generated `web/dist/`
2. Create the KV namespace in the Pages project's account:
   ```bash
   npx wrangler kv namespace create MYCELIUM_LANE_EDGE_KV
   npx wrangler kv namespace list
   ```
3. Bind `MYCELIUM_LANE_EDGE_KV` under **Production** in the Pages dashboard:
   ```text
   Pages project -> Settings -> Bindings -> Add -> KV namespace
     variable name: MYCELIUM_LANE_EDGE_KV
     KV namespace:  MYCELIUM_LANE_EDGE_KV
   ```
   The namespace name and binding name are both `MYCELIUM_LANE_EDGE_KV`; the
   old `LANE_EDGE_KV` name is still accepted as a fallback.
   `web/wrangler.jsonc` is local-preview only and has no
   `pages_build_output_dir`, so Cloudflare does not make these dashboard fields
   read-only. Redeploy after adding the binding.
   Preview is optional. If the UI exposes a Preview environment, bind the same
   namespace there; otherwise `staging` reports `degraded` and stays
   isolate-local. Production does not depend on it.
4. Add a dashboard rate-limit rule for `/api/lanes/validate` (for example
   10 requests/minute/IP), and enable Bot Fight Mode if the free plan exposes
   it. Turnstile is optional.
5. Preview and production checks:
   ```bash
   npm ci && npm run smoke:edge
   npm run smoke:edge:prod
   npm run preview
   curl -i http://127.0.0.1:8788/api/lanes/validate
   curl -i -X POST http://127.0.0.1:8788/api/lanes/validate \
     -H 'content-type: application/json' \
     --data @labs/data/lane_worker_submission.json
   ```
   `smoke:edge:prod` checks live readiness, a bounded write, idempotency,
   readback, and a missing id. The `T44h` kill-switch drill passes for both
   states: set `LANE_GRID_ENABLED=false`, redeploy, run
   `npm run drill:edge:kill`, restore the variable, redeploy, and run
   `EXPECT=enabled npm run drill:edge:kill`.
6. Deploy: push `main` for a Git-integrated project, or from the repo root:
   ```bash
   npx wrangler pages deploy web --project-name <project-name>
   ```
7. Verify production:
   - `/api/lanes/validate` GET → `200`, `status: ready`
   - POST example → `200`, `status: measured`
   - second POST within 60s → `429` with `Retry-After`
   - body >64 KiB → `413`
   - non-JSON → `415`
   - `/lanes.html` still `200`

The edge only validates. It never runs the worker and never stores a submission
body. If the free-tier budget or abuse threshold is hit, disable the edge route
rather than exhausting the project.

## Why sharding is in the day-1 architecture

Sharding is not a day-1 feature for most projects. It is a day-1 *contract* here
because changing key routing, manifests, and query fanout after the web surface
and leaderboard exist is expensive.

The first contract is intentionally local:

- **Storage shard:** `sha256(key)[:8] % shard_count` owns a key.
- **Search partition:** IVF cells are vector-space search partitions, not shards.
- **Manifest:** per-shard counts and SHA-256; `ShardSpec` pins dim/count/hash.
- **Fanout:** every shard returns `k`; merge globally.

See [docs/SHARDING.md](docs/SHARDING.md). T38 exports portable per-shard
`MYCS3` and a Node fanout reader; it does not add network shards.

## Contributing

- The maintainer flow is direct: commit to `staging`, fast-forward `main`, push
  both. There is no PR requirement in the current repo.
- External contributors should open an issue first; keep changes small and
  measured.
- Lane submissions are **data only**. Do not add dynamic code execution, `eval`,
  or an unreviewed decoder.
- Add a reproduce command for every claim. Negative results stay.
- Add an AI-disclosure line to content posted to external services on behalf of
  the project.
- Never commit secrets; use environment variables for Cloudflare and GitHub.

## Repo map

| Path | What it is |
| --- | --- |
| `mycelium/geometry/` | polytopes, duoprisms, Penrose, cut-and-project, SO(4) |
| `mycelium/lattice/` | D4 quantization, integer keys, cell offsets |
| `mycelium/store/` | codecs, indexes, WAL/deltas, LaneSpec, sharding |
| `mycelium/viz/` | self-contained 2D/4D viewers |
| `experiments/` | reproducible benchmarks and static site builder |
| `site.config.js` | site identity and route table |
| `web/src/` | React pages and shell components |
| `web/public/` | static inputs, data, headers, redirects |
| `web/dist/` | generated site output; ignored |
| `web/functions/` | bounded Pages Function edge validator |
| `tests/` | Python and Node tests |
| `docs/` | findings, lanes, sharding |
| `labs/` | PRD, tasks, laws, decisions, reports, lane program |

## Current status

T152/T154 are the current handoff: the community audit ladder wraps the S0
scale and S5 soak harnesses, and `solve --jobs` runs the existing data-only lane
worker. The 24-hour soak and SIFT 1M profile are opt-in; they are not init
defaults. Reference SIFT 100k/1M receipts are in `labs/data/audit/`.

The earlier work is also live: S0/S1 scale receipts, T39/T40 real holdout
frontier, T43 browser lab, T44/T44h production edge and kill-switch drill,
T54 succession proof, C1 community store, and T141-T145 storage/query work.
T42/T52 still need a real roster and real ballots; the default lane remains
packed-residual-e8 6+5.

The runtime family includes a site/operations profile for on-prem,
business-backend, factory-floor, and automation deployments. It is a profile
over the same engine, not a second database. No million-scale or
safety-certification claim is allowed before the scale evidence exists.
