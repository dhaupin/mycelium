# mycelium

[![test](https://github.com/dhaupin/mycelium/actions/workflows/test.yml/badge.svg)](https://github.com/dhaupin/mycelium/actions/workflows/test.yml)
[![publish](https://github.com/dhaupin/mycelium/actions/workflows/publish.yml/badge.svg)](https://github.com/dhaupin/mycelium/actions/workflows/publish.yml)
[![PyPI](https://img.shields.io/pypi/v/mycelium-db)](https://pypi.org/project/mycelium-db/)
[![npm](https://img.shields.io/npm/v/mycelium-db)](https://www.npmjs.com/package/mycelium-db)
[![crates.io](https://img.shields.io/crates/v/mycelium-db)](https://crates.io/crates/mycelium-db)
[![Default lane](https://mycelium.creadev.org/data/live-frame-lanes.svg)](https://mycelium.creadev.org/lanes#live-frame)

**[Website](https://mycelium.creadev.org)** ·
**[Docs](https://docs.creadev.org/mycelium)** ·
**[npm](https://www.npmjs.com/package/mycelium-db)** ·
**[PyPI](https://pypi.org/project/mycelium-db/)** ·
**[crates.io](https://crates.io/crates/mycelium-db)** ·
**[Creadev.org](https://creadev.org)**

**A fast, safe, local-first vector database built on geometric codes.**

**MIT** · **[mycelium.creadev.org](https://mycelium.creadev.org)**

mycelium stores vectors as compact, decodable E8 and D4 codes. Python writes,
Node reads and writes, and one checksummed portable `MYCS3` snapshot moves
between them without a service in the middle. One collection API covers local,
sharded, vector-sharded, and portable handles.

Public package: **`mycelium-db`** on [npm](https://www.npmjs.com/package/mycelium-db),
[PyPI](https://pypi.org/project/mycelium-db/), and
[crates.io](https://crates.io/crates/mycelium-db). Python import: **`mycelium`**.
Node CLI: **`npx mycelium-db`** (or `mycelium-db` after a global install). Optional native Python wheel:
**`mycelium-db-native`**.

**[Start locally](https://mycelium.creadev.org/hobbyist)** ·
**[Build with the API](https://mycelium.creadev.org/developer)** ·
**[See the receipts](https://mycelium.creadev.org/d4-store)**

## Properties

- **Fast and safe by default.** Exact flat search keeps one owned contiguous
  vector matrix and cached norms. Filtered search, scans, counts, and updates
  prefilter through the payload index before ranking. Vectors and payloads are
  copied at API boundaries, journals roll back failed appends, and restore uses
  a crash-safe marker.
- **One flexible collection API.** `open_collection()`, `Collection`,
  `search`, `search_batch`, `count`, and `scan` work across local,
  key-sharded, vector-sharded, and portable handles. Python and Node read and
  write all six registered codecs, and Node saves a loaded `MYCS4` file as a
  valid `MYCS3` manifest.
- **Codes you can decode.** Every stored vector has a deterministic decoder and
  a measured error budget. Compact lanes are lossy: the decoder returns the
  quantized vector, not the original float32 input. No opaque embedding blob and
  no vendor-only index format.
- **Portable by default.** A checksummed `MYCS3` snapshot is the interchange
  format. Python and Node read the same bytes, with the same keys and payloads.
- **A measured frontier, not a magic index.** E8, D4, residual, and packed lanes
  are measured on bytes, MSE, recall, and latency. The default lane is explicit
  and can be replaced.

## Pick your lane

One engine, three surfaces. The core does not fork by audience; the vocabulary,
defaults, and on-ramp do.

| Lane | What it is | Start |
| --- | --- | --- |
| **Hobbyist** | Compact search with one default lane. No codec tuning and no benchmark setup. | [Start here](https://mycelium.creadev.org/hobbyist) |
| **Developer** | Choose a lane, prove it on your corpus, and ship Python or Node without rewriting stored bytes. | [Build with it](https://mycelium.creadev.org/developer) |
| **Agent** | Deterministic commands, stable identifiers, explicit exit codes, and no interactive prompts. | [Automate it](https://mycelium.creadev.org/agent) |

## How it works

1. **Encode.** A vector is quantized to a compact E8 or D4 code. The code has a
   deterministic decoder and a measured error budget.
2. **Snapshot.** The code, manifest, and fitted parameters become one
   checksummed `MYCS3` file. Deltas append to a `MYCD3` journal.
3. **Search.** A query is encoded the same way, candidates come from the code or
   an index, and the decoded candidates are reranked with exact float32
   distance. That is not exact original-vector recall.

## Measured holdout

The public holdout is 20 Newsgroups LSA. Recall is against exact brute force,
not a synthetic self-hit. These are lane receipts on one corpus, not universal
ranking claims.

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

Generated from [labs/data/lane_default.json](labs/data/lane_default.json) and [labs/data/lane_real_report.json](labs/data/lane_real_report.json). Raw frame: [live-frame.json](web/public/data/live-frame.json).
<!-- live-frame:lanes -->

[Open the full lane leaderboard](https://mycelium.creadev.org/lanes) ·
[Read the benchmark receipts](https://mycelium.creadev.org/d4-store).

## Performance receipts

These are historical receipts from the named harnesses, not current promises.
The benchmark gate is in [docs/BENCHMARK.md](docs/BENCHMARK.md).

On a 512 × 64D package slice: open 0.35 ms, 512-vector batch put 12 ms, warm
search 0.09 ms, export 37 ms. A cold import takes about 121 ms and the first
compact flush about 266 ms; the flush includes fitting and encoding every
vector.

On synthetic 64D clustered data, the D4 IVF index reaches **99.85% recall@10 at
0.30 ms/query** at 10k vectors, versus 1.14 ms for brute force. At 40k vectors
it holds **98.8% at 0.71 ms**, versus 5.64 ms for brute force. These are one
local core's receipts; results vary by host and corpus.

We are not yet claiming a win against mature ANN systems at million-vector
scale. The S2 first slice adds fair-tuned FAISS, pgvector, and Qdrant baselines
on SIFT1M. FAISS flat is 6.7x faster than the S2 Python flat path at the same
recall; Mycelium's snapshot is 3.4x smaller. Qdrant reaches 0.967 recall at
1.14 ms p50 and pgvector 0.973-0.975 at 4.53-5.39 ms. T138's `auto` profile
selected E8-IVF at 1M: 0.971 recall at 3.38 ms p50 and
5.96 ms p99 direct, or 19.47 ms p99 through the HTTP service at concurrency 4.
Later T141-T145 receipts are in `labs/data/`; they do not turn this into a
universal claim.
See [scale & baselines](https://mycelium.creadev.org/scale) and
[labs/reports/S2_BASELINES.md](labs/reports/S2_BASELINES.md).

## Use it

Requires Python 3.11+ or Node 20+.

```bash
pip install mycelium-db        # Python
mycelium --version             # first command: confirms the CLI is on PATH
npm install mycelium-db        # Node
cargo add mycelium-db          # Rust; library crate is mycelium_core
```

First query in Python (writes `notes.npz` and `notes.mycs`):

```python
import numpy as np
from mycelium import MyceliumDB

vectors = np.array(
    [[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8],
     [0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1]],
    dtype=np.float32,
)

with MyceliumDB.open("notes.npz", dim=8, compact=True) as db:
    db.put_many(
        ["note-a", "note-b"],
        vectors,
        [{"title": "Alpha"}, {"title": "Beta"}],
    )
    hits = db.search(vectors[0], k=2)
    for hit in hits:
        print(hit.key, hit.distance, hit.payload)
    db.export_portable("notes.mycs")
```

From source instead:

```bash
git clone https://github.com/dhaupin/mycelium.git
cd mycelium
pip install -e .
python -m examples.quickstart
```

A lane can stay local until its owner releases one export:

```bash
mycelium init private.npz --dim 64 --lane-visibility private
mycelium export private.npz private.mycs --release-lane
```

Node reads `notes.mycs` from the Python query (after `npm install mycelium-db`):

```bash
npx mycelium-db search notes.mycs \
  --vector "[0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8]" --k 2 --json
```

Signed receipts and colony sync need the optional `forage` extra. The
published wheel predates those commands, so install them from a checkout (see
above): `pip install -e ".[forage]"` (see [docs/FORAGE.md](docs/FORAGE.md)).

The core path is `MyceliumDB`, `MyceliumKV`, `Collection`, `LaneSpec`, and
`SearchSpec`. The frontier and browser lab stay outside it. See
[docs/API.md](docs/API.md) for the public surface and
[docs/UPGRADING.md](docs/UPGRADING.md) for compatibility rules. The DB contract
is in [docs/DB.md](docs/DB.md); the package bar is in
[docs/PACKAGE.md](docs/PACKAGE.md).

## Extend

The core package stays small because optional surfaces live in a separate
`mycelium_ext` package: `mycelium_ext/adapters/` for semantics and dialects,
`mycelium_ext/connectors/` for protocols and transports, and
`mycelium_ext/srv/` for typed sidecar functions. `import mycelium` does not
import the extension package. The contracts and JSON schemas are in
[docs/EXTENSIONS.md](docs/EXTENSIONS.md); the gate is
`python scripts/check_extensions.py`.

- [Adapter contract](docs/ADAPTERS.md)
- [Connector contract](docs/connector-contract.md)
- [`/srv` and EFI](docs/SRV.md)
- [Extension schemas](schemas/README.md)

## Help find a codec

You can submit a lane result or a codec idea without changing the default lane.
Start with [docs/CODEC_PROPOSALS.md](docs/CODEC_PROPOSALS.md).

- **New parameters on a registered codec:** run
  `python -m experiments.lane_worker --lane <lane-id> --output /tmp/lane-result.json`,
  then check it with `python -m experiments.lane_submit --result /tmp/lane-result.json`.
- **A new codec, kernel, transform, or fit:** start from
  `labs/data/algo_submission_example.json`, check it with
  `python -m experiments.algo_arena --check-submission /tmp/proposal.json`, and
  open an issue with the codec proposal template.

Submissions are data only. A new codec enters as an opt-in pilot after review,
tests, and Python/Node parity. The default lane changes only by the recorded
decision path and a release.

## What is real

**Shipping today**

- Python and Node read and write `MYCS3` snapshots; `MYCS4` adds a section
  directory and bounded range reads.
- `MYCD3` deltas replay puts and tombstones with CRC32.
- One-writer local DB with WAL, close-on-context, checksums, transactions,
  branches, backups, and one-way local replication.
- Payload filters, prefix/range reads, conditional writes, scans, and bounded
  counts.
- Optional `mycelium_ext` adapters, connectors, `/srv`, JSON HTTP server, and
  read-only replicas. The core `mycelium` package never imports it. SQL is one
  family: the engine lives in `mycelium_ext/adapters/sql/`; the PostgreSQL/MySQL
  wire doors and runner live in `mycelium_ext/connectors/sql/`. PostgreSQL-wire
  and MySQL-wire subsets support L1 writes and prepared statements; PostgreSQL
  adds `RETURNING`. PostgreSQL/MySQL/SQLite grammar adapters, shared
  `INSERT ... SELECT`, set operations, recursive CTEs, and read-only views,
  SQLite DDL and catalog surfaces, D1-style `/query` and `/execute`, a PostgREST-style
  `/rest/v1/{table}` read slice, and a JSON HTTP API with scoped auth are
  included.
- Local key-hash and vector-aware shards, optional parallel fanout
  (`search_workers`), read-only graph handles (`load_vectors=False`), bounded
  remote `MYCS4` readers, and a bounded browser lab.
- Pinned forays, official pools, and signed receipts: `mycelium forage run`
  writes data-only receipts per lane unit, `forage work` and `forage pools
  --dir` show local progress, and colony commands sync receipts over a Gistory
  chain with credentials held only in environment variables.
- Opt-in symbiont mode: `mycelium forage symbiont` lends a bounded sliver of
  idle cycles to a pinned public foray or official pool, locally by default or
  on a separate compute chain with `--publish`; it is reverse telemetry, not a
  background data collector.
- Lane-level public/private scope with `--lane-visibility` and a per-export
  `--release-lane` gate.
- A version-gated release lane for PyPI, native PyPI, npm, and crates.io OIDC.

**Not yet**

- Network shards, multi-writer replication, or consensus. Local one-way
  replication and an HTTP target exist; they are not a distributed cluster.
- Cross-shard transactions or online rebalancing.
- A managed service or hosted control plane.
- A general cost-based planner across every index. SQL vector search and
  payload pushdown work for the supported subset; the store still selects its
  index separately.
- Universal ranking claims: the frontier is corpus-specific.
- A confirmed community roster and votes. C1 stores roster, proposal, ballot,
  and receipt records in MyceliumDB and exports a read-only `MYCS3` snapshot
  for `/community`. Roster collection is open with 0 of 4 seats confirmed;
  ballots stay closed until four real people fill the seats. The T42/T52 packet
  keeps the single-maintainer decision to keep 6+5 (`community_vote=false`).

## From the geometry lab

mycelium started as a question about 4D geometry: can a lattice, a quasicrystal,
or the 600-cell become a useful storage primitive? The store is the part that
survived contact with benchmarks. The geometry notes, negative results, and
viewers are still public.

[Research notes](https://mycelium.creadev.org/research) ·
[Run the browser lab](https://mycelium.creadev.org/lab).

## Current state

- **Done:** main-thread work through T465, plus C1 and B1. The package, portable
  formats, lanes, community store, local shards, browser lab and arena, audit
  ladder, PostgreSQL/MySQL/SQLite dialects, release lane, and site are wired end
  to end. SQL compatibility through T465 and corpus counts are in
  [docs/SQL.md](docs/SQL.md): PostgreSQL 121/121, MySQL 107/107, SQLite 69/69.
  T234-T240 add bounded shard fanout, index-only graph handles, and
  `ShardedSearch`; the 32-shard vector routing probe is a measured negative for
  the next 10M build. The `fixed-128-lg` profile and the `mycelium forage` and
  colony CLI are in place. T428-T429 add CLI and navigation coverage tests, the
  forage page, and menu links for every site route. T438-T439 add official
  pools, symbiont mode, the `/pools` page, local views, and the colony roster.
  Research fork T10 remains open; T11 closed as a negative result. T228
  completed the 24-hour soak gate run (`49800274737`, 86,400.048 s, 4,182,770
  cycles, 403,635,305 operations, 0 errors).
- **Live:** [mycelium.creadev.org](https://mycelium.creadev.org) on Cloudflare
  Pages. The direct origin `mycelium-pub.pages.dev` remains a fallback. The
  coreforge 1.11.3 source builds 30 routes; the live site is
  [mycelium.creadev.org](https://mycelium.creadev.org) and docs are at
  [docs.creadev.org/mycelium](https://docs.creadev.org/mycelium). See
  [docs/HOSTS.md](docs/HOSTS.md) and [DEPLOY.md](DEPLOY.md).
- **Tests:** CI runs the Python suite with and without the native wheel, the
  SQL dialect corpora, the Node tests, the Rust workspace tests, the
  native-wheel builds, the site build and contract checks, and clean installs
  of the packed npm tarball and built Python wheel. Push runs are grouped by
  commit so a `staging`/`main` promotion does not queue duplicate builds; PR
  runs cancel superseded commits on the same branch.
- **Release:** the published release is live on npm, PyPI, and crates.io; the
  latest cut waits in the ledger until it is tagged and published;
  `mycelium-db-native` carries Linux x86_64, Linux aarch64, macOS arm64, and
  Windows x86_64 wheels. npm and both
  PyPI projects carry provenance attestations. The tag lane in
  `.github/workflows/publish.yml` is the release path; the public
  [release ledger](https://mycelium.creadev.org/releases) is generated from
  `CHANGELOG.md` and the registry APIs, so it does not repeat versions by hand;
  its `registry_checked_at` stamp moves only when registry facts change. Next:
  the S7 site/operations pilot. T42/T52 keeps 6+5; roster collection is open at
  `/community` and the lane_vote_nomination issue template cover a future
  four-seat vote.

## Docs

| If you are… | Read this |
| --- | --- |
| A human trying it or contributing | [HUMANS.md](HUMANS.md): architecture, quick start, operations, repo map |
| An AI coding agent | [AGENTS.md](AGENTS.md): conventions, commands, persistent memory |
| Deploying or releasing | [DEPLOY.md](DEPLOY.md): Pages, Functions, KV, Vant runtime, release flow |
| Publishing packages | [docs/PUBLISHING.md](docs/PUBLISHING.md): npm phone lane, PyPI, crates, OIDC, tag flow |
| Choosing a host or fallback | [docs/HOSTS.md](docs/HOSTS.md): canonical, direct Pages origin, shard CORS |
| Looking for product intent | [labs/PRD.md](labs/PRD.md) |
| Planning codec discovery or community contributions | [labs/PRD_CODEC_DISCOVERY.md](labs/PRD_CODEC_DISCOVERY.md): follow-ups 1-8 shipped; item 9 waits for real seats |
| Keeping docs claims current | [labs/PRD_LIVE_DOCS.md](labs/PRD_LIVE_DOCS.md): generated live stats frames and freshness hooks for docs, labs, and web islands |
| Choosing or promoting a codec lane | [labs/PRD_CODEC_STATUS.md](labs/PRD_CODEC_STATUS.md): declared frontrunner/deprecated status, multiple profiles, and public promotion records outside GitHub |
| Understanding the audience lanes | [labs/USER_FLOWS.md](labs/USER_FLOWS.md): hobbyist, developer, and agent vocabulary and shared marketing starter |
| Looking for runtime modes | [labs/PRD_RUNTIMES.md](labs/PRD_RUNTIMES.md): local, server, serverless, browser, site/operations |
| Looking for scale and benchmarks | [docs/BENCHMARK.md](docs/BENCHMARK.md): corpus, schema, exact ground truth; [labs/PRD_SCALE.md](labs/PRD_SCALE.md): tiers, p99/QPS, reliability; [S2 baselines](labs/reports/S2_BASELINES.md): SIFT1M FAISS table and negative results |
| Looking for a community audit | [docs/AUDIT.md](docs/AUDIT.md): run a 60 s smoke, 24 h soak, or SIFT 100k/1M profile on your own hardware |
| Looking for the work queue | [labs/TASKS.md](labs/TASKS.md) |
| Looking for evidence | [docs/FINDINGS.md](docs/FINDINGS.md), [labs/LAWS.md](labs/LAWS.md) |
| Finding or submitting a codec or lane | [docs/CODEC_PROPOSALS.md](docs/CODEC_PROPOSALS.md): pick a track, run the fixed-corpus check, open an issue or pull request |
| Looking for codec lanes | [docs/LANES.md](docs/LANES.md), [docs/CODECS.md](docs/CODECS.md), [labs/CODEC_SEARCH.md](labs/CODEC_SEARCH.md) |
| Using the optional graph lane | [docs/GRAPH.md](docs/GRAPH.md): faiss HNSW graph index, batch search, IVF list tuning |
| Looking for byte formats | [docs/FORMAT.md](docs/FORMAT.md): `MYCS3`, `MYCD3`, packed codes, checksums |
| Merging delta journals in git | [docs/GIT_DELTA.md](docs/GIT_DELTA.md): driver, replay order, duplicate counts |
| Running SQL over Mycelium | [docs/SQL.md](docs/SQL.md): PostgreSQL and MySQL wire, prepared statements, L1 writes, adapters/connectors, `INSERT ... SELECT`, set operations, recursive CTEs, read-only views, `LATERAL` and table functions, `ROWS FROM`, `VALUES` rows, grouping sets, named windows, locking clauses, temporary tables, JSON operators and `JSON_TABLE`, dialect string aggregates, SQLite catalog/`PRAGMA`, D1 HTTP, planner, `EXPLAIN` |
| Calling the PostgREST-style read API | [docs/POSTGREST.md](docs/POSTGREST.md): `/rest/v1/{table}` read slice, filters, ordering, limits |
| Planning encrypted or airgapped artifacts | [labs/PRD_ENCRYPTION.md](labs/PRD_ENCRYPTION.md): `MYCE1` sealed artifacts, key wrapping, client-side search |
| Planning game or real-time world state | [labs/PRD_GAMES.md](labs/PRD_GAMES.md): world, tick, action, heartbeat, checkpoint, replay; Godot slice and C ABI |
| Designing a new SQL dialect or connector | [labs/PRD_CONNECTORS.md](labs/PRD_CONNECTORS.md): engine adapters, connectors, connector x adapter matrix, `/srv` and typed EFI bridges |
| Running a sidecar or typed external function | [srv/CONTRACT.md](srv/CONTRACT.md): `/health`, `/call`, `/stop`, tokens, bounds, EFI registry |
| Calling Mycelium over HTTP | [docs/HTTP_API.md](docs/HTTP_API.md): JSON query, search, records, auth, CORS |
| Looking for the shard contract | [docs/SHARDING.md](docs/SHARDING.md): key-hash shards, parallel `search_workers`, index-only graph handles, bounded `ShardedSearch`; [docs/VECTOR_SHARDS.md](docs/VECTOR_SHARDS.md): vector-aware shards, routing `nprobe`, per-shard `index_nprobe` |
| Reading snapshots over HTTP | [docs/REMOTE.md](docs/REMOTE.md): Python and browser/Node bounded range readers |
| Branching or time travel | [docs/BRANCHES.md](docs/BRANCHES.md): named snapshots, diff, three-way merge, checkout, GC |
| Copying a database forward | [docs/REPLICATION.md](docs/REPLICATION.md): compare and incremental one-way replication |
| Writing several changes atomically | [docs/TRANSACTIONS.md](docs/TRANSACTIONS.md): staged puts/deletes, commit, rollback |
| Keeping backup snapshots | [docs/BACKUPS.md](docs/BACKUPS.md): named, checksummed backups, verify, restore, prune |
| Tailing local writes | [docs/CHANGEFEED.md](docs/CHANGEFEED.md): opt-in JSONL change feed and cursors |
| Running the Vant sidecar | [integrations/vant/README.md](integrations/vant/README.md) |
| Running the database from a shell | [docs/CLI.md](docs/CLI.md): commands, JSON, exit codes |
| Running a pinned foray or joining a colony | [docs/FORAGE.md](docs/FORAGE.md): forage run/verify/pools/work/devices, signed receipts, colony sync |
| Browsing official pools | [Official pools](https://mycelium.creadev.org/pools): the `mycelium-pools@1` catalog, local receipts, and pool progress |
| Lending idle cycles to a pinned foray | [docs/SYMBIONT.md](docs/SYMBIONT.md): opt-in symbiont mode, consent caps, separate compute chain |
| Looking for lane promotion | [docs/PROMOTION.md](docs/PROMOTION.md) |
| Looking for the lane vote packet | [docs/VOTES.md](docs/VOTES.md): roles, COI, ballot, quorum |
| Looking for lane migration | [docs/MIGRATION.md](docs/MIGRATION.md) |
| Looking for the community store | [docs/COMMUNITY.md](docs/COMMUNITY.md): records, pointer, checksum, `/community` |
| Looking for the browser benchmark arena | [docs/BENCHMARK.md](docs/BENCHMARK.md#browser-field-arena-b1): fixed workloads, field reports, `/bench` |
| Looking for browser compute | [docs/BROWSER_COMPUTE.md](docs/BROWSER_COMPUTE.md) |
| Looking for changes | [CHANGELOG.md](CHANGELOG.md) |
| Checking releases or registry status | [docs/RELEASES.md](docs/RELEASES.md): generated ledger, statuses, sync/check |
| Contributing or reporting a vulnerability | [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [GOVERNANCE.md](GOVERNANCE.md) |

Site discovery: [sitemap.xml](https://mycelium.creadev.org/sitemap.xml) ·
[robots.txt](https://mycelium.creadev.org/robots.txt).

## Repository map

```text
.agents/agents/       reusable lane-scout, break-hunter, vant-bridge agents
mycelium/geometry/   polytopes, duoprisms, Penrose, cut-and-project, SO(4)
mycelium/lattice/    D4 quantization, integer keys, cell offsets
mycelium/store/      codecs, indexes, WAL/deltas, LaneSpec, sharding
mycelium_ext/        optional adapters, connectors, and /srv package
sql/corpus/          committed PostgreSQL, MySQL, and SQLite corpora
mycelium/viz/        self-contained 2D/4D viewers
examples/            installed-package quickstart
experiments/         reproducible benchmarks + static site builder
site.config.js       site identity and route table
web/src/             React pages and shell components
web/public/          static inputs, data, headers, redirects
web/dist/            generated site output; ignored, never committed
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
- **One active task.** [labs/TASKS.md](labs/TASKS.md) is the queue; the PRD is
  intent.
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

---

© 2026 [Creadev.org](https://creadev.org). mycelium is MIT-licensed. See
[LEGAL.md](https://github.com/dhaupin/mycelium/blob/main/LEGAL.md) for naming,
non-affiliation, and disclosures.
