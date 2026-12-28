# HUMANS.md

A human-first on-ramp for **mycelium**. The [README](README.md) is the lander,
[AGENTS.md](AGENTS.md) is the agent contract, and [DEPLOY.md](DEPLOY.md) is the
operator runbook. This file is the missing middle: what to read, what is real,
what is blocked, and how to help without guessing.

Mycelium is a local-first vector database built on lattice quantization,
portable codes, and one collection API across local and sharded handles. The
geometry research stays in the repository as evidence; the installed package is
the product.

## Read in this order

1. [README.md](README.md): the one-screen lander.
2. **HUMANS.md**: this orientation.
3. [docs/CODEC_PROPOSALS.md](docs/CODEC_PROPOSALS.md): find and submit a codec
   or lane. Start here if you want to help with codecs.
4. [docs/FINDINGS.md](docs/FINDINGS.md): what has actually been measured.
5. [docs/PROMOTION.md](docs/PROMOTION.md): lane promotion and the T41 dry run.
6. [docs/BROWSER_COMPUTE.md](docs/BROWSER_COMPUTE.md): opt-in browser compute contract.
7. [labs/PRD.md](labs/PRD.md): product intent, runtime modes, and non-goals.
8. [labs/PRD_RUNTIMES.md](labs/PRD_RUNTIMES.md) and
   [labs/PRD_SCALE.md](labs/PRD_SCALE.md): runtime family, scale tiers, and
   reliability gates.
9. [labs/TASKS.md](labs/TASKS.md): current work queue and handoff.
10. [docs/SUBAGENTS.md](docs/SUBAGENTS.md): the three parallel agents and their rules.
11. [AGENTS.md](AGENTS.md): if you are an AI coding agent.
12. [DEPLOY.md](DEPLOY.md): if you are deploying or releasing.
13. [docs/PUBLISHING.md](docs/PUBLISHING.md): if you are publishing npm, PyPI, or crates.

## What is real today

- **Geometry:** duoprisms, intersections, Penrose tilings, regular 4-polytopes,
  projections, D4/E8 cell logic.
- **Store:** `MyceliumKV` and `MyceliumDB` with flat, D4, D4-PQ, E8-PQ, IVF,
  E8-IVF, and optional faiss HNSW graph indexes; WAL, compact snapshots, batch
  puts/deletes, transactions, branches, backups, and one-way local replication.
- **Portability:** `MYCS3` checksummed snapshots, `MYCS4` section directories
  and range reads, `MYCD3` delta journals, Python read/write, Node read/write.
- **Service surfaces:** PostgreSQL-wire and MySQL-wire SQL subsets with L1
  writes and prepared statements, SQLite/D1 grammar with embedded and HTTP
  connectors, a PostgREST-style read slice, and a JSON HTTP API with scoped
  bearer auth.
- **Lanes:** versioned data-only `LaneSpec` with `SearchSpec` and a
  public/private publication scope, fixed-corpus sweep, real-corpus holdout
  sweep, Pareto leaderboard, validator, community worker. `mycelium forage`
  runs a pinned grid into data-only receipts, signs them, lists official pools,
  and shows local work and the colony device roster; colony commands sync over
  a Gistory chain through env-held credentials. `mycelium forage symbiont`
  lends idle cycles locally by default. See [docs/FORAGE.md](docs/FORAGE.md) and
  [docs/SYMBIONT.md](docs/SYMBIONT.md).
- **Edge:** a bounded Pages Function validator with cooldown and denylist.
- **Shards:** deterministic SHA-256 key routing, vector routing with separate
  per-shard `index_nprobe`, per-shard snapshots, checksummed manifest, exact
  global top-k fanout with optional `search_workers`, index-only graph handles
  via `load_vectors=False`, portable `MYCS3` export, and a Node fanout reader.
- **Browser lab:** local opt-in D4/E8 sweep in a Web Worker; 56 default lanes
  plus 6 opt-in high-recall lanes (62 total), 1-1000 runs, no upload path.
  Synthetic 100% is not a real-corpus result.
- **Package:** `MyceliumDB`, `MyceliumKV`, `LaneSpec`, and `SearchSpec` import
  without research code. On the T45 512x64D slice: 0.35 ms open, 12.0 ms batch
  put, 0.092 ms search, 265.9 ms first compact flush, and 37.3 ms export. The
  flush includes fitting and encoding every vector.
- **Registries:** the published release is live on npm, PyPI, and crates.io;
  the release ledger tracks the latest cut and marks each registry behind
  until it is tagged and published. Native PyPI carries Linux x86_64, Linux
  aarch64, macOS arm64, and Windows x86_64 wheels. npm and both PyPI projects carry provenance
  attestations. The bootstrap upload remains untagged. The site's
  [`/releases`](https://mycelium.creadev.org/releases) page reads the current
  versions from the registries instead of repeating them by hand.
- **DB contract:** one local writer per path, context-managed close, iteration,
  closed-state errors, WAL replay, checksummed export.

Not yet: network shards, multi-writer replication, consensus, cross-shard
transactions, and online rebalancing. Local one-way replication and an HTTP
target exist; they are not a distributed cluster.

## Find or submit a codec

Start with [docs/CODEC_PROPOSALS.md](docs/CODEC_PROPOSALS.md). Ask one question:
does the idea need new bytes or a new decoder?

- **New parameters on a registered codec:** run
  `python -m experiments.lane_worker --lane <lane-id> --output /tmp/lane-result.json`,
  check it with `experiments.lane_submit --result /tmp/lane-result.json`, and
  open an issue with `.github/ISSUE_TEMPLATE/lane_result.md`.
- **A new codec, kernel, transform, or fit:** start from
  `labs/data/algo_submission_example.json`, run
  `python -m experiments.algo_arena --check-submission /tmp/proposal.json`, and
  open an issue with `.github/ISSUE_TEMPLATE/codec_proposal.md`.

A JSON submission never runs code, and a proposal is not a lane. A new codec
enters as an opt-in pilot after review, golden fixtures, Node parity, and
fail-closed tests; the default lane changes only through
[docs/PROMOTION.md](docs/PROMOTION.md) and a release. Outside contributors do
not invent a task key.

## Run parallel agents

Mycelium runs on **OpenHands Cloud Canvas** at
[app.all-hands.dev](https://app.all-hands.dev): each conversation is a visible
sandbox with the repo checked out, and there is no hidden local worker. The
three reusable agents in `.agents/agents/` are `mycelium-lane-scout` (shapes,
lanes, Pareto sweeps), `mycelium-break-hunter` (DB/WAL/snapshot/lock/shard
failures), and `mycelium-vant-bridge` (Python/Node/Vant parity).

1. Start one conversation per agent on `dhaupin/mycelium`, base `staging`.
2. Use a self-contained prompt with one bounded task; start from the template
   in [docs/SUBAGENTS.md](docs/SUBAGENTS.md).
3. Give the agent its own branch (`scout/...`, `hunter/...`, `vant/...`), no
   `main` access, no force-push, and no merge. It opens a PR to `staging`.
4. Review the PR, run the relevant tests, then merge. Agents never merge.

Rules: at most three concurrent agents, one per branch prefix; no secrets in
prompts, commits, or reports; synthetic 100% recall and `verification:false`
receipts are not evidence; if auth fails, the agent commits and reports the
push/PR command. The launch contract and API form are in [AGENTS.md](AGENTS.md).

Good first tasks: a lane scout picks one untested parameter on a registered
codec and submits the result; a break hunter kills a process after an fsynced
WAL append and checks reopen recovery; a Vant bridge exports 7+5 `MYCS3`, reads
it in Node, and compares codec, checksum, count, and top-k.

## Try it

Installed package:

```bash
pip install mycelium-db
npm install mycelium-db
cargo add mycelium-db
```

From a checkout, `pip install -e .` and `python -m examples.quickstart` run the
same code plus the research tree. The package bar is in
[docs/PACKAGE.md](docs/PACKAGE.md): clean import, no research modules, and a
competitive default lane. The DB contract is in [docs/DB.md](docs/DB.md): one
writer, context-managed close, WAL replay, and checksummed export.

For research and tests, install `.[dev,plot,experiments]` and run
`python -m experiments.package_vslice`, `python -m experiments.sharded_db`,
`python -m experiments.lane_sweep`, or `python -m pytest -q`. Full install and
CLI steps are in [docs/INSTALL.md](docs/INSTALL.md) and
[docs/CLI.md](docs/CLI.md).

## Deploy the site

The public site is a coreforge 1.11.3 React build. Cloudflare Pages uses `web`
as the project root, `npm run build` as the build command, and `dist` as the
output directory; docs deploy through `.github/workflows/docs-deploy.yml` to
`https://docs.creadev.org/mycelium`. From a checkout: `npm ci`, `npm ci --prefix
web`, `npm run build`, `npm run doctor`, and
`python -m pytest -q tests/test_web_contract.py`. The edge validator and KV
binding are live; the operator checklist, production smoke, and kill-switch
drill are in [DEPLOY.md](DEPLOY.md#3-t36-preflight-and-deploy). Do not hand-edit
`web/dist`.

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
`MYCS3` and a Node fanout reader; it does not add network key-hash shards.
Vector-aware shards and bounded remote `MYCS4` readers are separate contracts.

## Contributing

- For a codec or lane idea, start with
  [docs/CODEC_PROPOSALS.md](docs/CODEC_PROPOSALS.md). It has both tracks, the
  exact commands, and what happens after you submit.
- The maintainer flow is direct: commit to `staging`, fast-forward `main`, push
  both. No PR is required for maintainer commits.
- External contributors and subagents open a PR to `staging`; external
  contributors should open an issue first and keep changes small and measured.
  Outside contributors do not invent a task key; use your own report filename
  and a maintainer assigns a key when the work lands.
- Lane submissions are **data only**. Do not add dynamic code execution, `eval`,
  or an unreviewed decoder.
- Add a reproduce command for every claim. Negative results stay.
- Add an AI-disclosure line to content posted to external services on behalf of
  the project.
- Never commit secrets; use environment variables for Cloudflare and GitHub.

## Repo map

See the [README repo map](README.md#repository-map). The short version:
`mycelium/` is the package (geometry, lattice, store, viz), `mycelium_ext/`
the optional adapters/connectors/`/srv`, `experiments/` the benchmarks,
`web/` the coreforge site source and edge function, `docs/` the guides, and
`labs/` the PRDs, tasks, laws, decisions, and reports.

## Current status

- **Release:** the published release is live on npm, PyPI, native PyPI (four
  wheels), and crates.io; the generated
  [release ledger](https://mycelium.creadev.org/releases) shows when the latest
  cut reaches each registry. `python scripts/check_published.py` is the source
  for published versions.
- **Default lane:** `packed-residual-e8` 6+5 remains the default. Roster
  collection is open at `/community` with 0 of 4 seats confirmed; ballots stay
  closed until four real people fill the seats.
- **Tests and CI:** Python with and without the native wheel, the SQL corpora,
  Node, Rust, the site build and contract checks, and clean installs of the npm
  and Python packages.
- **Next open work:** the S7 site/operations pilot, codec proposals, and the
  community roster. See [labs/TASKS.md](labs/TASKS.md) and
  [labs/PRD_INDEX.md](labs/PRD_INDEX.md).

The runtime family includes a site/operations profile for on-prem,
business-backend, factory-floor, and automation deployments. It is a profile
over the same engine, not a second database. Do not turn a scale receipt into a
universal million-scale claim, and do not make a safety-certification claim.
