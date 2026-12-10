# PRD - runtimes, packaging, and sharding

**Version:** 0.1 draft
**Status:** proposed
**Updated:** 2026-12-10
**Related:** [PRD.md](PRD.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_FEATURES.md](PRD_FEATURES.md), [PRD_REPO.md](PRD_REPO.md),
[TASKS.md](TASKS.md),
[../docs/DB.md](../docs/DB.md), [../docs/SHARDING.md](../docs/SHARDING.md)

## Agent brief

- **Build:** packaging and runtime shapes over one snapshot format: embedded,
  server, serverless read, and browser.
- **Start here:** R0 packaging after the engine has a usable binding.
- **Do not:** require a Rust or C compiler for normal installs; promise writable
  serverless; put the DB in Pages Functions; assume a filesystem in serverless.
- **Done when:** `pip` and `npm` installs work without a toolchain, and the same
  snapshot gives the same results in Python, Node, and browser.
- **Blocked by:** engine Phase 3/4.
- **Read next:** `PRD_ENGINE.md`, `PRD_SERVERLESS_WRITES.md`, `TASKS.md`.

## Decision summary

Mycelium should use one snapshot format and one core across four runtime shapes:

1. embedded, local-first, SQLite-like;
2. long-running server;
3. serverless read path over object storage;
4. browser-local read path over WASM.

The package manager delivers the runtime. Users do not install Rust or a C
compiler to use Mycelium.

Sharding is a topology over the same format, not a second database. The write
model stays **one writer per database or shard**. Cross-shard transactions and
multi-writer consensus are not promised.

## Packaging

### Python

Target:

```bash
pip install mycelium
```

The default install should pull a platform wheel with the native core. It must
not require Rust, Cargo, or a compiler.

- Use PyO3 with `abi3-py311` where practical, so one wheel covers Python
  3.11+ on a platform.
- Build wheels for Linux x86_64/aarch64 (manylinux and musllinux where
  practical), macOS x86_64/arm64, and Windows x86_64.
- Keep a pure-Python fallback for unsupported platforms and research.
- Select native vs fallback automatically. A user can force the fallback with
  `MYCELIUM_PURE_PYTHON=1`.
- A source build is opt-in, never the default.
- The package version and the on-disk format version are separate. A reader
  supports the current format and at least the previous one.

The installed package remains the product. `from mycelium import MyceliumDB`
works with the base install, and import must not pull experiments, web assets,
or optional extras.

### Node

Target:

```bash
npm install <package>
```

The default install should use WASM. It must not require a native compiler.

- Ship the `.wasm` module and JS glue in the package.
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
- **core format version** - `MYCS3`, `MYCD3`, and future formats;
- **core ABI version** - the binding boundary.

They must not be conflated. A package can update without changing bytes; a
format change needs a reader compatibility plan and succession evidence.

## Runtime shapes

| Shape | Storage | Writes | Reads | First target |
| --- | --- | --- | --- | --- |
| Embedded | local filesystem | one writer | same process, snapshots | now |
| Server | filesystem or object store | one writer service | HTTP clients, replicas | next |
| Serverless read | object store | none | range reads + cache | next |
| Browser | memory / IndexedDB later | none initially | WASM | later |
| Edge Functions | KV | bounded receipts | validation | current, separate |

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

- `mycelium serve --path ...`;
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
- run the WASM codec and search in memory;
- no upload of queries or vectors;
- no hidden compute;
- bounded memory and bundle size.

The lane lab already proves the codec path. A product browser mode needs a
snapshot loader, a memory budget, and a clear "data stays local" contract.

### Edge Functions

Cloudflare Pages Functions are not a database runtime. They remain:

- bounded request validation;
- receipt storage in KV;
- no filesystem;
- no WAL;
- no core DB.

## Sharding

Sharding is a manifest and query-fanout problem, not a new file format.

### Strategies

| Strategy | Route by | Best for | Cost |
| --- | --- | --- | --- |
| Key hash | key hash | exact KV, even distribution | vector query fans out to all shards |
| Vector / IVF | nearest coarse centroids | ANN latency and bytes read | updates and rebalancing are harder |
| Tenant | tenant id | isolation and per-tenant snapshots | uneven sizes |
| Time / generation | generation or time range | retention and time travel | range scans cross shards |

Start with key-hash sharding because the repo already has deterministic key
routing and a checksummed shard manifest. Add vector-aware sharding only after
the range-readable snapshot layout exists.

### Manifest

A shard manifest should carry:

- strategy and shard count;
- key ranges or centroid assignments;
- per-shard snapshot id and checksum;
- generation and lineage;
- reader compatibility;
- tombstones and retired shards.

The manifest is content-addressed and immutable. A new generation is a new
manifest, not an in-place edit.

### Query fanout

- Exact key operations route to one shard.
- Vector search scatters to candidate shards and merges global top-k.
- Merge is deterministic: score, then key, then shard id.
- A query reports shards contacted and bytes read.
- Cross-shard writes are not atomic.

### Rebalancing

- export a shard as a portable snapshot;
- import into a new shard;
- publish a new manifest;
- keep the old generation until readers drain;
- verify checksums and top-k parity before retirement.

This reuses succession rather than inventing a live rebalance protocol.

## Deployment matrix

| Target | Python | Node | WASM | Filesystem | Object store |
| --- | --- | --- | --- | --- | --- |
| Local CLI / app | yes | yes | no | yes | no |
| Long-running server | yes | yes | no | yes | optional |
| AWS Lambda read | yes | yes | optional | `/tmp` only | S3 range |
| Cloudflare Worker read | no | yes | yes | no | R2 range |
| Browser | no | yes | yes | no | HTTP range |
| Pages Functions | no | yes | optional | no | KV receipts only |

## Acceptance criteria

### Packaging

- `pip install mycelium` works on a supported platform without Rust.
- `npm install` works without a native compiler.
- The pure-Python fallback passes the same functional tests.
- The WASM package runs in Node and a browser-like environment.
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

## Phases

| Phase | Scope | Depends on |
| --- | --- | --- |
| R0 | packaging spike: Python wheel + Node WASM package | engine Phase 3/4 |
| R1 | embedded parity in both runtimes | R0 |
| R2 | read-only server mode | R1 |
| R3 | serverless read path with range source | R1, format section table |
| R4 | key-hash sharding in server/serverless | R2/R3 |
| R5 | vector-aware sharding | R4, IVF layout |
| R6 | writable serverless research | R3 plus a consistency design |

## Risks

| Risk | Mitigation |
| --- | --- |
| Python wheel matrix grows | `abi3`, cibuildwheel, pure fallback, limited first platform set |
| Node WASM slower than JS | benchmark; optional N-API addon |
| Object-store latency dominates | range reads, section cache, IVF list locality |
| KV eventual consistency | keep writes out of serverless read path |
| Shard rebalancing is unsafe | immutable manifests, dual-read, checksum/top-k proof |
| Server auth is underspecified | start read-only, explicit token model, no anonymous writes |
| Format changes break old snapshots | format version, reader compatibility, succession |

SQL and dialect compatibility are covered in
[PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md): PostgreSQL and `pgwire` first,
Supabase-style HTTP stage 2. SQLite/D1 is a separate lane in
[PRD_SQLITE.md](PRD_SQLITE.md). All are front-ends over the same engine, not a
second database.

## Open questions

1. Python package name is `mycelium-db`; first platform set is Python 3.11+ on
   Linux, macOS, and Windows.
2. Node package name is `mycelium-db`; a native addon, if needed, is a separate
   optional package.
3. Is the first server protocol HTTP/JSON, or something binary?
4. Which serverless target is first: Cloudflare R2 or AWS S3?
5. Is browser mode read-only forever, or does IndexedDB persistence matter?
6. Is key-hash sharding enough for the first server release?
7. Do we need read replicas before writable serverless?
8. What is the cold-start budget for a serverless query?
9. Does the server need multi-tenant auth in v1, or a single token?
10. How long must old snapshot generations remain readable?

## Success definition

A user can install Mycelium from PyPI or npm, open a local database, serve it,
put a snapshot in object storage and query it from a serverless function, or
load it in a browser, with the same bytes and the same results in every mode.

Sharding scales the same snapshot format. It does not create a second database.
