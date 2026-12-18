# PRD - runtimes, packaging, and sharding

**Version:** 0.2 draft
**Status:** active; packaging, embedded parity, local/server, sharding, and
remote range reads are shipped. A product browser mode, writable serverless,
and the durable-host site/operations pilot remain open; T247 passed the local
site pre-pilot, the site runbook and pilot plan are in
[../docs/SITE.md](../docs/SITE.md), and browser WASM is a no-go for now.
**Updated:** 2026-12-18
**Related:** [PRD.md](PRD.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_FEATURES.md](PRD_FEATURES.md), [PRD_SCALE.md](PRD_SCALE.md),
[PRD_REPO.md](PRD_REPO.md), [TASKS.md](TASKS.md),
[../docs/DB.md](../docs/DB.md), [../docs/SHARDING.md](../docs/SHARDING.md),
[../docs/SITE.md](../docs/SITE.md)

## Agent brief

- **Build:** packaging and runtime shapes over one snapshot format: embedded,
  server, serverless read, browser, and site/operations.
- **Start here:** the durable-host R7 site/operations pilot. T247 passed the
  local pre-pilot. R6 writable serverless research is also open. R0-R5 are
  shipped for the local and read paths.
- **Do not:** require a Rust or C compiler for normal installs; promise writable
  serverless; put the DB in Pages Functions; assume a filesystem in serverless;
  claim a site runtime or safety certification before its gates.
- **Done when:** `pip` and `npm` installs work without a toolchain; the same
  snapshot gives the same results in Python, Node, browser, and server; and a
  site runtime can keep serving through a WAN outage.
- **Blocked by:** R6 needs a consistency design; R7 needs PRD_SCALE S3/S4/S5
  and a durable pilot host. The local T247 pre-pilot is done; the durable host
  still needs a 10-minute host-firewall or loopback-only outage.
- **Read next:** `PRD_ENGINE.md`, `PRD_SCALE.md`,
  `PRD_SERVERLESS_WRITES.md`, `TASKS.md`.

## Decision summary

Mycelium should use one snapshot format and one core across five product
runtime shapes:

1. embedded, local-first, SQLite-like;
2. long-running server;
3. serverless read path over object storage;
4. browser-local read path over the shared JS codec;
5. site/operations runtime for business backends, factory-floor services, and
   automation gateways.

Edge Functions remain a separate validation surface, not a database runtime.

The site/operations runtime is the enterprise/industrial shape: on-prem or
site-local, long-running, offline-capable, and store-and-forward. It is not
embedded safety certification and not a second engine. It exists because the
same snapshot, WAL, shard, and receipt contracts already point at it; designing
the boundary now is cheaper than retrofitting it after the server and shard
layers harden.

The package manager delivers the runtime. Users do not install Rust or a C
compiler to use Mycelium.

Sharding is a topology over the same format, not a second database. The write
model stays **one writer per database or shard**. Cross-shard transactions and
multi-writer consensus are not promised.

## Packaging

### Python

Target:

```bash
pip install mycelium-db
```

The base `mycelium-db` install is pure Python and needs no compiler. The
optional `mycelium-db-native` wheel adds the PyO3 core; it must not require
Rust, Cargo, or a compiler.

- Use PyO3 with `abi3-py311` where practical, so one wheel covers Python
  3.11+ on a platform.
- Build wheels for Linux x86_64/aarch64 (manylinux and musllinux where
  practical), macOS x86_64/arm64, and Windows x86_64. The current release ships
  Linux x86_64, Linux aarch64, macOS arm64, and Windows x86_64 wheels.
- Keep a pure-Python fallback for unsupported platforms and research.
- Select native vs fallback automatically. A user can force the fallback with
  `MYCELIUM_NATIVE=off`.
- A source build is opt-in, never the default.
- The package version and the on-disk format version are separate. A reader
  supports the current format and at least the previous one.

The installed package remains the product. `from mycelium import MyceliumDB`
works with the base install, and import must not pull experiments, web assets,
or optional extras.

### Node

Target:

```bash
npm install mycelium-db
```

The default install uses the shared JavaScript codec and must not require a
native compiler. WASM remains an optional future path after the Phase 4 no-go.

- Ship the shared JS codec in the package.
- Provide ESM and CommonJS entry points.
- Provide a `browser` export condition for the browser build.
- Target Node 20+ first.
- Keep a native N-API addon as an optional package with prebuilt binaries, not a
  default requirement.
- Node owns filesystem access, process locking, and CLI behavior; the core owns
  bytes.

The Node package is first-class, not a compatibility shim. Its API should be
idiomatic Node, not a transliteration of Python.

### Versioning

There are three versions:

- **package version** - semver for the Python/npm package;
- **core format version** - `MYCS3`, `MYCS4`, `MYCD3`, and future formats;
- **core ABI version** - the binding boundary.

They must not be conflated. A package can update without changing bytes; a
format change needs a reader compatibility plan and succession evidence.

## Runtime shapes

| Shape | Storage | Writes | Reads | Status |
| --- | --- | --- | --- | --- |
| Embedded | local filesystem | one writer | same process, snapshots | shipped |
| Server | filesystem or object store | one writer service | HTTP clients, replicas | shipped (`serve-http`, `serve-snapshots`) |
| Serverless read | object store | none | range reads + cache | shipped (`HttpRangeSource`, `RemoteSnapshot`) |
| Browser | memory / IndexedDB later | none initially | shared JS codec | lab; product mode open |
| Site / operations | local disk + optional object store | one writer per site/shard | local HTTP/Unix socket; store-and-forward | runbook ready; pilot open |
| Edge Functions | KV | bounded receipts | validation | shipped, separate |

### Lane mapping

The three product lanes are packaging and defaults over the same engine, not
separate databases.

| Lane | Primary runtime | Scope |
| --- | --- | --- |
| Hobbyist | local / embedded | one path, one writer, CLI, no service |
| Developer | embedded + server / serverless / browser | same bytes across Python, Node, browser, and a service |
| Agent | embedded + server / serverless | scripted commands, `--json`, stable ids and hashes, explicit schemas and exit codes |

The site/operations runtime profile is a deployment shape, not a fourth
audience lane.

A lane may expose a different default lane profile and different operational
features. It must not fork the snapshot format or the core.

### Embedded / local

This is the SQLite-like mode and the first product:

- open a path;
- one writer lock;
- WAL replay;
- compact snapshots;
- CLI;
- no server, no network.

The shared core must not assume this mode. The filesystem adapter lives in the
Python or Node host.

### Server

A long-running process should expose the same database over HTTP:

- `mycelium serve-http PATH ...`;
- one writer per database;
- read-only replicas from immutable snapshots;
- authentication and request limits;
- health, metrics, and graceful shutdown;
- no distributed transactions in the first version.

This is a coordinator and a hosting mode, not a new storage engine.

### Serverless read path

The strong first serverless target is **read-only snapshots in object storage**:

- snapshot lives in R2/S3/GCS;
- function fetches the manifest and only the sections it needs;
- range requests avoid downloading the whole snapshot;
- immutable snapshots make caching and CDN delivery safe;
- no filesystem assumption;
- no write path in the first version.

Writable serverless is a separate, harder problem. The decision checklist and
recommended v1 shape live in
[PRD_SERVERLESS_WRITES.md](PRD_SERVERLESS_WRITES.md).

Short version: serverless clients with a managed single-writer coordinator is
the first target. Pure stateless writers need a durable log and a conflict model
and are a separate research track.

### Browser

The browser is a read-only, privacy-preserving query target:

- load a snapshot or a slice of one;
- run the shared JS codec and search in memory; WASM is deferred;
- no upload of queries or vectors;
- no hidden compute;
- bounded memory and bundle size.

The lane lab already proves the codec path. A product browser mode needs a
snapshot loader, a memory budget, and a clear "data stays local" contract.

A local benchmark page (`/bench`) is the field-data surface, not a separate
runtime. It runs fixed workloads in a Web Worker against the browser codec/index
path, keeps results in the tab, and exports JSON. Upload is explicit opt-in and
aggregate-only. Full MyceliumDB browser mode waits for a browser write path; the
page must say which engine path it exercised.

### Site / operations runtime

This is the enterprise/industrial shape for business backends, site services,
factory-floor runtimes, and automation gateways. It is a supported local daemon,
not a safety-certified embedded controller.

The site is the deployment boundary: one plant, one office, one store, one
business unit, or one air-gapped environment. The runtime must keep working when
the WAN does not.

- local durable store with WAL, compact snapshots, backup/restore, and signed
  generations;
- one writer per database or shard, local readers over HTTP or a Unix socket;
- no cloud dependency for local reads or writes;
- store-and-forward: local deltas and immutable snapshots travel to a central
  site or peer when connectivity exists;
- explicit conflict policy and conflict surface; no multi-writer consensus;
- site policy: namespace isolation, quotas, retention, audit, read-only mode,
  release pinning;
- fleet operations: manifest-based release, health, version skew, rollback,
  offline activation;
- resource budgets for memory, disk, query concurrency, and compaction windows;
- optional Vant mesh alignment: pods, doors, and travelers are integration
  vocabulary; mycelium remains the storage runtime.

The first version is a single site with one writer and local readers. Site-local
HA, multi-site active/active, and cross-site transactions are not promised.

### Edge Functions

Cloudflare Pages Functions are not a database runtime. They remain:

- bounded request validation;
- receipt storage in KV;
- no filesystem;
- no WAL;
- no core DB.

## Scale and reliability contract

Runtime shapes share one benchmark and reliability contract; the detailed
tiers, corpora, baselines, and fault matrix live in
[PRD_SCALE.md](PRD_SCALE.md).

The runtime obligations are:

- no runtime is "supported" without a scale report for its tier;
- every query reports recall, latency, bytes read, and shards contacted when
  `explain` is enabled;
- the server and site runtimes enforce admission control and bounded memory;
- the site runtime requires the S3/S4/S5 gates before a pilot;
- read replicas use immutable snapshots, not a second writer;
- a failed reliability gate blocks the scale claim, not just the release note.

Initial runtime targets, to be measured before they are promised:

| Runtime | First target | Tail target | Memory target |
| --- | --- | --- | --- |
| Embedded | 1M vectors, 1M queries/day | p99 20 ms warm | report RSS |
| Server | 1M vectors, 1M queries/day | p99 50 ms | bounded query pool |
| Server 10M | 10M vectors, 1M queries/hour | p99 100 ms | shard + cache budget |
| Site | local corpus, WAN offline | local p99 budget | fixed site budget |

## Sharding

Sharding is a manifest and query-fanout problem, not a new file format.

### Strategies

| Strategy | Route by | Best for | Cost |
| --- | --- | --- | --- |
| Key hash | key hash | exact KV, even distribution | vector query fans out to all shards |
| Vector / IVF | nearest coarse centroids | ANN latency and bytes read | updates and rebalancing are harder |
| Tenant | tenant id | isolation and per-tenant snapshots | uneven sizes |
| Time / generation | generation or time range | retention and time travel | range scans cross shards |

Key-hash sharding shipped first because the repo already has deterministic key
routing and a checksummed shard manifest. Vector-aware sharding builds on the
range-readable `MYCS4` layout and is shipped as well.

### Manifest

A shard manifest should carry:

- strategy and shard count;
- key ranges or centroid assignments;
- per-shard snapshot id and checksum;
- lane spec and visibility (the current shard manifest carries the `ShardSpec`
  hash and `lane_visibility`);
- generation and lineage;
- reader compatibility;
- tombstones and retired shards.

The manifest is content-addressed and immutable. A new generation is a new
manifest, not an in-place edit.

### Query fanout

- Exact key operations route to one shard.
- Vector search scatters to candidate shards and merges global top-k.
- Routed shards search concurrently with `search_workers`; merge order stays
  `(distance, key)`.
- A remote vector-routed query reports shards contacted and bytes read through
  `last_search`; local matches carry shard ids.
- Routing `nprobe` and per-shard IVF `index_nprobe` are separate controls for
  vector shards.
- Read-only graph shard handles with `load_vectors=False` search without
  decoded vectors; `get` fails closed and a non-empty WAL is refused.
- `ShardedDB` opens every shard at open today; the bounded resident-group
  loader remains in `experiments.stream_scale` (T234/T236).
- Cross-shard writes are not atomic.

### Rebalancing

- export a shard as a portable snapshot;
- import into a new shard;
- publish a new manifest;
- keep the old generation until readers drain;
- verify checksums and top-k parity before retirement.

This reuses succession rather than inventing a live rebalance protocol.

## Deployment matrix

| Target | Python | Node | Browser/edge codec | Filesystem | Object store |
| --- | --- | --- | --- | --- | --- |
| Local CLI / app | yes | yes | no | yes | no |
| Long-running server | yes | yes | no | yes | optional |
| AWS Lambda read | yes | yes | JS | `/tmp` only | S3 range |
| Cloudflare Worker read | no | yes | JS | no | R2 range |
| Browser | no | yes | JS | no | HTTP range |
| Site / operations daemon | yes | yes | no | yes | optional |
| Factory / automation site | yes | yes | JS | yes | optional |
| Pages Functions | no | yes | JS | no | KV receipts only |

The browser/edge codec is the shared JavaScript codec. WASM is deferred after
the Phase 4 no-go.

## Acceptance criteria

### Packaging

- `pip install mycelium-db` works on a supported platform without Rust.
- `npm install` works without a native compiler.
- The pure-Python fallback passes the same functional tests.
- The shared JS codec runs in Node and a browser-like environment.
- Package smoke tests run in CI for each supported platform.

### Runtime parity

- The same snapshot produces the same keys, bytes, and top-k in Python, Node,
  and browser.
- Embedded and server modes use the same file format.
- Serverless read returns the same results as local read for the same snapshot.
- Browser query does not require a network call after the snapshot is loaded.

### Sharding

- Key-hash sharding preserves exact global top-k.
- Vector-aware sharding reports shards contacted and bytes read.
- A manifest swap is atomic from a reader's perspective.
- Rebalancing preserves checksums and top-k.
- Cross-shard writes fail explicitly rather than pretending to be atomic.

### Serverless

- A read-only query fetches only the manifest and required sections.
- The function has a bounded cold-start and memory budget.
- Object-store errors map to clear retryable/non-retryable errors.
- The read path never assumes a writable filesystem.

### Site / operations

- Local reads and writes survive a WAN outage.
- The local HTTP/Unix-socket API returns the same results as embedded mode.
- Store-and-forward publishes immutable snapshots or deltas with checksums.
- A site can run read-only during an upgrade and roll back to the prior
  generation.
- Resource budgets are enforced and reported.
- Conflicts are explicit; no silent last-writer-wins across sites.
- No multi-writer or safety-certification claim is made.

## Phases

| Phase | Scope | Status |
| --- | --- | --- |
| R0 | packaging spike: Python wheel + Node package | shipped; Node stays JavaScript |
| R1 | embedded parity in both runtimes | shipped |
| R2 | read-only server mode | shipped (`serve-http`, `serve-snapshots`) |
| R3 | serverless read path with range source | shipped (`HttpRangeSource`, `RemoteSnapshot`) |
| R4 | key-hash sharding in server/serverless | shipped |
| R5 | vector-aware sharding | shipped |
| R6 | writable serverless research | open; needs a consistency design |
| R7 | site/operations runtime pilot | local pre-pilot done (T247); durable-host gate open |
| R8 | store-and-forward fleet sync | later; needs R7 and a conflict policy |
| R9 | site enterprise hardening | later; needs R8 plus auth, audit, release pinning |

## Risks

| Risk | Mitigation |
| --- | --- |
| Python wheel matrix grows | `abi3`, cibuildwheel, pure fallback, limited first platform set |
| WASM slower than JS | benchmark before any revival; optional N-API addon |
| Object-store latency dominates | range reads, section cache, IVF list locality |
| KV eventual consistency | keep writes out of serverless read path |
| Shard rebalancing is unsafe | immutable manifests, dual-read, checksum/top-k proof |
| Server auth is underspecified | start read-only, explicit token model, no anonymous writes |
| Format changes break old snapshots | format version, reader compatibility, succession |
| Site runtime becomes a second product | one engine, one format, runtime profile only |
| Offline sync creates silent conflicts | explicit conflict policy and surface; no last-writer-wins |
| Fleet version skew breaks sites | manifest-based release, read-only upgrade, rollback |
| Safety or ISO claims outrun evidence | certification is out of scope; publish the gap |
| Site auth expands without bound | start with one site token, then namespace isolation |

SQL and dialect compatibility are covered in
[PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md): PostgreSQL and `pgwire` first,
with the PostgREST-style HTTP read slice shipped as stage 2 and Supabase
platform parity deferred. SQLite/D1 is an active lane in
[PRD_SQLITE.md](PRD_SQLITE.md), alongside PostgreSQL and MySQL. All are
front-ends over the same engine, not a second database.

## Open questions

1. ~~Python package name and first platform set?~~ Resolved: `mycelium-db`,
   Python 3.11+ on Linux, macOS, and Windows, with a pure-Python base install.
2. ~~Node package name and native addon?~~ Resolved: `mycelium-db` with the
   shared JavaScript codec; a native addon, if needed, is a separate optional
   package.
3. ~~Is the first server protocol HTTP/JSON, or something binary?~~ Resolved:
   JSON HTTP (`serve-http`, `serve-snapshots`); no binary protocol is planned.
4. Which serverless target gets the first production receipt: Cloudflare R2 or
   AWS S3?
5. Is browser mode read-only forever, or does IndexedDB persistence matter?
6. Which sharding strategy should the first server release use by default?
7. Does writable serverless need read replicas, or can it start with snapshot
   reads only?
8. What is the cold-start budget for a serverless query?
9. Does the server need multi-tenant auth in v1, or a single token?
10. How long must old snapshot generations remain readable?
11. Is site/operations the first enterprise shape, or does server come first?
12. Does store-and-forward ship snapshots, deltas, or both?
13. What is the site identity and trust model for signed generations?
14. Is Vant the first site integration, or a generic HTTP daemon?
15. Does a site need local HA in v1, or is one writer plus restart enough?
16. What resource budget defines a "site" profile?

## Success definition

A user can install Mycelium from PyPI or npm, open a local database, serve it,
put a snapshot in object storage and query it from a serverless function, load
it in a browser, or run a site/operations daemon that keeps working through a
WAN outage, with the same bytes and the same results in every mode.

Sharding scales the same snapshot format. The site runtime packages the same
engine for an on-prem or industrial site. Neither creates a second database.
