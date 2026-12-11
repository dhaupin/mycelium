# mycelium

[![test](https://github.com/dhaupin/mycelium/actions/workflows/test.yml/badge.svg)](https://github.com/dhaupin/mycelium/actions/workflows/test.yml)
[![release](https://github.com/dhaupin/mycelium/actions/workflows/release.yml/badge.svg)](https://github.com/dhaupin/mycelium/actions/workflows/release.yml)

**Explorations in 4D geometry, toward a new kind of store.**

**0.1.0 research preview** · [Creadev.org](https://creadev.org)

Public package name: **`mycelium-db`** on PyPI and npm. The Python import stays
`mycelium`. License: **MIT**.

Mycelium asks whether 4D geometry can become a useful storage primitive: a
decodable vector code, a portable snapshot, a lane program, and a small database
that can move between Python and Node without a service in the middle.

This README is the lander. The deeper docs are routed below.

## Start here

| If you are… | Read this |
| --- | --- |
| Seeing the product | **[mycelium.creadev.org](https://mycelium.creadev.org)** — home, hobbyist/developer/agent lanes, and the proof pages |
| A human trying it or contributing | **[HUMANS.md](HUMANS.md)** — architecture, quick start, T36 operations, repo map |
| An AI coding agent | **[AGENTS.md](AGENTS.md)** — conventions, commands, persistent memory |
| Deploying or releasing | **[DEPLOY.md](DEPLOY.md)** — Pages, Functions, KV, release flow |
| Choosing a host or fallback | **[docs/HOSTS.md](docs/HOSTS.md)** — canonical, direct Pages origin, shard CORS |
| Looking for product intent | **[labs/PRD.md](labs/PRD.md)** |
| Looking for the work queue | **[labs/TASKS.md](labs/TASKS.md)** |
| Looking for evidence | **[docs/FINDINGS.md](docs/FINDINGS.md)**, [labs/LAWS.md](labs/LAWS.md) |
| Looking for codec lanes | **[docs/LANES.md](docs/LANES.md)**, [labs/CODEC_SEARCH.md](labs/CODEC_SEARCH.md) |
| Looking for byte formats | **[docs/FORMAT.md](docs/FORMAT.md)** — `MYCS3`, `MYCD3`, packed codes, checksums |
| Looking for the shard contract | **[docs/SHARDING.md](docs/SHARDING.md)** |
| Running the database from a shell | **[docs/CLI.md](docs/CLI.md)** — commands, JSON, exit codes |
| Looking for lane promotion | **[docs/PROMOTION.md](docs/PROMOTION.md)** |
| Looking for the lane vote packet | **[docs/VOTES.md](docs/VOTES.md)** — roles, COI, ballot, quorum |
| Looking for lane migration | **[docs/MIGRATION.md](docs/MIGRATION.md)** |
| Looking for browser compute | **[docs/BROWSER_COMPUTE.md](docs/BROWSER_COMPUTE.md)** |
| Looking for changes | **[CHANGELOG.md](CHANGELOG.md)** |
| Contributing or reporting a vulnerability | **[CONTRIBUTING.md](CONTRIBUTING.md)**, **[SECURITY.md](SECURITY.md)**, **[GOVERNANCE.md](GOVERNANCE.md)** |

## What this is

Three layers, one thread:

1. **Geometry lab** — duoprisms, Penrose tilings, 4-polytopes, D4/E8 lattices.
2. **Codec/store** — fixed-width codes, portable snapshots, deltas, WAL,
   exact/ANN search.
3. **Lane/shard program** — measured codec lanes, a Pareto leaderboard, a
   data-only submission path, and a local shard contract for future scale.

The store is real and wired end to end: Python writes, Node reads and writes,
`MYCS3` snapshots are checksummed, `MYCD3` deltas replay, and a local
`ShardedDB` routes keys and merges global top-k.

## Current state

- **Done:** T1–T78, including D4/E8 codecs, WAL/deltas, portable
  snapshots, lane leaderboard, community worker, edge guards, local shards,
  portable shard fanout, a real-corpus holdout frontier, a local browser lab,
  a clean package vertical slice, a one-writer DB contract, payload-filtered
  search across Python and Node, an in-memory payload index for equality
  filters, ordered and negative payload-index candidates, key-ordered
  scan/pagination, conditional writes/batch delete, partial updates, prefix
  deletion/clear, batch reads, atomic mixed write batches, filtered counts,
  deletion and payload updates, key-range reads, deletes, payload updates,
  bounded counts, sharded counts, Node snapshot creation, explicit compaction,
  Node read/write parity, cross-runtime codec width validation, a release lane
  for PyPI and npm with provenance, and the product/marketing site refresh.
- **Hosts:** canonical `mycelium.creadev.org`; direct Pages origin
  `mycelium-pub.pages.dev` remains reachable as a fallback. See
  **[docs/HOSTS.md](docs/HOSTS.md)**.
- **Live:** T36 production Pages deploy with the `MYCELIUM_LANE_EDGE_KV`
  binding. `mycelium.creadev.org/api/lanes/receipts` reports `status: ready`,
  `kv_bound: true`. The staging preview reports `degraded` because the current
  Pages UI exposes no Preview binding; preview is optional.
- **Next:** the first registry bootstrap for `mycelium-db` and
  `mycelium-core`, then T42 real votes/sign-off and the T52 roster. T44 is done:
  production receipt store, smoke, and disabled/enabled kill-switch drill all
  pass. CI is green on `staging` and `main`, including native wheels on Linux,
  macOS, and Windows and a packed-npm-tarball smoke test.

## Use it

```bash
pip install -e .
python -m examples.quickstart
```

```python
from mycelium import MyceliumDB

with MyceliumDB.open("demo.npz", dim=64, compact=True, auto_flush=False) as db:
    db.put_many(keys, vectors, payloads)
    hits = db.search(query, k=10)
    db.export_portable("demo.mycs")
```

The installed path is deliberately small: `MyceliumDB`, `MyceliumKV`, and
`LaneSpec`. The frontier and browser lab stay outside it. The DB contract is
in [docs/DB.md](docs/DB.md): one writer, context-managed close, WAL replay,
checksummed export. See [docs/PACKAGE.md](docs/PACKAGE.md) for the package bar.

The same surface is available from a shell:

```bash
mycelium init demo.npz --dim 64
mycelium put-many demo.npz --file batch.jsonl
mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 --json
mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --where '{"bucket": 2, "score": {"$gte": 0.5}}' --json
mycelium export demo.npz demo.mycs
mycelium verify demo.mycs
```

Commands, stable JSON schemas, and exit codes are in
[docs/CLI.md](docs/CLI.md).

## Quick start (research tree)

```bash
pip install -e ".[dev,plot,experiments]"

python -m experiments.package_vslice              # installed package slice
python -m experiments.sharded_portable         # Python export + Node fanout
python -m http.server -d web/dist 8000        # open /lab.html for the local lab
python -m experiments.lane_sweep               # E8/D4 Pareto sweep
python -m experiments.build_web                # static site in web/dist/
python -m http.server -d web/dist 8000         # open the local site
python -m pytest -q
node --test tests/lane_edge.test.mjs
```

Full setup, commands, and the T36 operations live in **[HUMANS.md](HUMANS.md)**.

## Selected results

- Duoprism intersections double polygon sides under half-step rotations
  (`{p}x{q}` → `{2p}x{q}`), verified on 120 cases.
- D4 quantization is exact in the tested cells and beats Z⁴ by 8.6% at equal
  density.
- Packed E8 6+5 uses **93 bytes/vector** at MSE 8.1e-05 on the fixed corpus.
- The lane sweep found **15 Pareto lanes** from 56 candidates.
- Local 4-shard search preserves **recall@10 1.0**; portable Node fanout keeps
  **top-1 exact** at recall@10 0.9958 against the source vectors.
- Real 20 Newsgroups holdout: D4 6-bit **92.9%** at 48 B, E8 6+5 **96.8%** at
  93 B, E8 7+5 **97.4%** at 101 B; 22 Pareto lanes.
- Promotion dry run: **13 keep / 11 promote** simulated; advisory, `binding: false`.
- Browser lab: **56 lanes**, **1–1000 runs**, **20 Pareto** in a single 394 ms run; no upload path.

The full evidence, negative results, and reproduce commands are in
`docs/FINDINGS.md`, `labs/LAWS.md`, and `labs/EXPERIMENTS.md`.

## Repository map

```text
.agents/agents/       reusable lane-scout, break-hunter, vant-bridge agents
mycelium/geometry/   polytopes, duoprisms, Penrose, cut-and-project, SO(4)
mycelium/lattice/    D4 quantization, integer keys, cell offsets
mycelium/store/      codecs, indexes, WAL/deltas, LaneSpec, sharding
mycelium/viz/        self-contained 2D/4D viewers
examples/            installed-package quickstart
experiments/         reproducible benchmarks + static site builder
web/dist/            committed static site (Cloudflare Pages ready)
web/functions/       bounded Pages Function edge validator
tests/               Python + Node tests
docs/                findings, lanes, sharding, DB/package/subagent contracts
labs/                PRD, tasks, laws, decisions, reports, lane program
```

## Ground rules

- **Data, not code.** Community lane submissions never execute submitted code.
- **Portable by default.** A snapshot should survive a language boundary.
- **Measured, not asserted.** Claims live with reproduce commands and negative
  results stay.
- **One active task.** `labs/TASKS.md` is the queue; the PRD is intent.
- **No hidden services.** The static site stays deployable; edge is validation
  only.
- **Package first.** Research results do not excuse a slow or bloated installed
  package. See [docs/PACKAGE.md](docs/PACKAGE.md).
- **DB semantics are pass/fail.** One writer per path, close flushes, closed
  errors, WAL replay, and checksummed exports are not optional. See
  [docs/DB.md](docs/DB.md).
- **MIT, no CLA.** Contributions are accepted under the MIT license; use
  `git commit -s` for DCO sign-off. See [CONTRIBUTING.md](CONTRIBUTING.md) and
  [SECURITY.md](SECURITY.md).
