# Vant x Mycelium sidecar

Vant is a Node/JS memory-first agent OS. Mycelium is a Python compact vector
KV. This integration keeps Vant's brain/git files as the source of truth and
puts Mycelium behind Vant's existing `VectorStorage({ connector })` boundary as
a local ANN sidecar.

The layout mirrors the Synmergia `/srv` bridges and Vant's connector/adapter
split:

```
integrations/vant/
  srv/
    README.md
    mycelium-sidecar/     stdlib HTTP sidecar, tests, contract
  lib/
    connectors/mycelium.js           Vant connector (async VectorStorage surface)
    connectors/mycelium-snapshot.js  local snapshot connector (writes opt-in)
    adapters/mycelium.js             brain/docs chunker + adapter
    mycelium-snapshot.js             Node MYCS1/2/3/4 read, E8/D4 decode, MYCS3 write, MYCD3 deltas
    mycelium-range.js                bounded-range MYCS4 reader for Node and browsers
    payload-filter.js                shared payload predicates
    payload-index.js                 in-memory payload index
    sharded-snapshot.js              read-only portable shard fanout
  bin/
    mycelium-db.js                   inspect/search/scan/write/verify/doctor CLI
  patches/
    0001-addbulk-connector.patch     legacy pinned-copy patch (upstream #708 fixed)
  demo/
    index-vant.js                    real end-to-end run over Vant docs
    search-snapshot.js               Node-only snapshot read/search
    write-snapshot.js                Node-only snapshot append/save
    batch-write.js                   Node-only 100-vector batch write
    delete-snapshot.js               Node-only snapshot delete/reload check
    durable-save.js                  Node-only fsync/checksum demo
    batch-delete.js                  Node-only 100-ID batch delete
    delta-*.js                       MYCD3 delta write/delete/integrity/replay demos
    parity-75.js                    7+5 E8 cross-language parity probe
    sharded-portable.js              portable shard fanout demo
    sharded-parity-75.js             7+5 E8 shard parity probe
```

## Install from npm

The connector and adapter ship in `mycelium-db`; no copy-in is required:

```js
const { MyceliumConnector } = require('mycelium-db/vant');
const { MyceliumAdapter } = require('mycelium-db/vant/adapter');
```

`npm pack` includes this README, the Vant connector, adapter, snapshot
readers, payload helpers, and CLI. The `files` allowlist in the root
`package.json` keeps `integrations/vant/README.md` in the tarball, and
`scripts/check-npm-package.cjs` fails the publish if a required runtime file is
missing.

## Wire contract

Loopback-only. Token checks apply when a single token (`MYCELIUM_SIDECAR_TOKEN`)
or role tokens (`MYCELIUM_SIDECAR_TOKENS`) are configured.

| Endpoint | Body | Response |
| --- | --- | --- |
| `GET /health` | none | `{"ok":true,"service":"mycelium","contract":2,"dim":384,"locked":true,"index":"flat","nprobe":null,...}` |
| `POST /call` | `{"function":"l2_topk","args":{...}}` | `{"ok":true,"function":"l2_topk","result":{...}}` |
| `POST /index` | `{"items":[{"id","vector","text","metadata"}]}` | `{"ok":true,"indexed":N,"count":N,...}` |
| `POST /put` | `{"id","vector","text?","metadata?"}` | `{"ok":true,"count":N}` |
| `POST /write-batch` | `{"ops":[{"op":"put",...},{"op":"delete","id"}]}` | `{"ok":true,"written":N,"deleted":N,"count":N}` |
| `POST /compare-and-set` | `{"id","vector","expected":"<absent>" or {text,metadata}}` | `{"ok":true,"applied":true,"current":{...}}` |
| `POST /update` | `{"id","vector?","payload?","merge_payload?"}` | `{"ok":<bool>,"count":N}` |
| `POST /delete-prefix` | `{"prefix":"doc-"}` | `{"ok":true,"deleted":N}` |
| `POST /search` | `{"vector":[...],"top_k":5,"where?":{},"prefix?":"...","after?":null,"before?":null,"explain?":false}` | `{"ok":true,"top_k":5,"results":[...],"candidates":N,"searched":N,"plan?":{"mode":"index","indexed":true,"candidate_count":N}}` |
| `POST /search-batch` | `{"vectors":[[...],...],"top_k":5,"where?":{},"prefix?":"...","after?":null,"before?":null,"explain?":false}` | `{"ok":true,"top_k":5,"results":[[...],...],"candidates":[N,...],"searched":[N,...],"plans?":[...]}` |
| `POST /get` | `{"id":"doc-1"}` | `{"ok":true,"key":"doc-1","vector":[...],"payload":{},"found":true}` |
| `POST /get-many` | `{"ids":["doc-1","missing"]}` | `{"ok":true,"items":[{"key":"doc-1","vector":[...],"payload":{},"found":true},{"key":"missing","vector":null,"payload":null,"found":false}]}` |
| `POST /scan` | `{"prefix?":"doc-","after?":"doc-1","before?":null,"limit?":100,"reverse?":false,"where?":{},"include_vectors?":false}` | `{"ok":true,"items":[{"key":"doc-2","payload":{},"vector":null}],"next_after":"doc-2","has_more":false}` |
| `POST /count` | `{"where?":{},"prefix?":"doc-","after?":null,"before?":null}` | `{"ok":true,"count":2}` |
| `POST /delete` | `{"id":"..."}` | `{"ok":true,"deleted":true}` |
| `POST /delete-many` | `{"ids":[...]}` | `{"ok":true,"deleted":N,"missing":[...]}` |
| `POST /delete-where` | `{"where?":{},"prefix?":"..."}` | `{"ok":true,"deleted":N}` |
| `POST /delete-range` | `{"start":"...","end":"..."}` | `{"ok":true,"deleted":N}` |
| `POST /flush` | `{}` | `{"ok":true,"count":N,"snapshot_mb":...}` |
| `POST /verify` | `{}` | `{"ok":true,"count":N,"dim":384,"compact":true,"codes_ok":true,"snapshot":{...}}` |
| `POST /backup` | `{"path":"/tmp/copy.npz"}` | `{"ok":true,"path":"/tmp/copy.npz","bytes":...,"count":N,"dim":384,"sha256":"..."}` |
| `POST /reset` | `{}` | `{"ok":true,"count":0,...}` |
| `POST /stop` | `{}` | `{"ok":true}` then exits |

`POST` read routes `/get`, `/get-many`, `/scan`, and `/count` mirror the Python
`get`, `get_many`, `scan`, and `count` shapes, so the connector can hydrate a
hit or enumerate keys without a vector search. `/search-batch` accepts 1-64
vectors with the same filters as `/search` and returns one hit list per query.
The Vant connector exposes the read routes as `searchAsync`, `searchBatchAsync`,
`getAsync`, `getManyAsync`, `scanAsync`, and `countAsync`.

Every store request accepts `collection` (default `"default"`); each collection
has its own width, codec, and file, and search never crosses collections. `/call`
and `/stop` do not use a collection. The connector sets it globally with
`new MyceliumConnector({ collection })` or `MYCELIUM_COLLECTION`. It also reads
`MYCELIUM_URL` for the sidecar base URL (default `http://127.0.0.1:8765`) and
`MYCELIUM_SIDECAR_TOKEN` for the bearer token when constructor options are absent.

The token rides `X-Mycelium-Token` or `Authorization: Bearer <token>`. A wrong
or missing token is HTTP 401 with `WWW-Authenticate: Bearer`; the credential is
checked before the body is read. `MYCELIUM_SIDECAR_TOKENS` accepts
`{token, role}` records for `read`, `write`, and `admin`; a forbidden route is
403 `MYCELIUM_FORBIDDEN`, and `/health` reports `auth` and the caller `role`. POST bodies default to a 1 MiB cap
(`MYCELIUM_SIDECAR_MAX_BODY_BYTES`) and overrun answers 413. `/health` is
intentionally unauthenticated so a stray process can be identified by
`service:"mycelium"`.

The sidecar owns the same exclusive `<path>.lock` as `MyceliumDB`: a second
sidecar or database writer on one path is refused with `DatabaseLockedError`
(process exit code 3), and `/health` reports `locked`/`ok`. Malformed `/search`
requests answer 400 with `{"ok":false,"code":"...","error":"..."}`; `top_k`
must be >= 1, values above 1000 clamp, and the response echoes the effective
`top_k`. See `srv/mycelium-sidecar/README.md` for the full contract.

## Run

The end-to-end demo starts and stops its own sidecar on port 8765:

```bash
node integrations/vant/demo/index-vant.js
```

It indexes `vant/docs` through Vant's `VectorStorage`, runs five searches,
verifies an exact-chunk self-hit, and writes `labs/data/vant_sidecar_report.json`.
It needs a Vant checkout at `../vant` beside this repository, or
`VANT_ROOT=/path/to/vant`.

To run the sidecar for your own client instead (pick another port if it could
collide with the demo):

```bash
python3 integrations/vant/srv/mycelium-sidecar/main.py \
  --path integrations/vant/srv/mycelium-sidecar/data/index.npz \
  --dim 384 \
  --port 8766
```

To exercise Vant's per-document `VectorStorage.addBulk` path instead of the
connector's single-request batch path:

```bash
MYCELIUM_DEMO_VIA_STORAGE=1 node integrations/vant/demo/index-vant.js
```

## Measured result

Vant corpus: 120 Markdown files, 918 chunks, 384D hash embeddings.

| metric | value |
| --- | --- |
| batch index (connector `addBulk`) | 287 ms |
| per-document Vant `addBulk` path | 19.9 s |
| compact snapshot | 0.746 MB |
| exact-chunk self-hit | true |
| average search | 26.6 ms |
| first / warm search | 43 ms / 3 ms |

The compact snapshot stores the code plus the chunk text and metadata. With
compact mode enabled (the default), the sidecar uses `MyceliumKV(...,
compact=True)` when `dim % 8 == 0`; otherwise, or with `--no-compact`, it keeps
exact vectors.

## Portable snapshot (T18-T20)

The compact index exports to a `MYCS3` file so Node can read and search it
without the sidecar. The export is a one-time Python step; the read path is
Python-free.

```bash
python3 -m mycelium.portable \
  integrations/vant/srv/mycelium-sidecar/data/vant-demo.npz \
  integrations/vant/demo/data/vant-demo.mycs
node integrations/vant/demo/search-snapshot.js
```

Set `MYCELIUM_SKIP_EXPORT=1` to reuse an existing `data/vant-demo.mycs` and skip
the Python exporter step.

`MYCS3` zlib-compresses the manifest, keeps codes raw, and appends a SHA-256;
`MYCS1`/`MYCS2` remain readable. Use `--no-compress` for MYCS1 or
`--no-checksum` for MYCS2.

Measured over the same 918 chunks at 384D:

| metric | value |
| --- | --- |
| portable file | 0.747 MB (was 1.315 MB) |
| compressed manifest | 0.253 MB (raw 0.821 MB) |
| raw codes | 0.494 MB |
| Node load | 21.5 ms |
| exact-chunk self-hit | true |
| average search | 0.8 ms |
| search range | 0-1 ms |

Use `MyceliumSnapshotConnector` with Vant's `VectorStorage` for local reads.
It is read-only by default and throws `MYCELIUM_READ_ONLY` on writes; set
`write: true` for the Node write path below.

### Writable snapshot (T20)

A writable connector appends to the `MYCD3` sidecar and leaves the `MYCS3` base
byte-identical. The base is rewritten only when you ask for it:

```js
const connector = new MyceliumSnapshotConnector({
  path: 'data/index.mycs',
  embed: (text) => embedder.generate(text),
  write: true,
  compact: 'never' // default; 'auto' applies the 256-record / 1 MB thresholds
});
const store = new VectorStorage({ connector });
await store.addAsync('doc-1', 'written by Node'); // mode: 'delta'
await connector.compact();                        // mode: 'full', delta removed
```

```bash
node integrations/vant/demo/write-snapshot.js
```

One added vector changes only the delta; a reload sees 919 vectors. An explicit
`compact()` writes the same `MYCS3` a full save used to produce. Python still
reads the Node-written base.

### Batch write (T21)

Upstream Vant `axolotl` (`20e9a6b`) delegates `addBulk` to
`connector.addBulk` and closes issue #708. The patch is no longer needed; keep
it only for old pinned copies. The connector embeds in parallel and writes all
vectors in one delta append. Measured 918 -> 1018 vectors: 75 ms batch,
0.75 ms per vector, 16.6 ms reload, 100/100 exact self-hits. Upstream issue:
https://github.com/dhaupin/vant/issues/708.

### Delete (T22)

`VectorStorage.delete` forwards to the connector's synchronous `delete`, which
writes one tombstone instead of rebuilding the base.

```bash
node integrations/vant/demo/delete-snapshot.js
```

Deleting one of 918 vectors writes one delta record; the reload returns 917
vectors. The deleted ID is absent from keys and search; 50/50 sampled remaining
vectors still self-hit. `compact()` removes the row physically.

### Batch delete (T23)

Vant has no batch-delete surface, so call `connector.deleteBulk` directly:

```bash
node integrations/vant/demo/batch-delete.js
```

Removing 100 of 918 vectors writes one tombstone batch, reloads in 15.1 ms, and
leaves 818 vectors. Zero deleted IDs remain in keys or in the deleted vectors'
top-5; 50/50 sampled survivors still self-hit. Missing IDs are not tombstoned.
`compact()` drops the rows from the base.

### Durable save (T24)

```bash
node integrations/vant/demo/durable-save.js
```

`MYCS3` adds SHA-256 and fsyncs the temp file and directory. Saving the 918-vector
snapshot took 38.6 ms with fsync versus 31.9 ms without (6.7 ms overhead); reload
was 12.4 ms. A truncated copy and a bit-flipped copy were both rejected. Python
and Node read each other's `MYCS3` files.

### Codec lanes (T26)

`MYCS3` manifests carry a `codec` id. Node reads and writes all six registered
codecs: `packed-residual-e8`, `packed-e8`, `packed-d4`, `scalar-int8`,
`packed-residual-e8-hp`, and `packed-residual-e8-e8`. Unknown codecs fail
closed, and `packed-residual-e8` stays the default for new snapshots.

```bash
python -m experiments.lane_registry
```

At 256 x 64D: E8 uses 93 bytes/code (0.026 MB), D4 uses 48 bytes/code
(0.015 MB). Both read in Node and return `lane-000`; E8 stays the default.

### Append delta (T27)

`snapshot.append(file, items)` on a loaded snapshot writes a `MYCD3` journal
beside the base, fsyncs it, and updates memory. `load()` applies the delta
automatically and `save()` compacts it back into a full `MYCS3`. T27 first
shipped the `MYCD1` journal; T28 added CRC32 and T29 added tombstones.

```bash
node integrations/vant/demo/delta-write.js
```

918 -> 1018 at 384D: 100 appends in 30.3 ms, 0.160 MB delta, 100/100 self-hits;
a full save compacts to 0.802 MB in 40.1 ms. The delta is append-only and
E8-only in Node.

### Delta integrity (T28) and tombstones (T29)

`MYCD3` writes an op byte and CRC32 per record: puts and tombstones share one
journal. `MYCD1`/`MYCD2` journals load but cannot be appended until `save()`
compacts them. `append()` and `deleteBulk()` auto-compact at 256 records or 1 MB
by default, and accept `compact_records`, `compact_bytes`, and `auto_compact`.

```bash
node integrations/vant/demo/delta-integrity.js
```

40 appends cost 18.0 ms and 0.064 MB; a flipped byte and a truncated file are
rejected; auto-compaction fires at 80 records in 42.7 ms; manual save compacts
10 more in 38.8 ms.

Tombstones:

```bash
node integrations/vant/demo/delta-delete.js
```

40 appends plus 20 deletes produce 60 records / 0.065 MB; reload returns 938
vectors in 21.7 ms with deleted IDs absent and 20/20 survivor self-hits; delete
auto-compaction takes 38.1 ms and manual save 37.3 ms.

### Batched replay (T30)

`_applyDelta()` rebuilds the final arrays once instead of calling `addMany` /
`deleteMany` per record.

```bash
node integrations/vant/demo/delta-replay.js
```

200 records (100 puts, 100 tombstones) at 0.163 MB: batched load 26.3 ms versus
145.6 ms sequential, 5.5x faster, with identical keys. T27 reload fell from
127.6 ms to 35.9 ms; T29 reload from 75.1 ms to 21.7 ms.

### Python reader (T31)

`mycelium/store/delta.py` and `mycelium/portable_reader.py` read a Node `MYCS3`
plus `MYCD3` sidecar in Python.

```bash
python -m experiments.python_delta
```

A Node fixture with 40 puts and 20 tombstones loads in Python with 938 matching
keys; deleted IDs are absent. Python load 409.9 ms, full save 133.5 ms, reload
334.5 ms.

### Python writer (T32)

Python writes `MYCD3` puts/tombstones; Node reads and compacts.

```bash
python -m experiments.python_delta_write
```
20 puts + 20 tombstones = 40 records / 0.033 MB; Node count 918, keys match,
deleted absent, 10/10 survivors; Node read 31.8 ms, compaction 38.8 ms.

### Lane sweep (T33)
`python -m experiments.lane_sweep` generates 56 E8/D4 candidates, runs
conformance first, and writes `labs/data/lane_scores.jsonl` plus a Pareto report.
First run: 56/56 passed, 15 Pareto lanes, 16 B to 133 B, 56/56 cache reuse.

### Sharded portable 7+5 parity (T49)
`python -m experiments.vant_shard_75_parity` exports a 4-shard 7+5 E8 set
(`e8.v1.d64.b8.q7.r5`, 101 B/code), has Node fan out global top-10 over the
manifest, and re-reads every shard in Python. 128 x 64D: count, keys, payloads,
per-shard `sha256`, codec, and `code_nbytes` match, top-10 ids are identical
(max distance delta 1.13e-06), Node loads in 4.8 ms and searches in 2.2 ms. A
missing shard is rejected. A 6+5 shard swapped into the 7+5 set is also rejected
before search: `ShardedSnapshot.load` now compares each shard's `codec`,
`code_nbytes`, `base_bits`, and `residual_bits` with the manifest entry,
`manifest.storage`, and the other shards, and throws
`shard lane mismatch: ...; re-export every shard from one ShardedDB lane`.
Report: `labs/reports/vant_shard_75_parity.md`; regression:
`tests/test_vant_shard_lane_guard.py`.

### DB CLI (T55)

`integrations/vant/bin/mycelium-db.js` inspects, searches, scans, writes, and verifies a
portable snapshot or a portable shard set without Python, a sidecar, or a
network call. The `doctor` command checks a live sidecar's `/health` instead.

```bash
node integrations/vant/bin/mycelium-db.js init demo.mycs --dim 64 --json
node integrations/vant/bin/mycelium-db.js init seeded.mycs --dim 64 --file seed.json --json
node integrations/vant/bin/mycelium-db.js compact demo.mycs --json
node integrations/vant/bin/mycelium-db.js inspect labs/data/succession_node/single.mycs
node integrations/vant/bin/mycelium-db.js verify labs/data/succession_node/single.mycs --json
node integrations/vant/bin/mycelium-db.js search labs/data/succession_node/single.mycs \
  --vector '[0.1, -0.2, ...]' --k 5 --json
node integrations/vant/bin/mycelium-db.js search labs/data/succession_node/shards \
  --vector '[0.1, -0.2, ...]' --k 5 --where '{"bucket": 2}' --json
node integrations/vant/bin/mycelium-db.js inspect-shards labs/data/succession_node/shards
node integrations/vant/bin/mycelium-db.js scan labs/data/succession_node/single.mycs \
  --prefix doc- --limit 10 --json
node integrations/vant/bin/mycelium-db.js scan labs/data/succession_node/shards \
  --where '{"bucket": 2}' --reverse --json
node integrations/vant/bin/mycelium-db.js get demo.mycs --key doc-1 --json
node integrations/vant/bin/mycelium-db.js get-many demo.mycs \
  --keys '["doc-1","missing"]' --json
node integrations/vant/bin/mycelium-db.js put demo.mycs --key doc-1 \
  --vector '[0.1, 0.2, ...]' --payload '{"bucket":2}' --json
node integrations/vant/bin/mycelium-db.js put-many demo.mycs --file batch.jsonl --json
node integrations/vant/bin/mycelium-db.js batch demo.mycs --file ops.json --json
node integrations/vant/bin/mycelium-db.js count demo.mycs --where '{"kind":"drop"}' --json
node integrations/vant/bin/mycelium-db.js count demo.mycs --prefix doc- --after doc-0010 --before doc-0020 --json
node integrations/vant/bin/mycelium-db.js count portable/ --prefix doc- --after doc-0010 --before doc-0020 --json
node integrations/vant/bin/mycelium-db.js update-where demo.mycs --where '{"kind":"drop"}' --merge-payload '{"seen":true}' --json
node integrations/vant/bin/mycelium-db.js delete-where demo.mycs --where '{"kind":"drop"}' --json
node integrations/vant/bin/mycelium-db.js update-range demo.mycs --start doc-0010 --end doc-0020 --merge-payload '{"seen":true}' --json
node integrations/vant/bin/mycelium-db.js delete-range demo.mycs --start doc-0010 --end doc-0020 --json
node integrations/vant/bin/mycelium-db.js update demo.mycs --key doc-1 \
  --merge-payload '{"state":"ready"}' --json
node integrations/vant/bin/mycelium-db.js delete-prefix demo.mycs --prefix scratch- --json
node integrations/vant/bin/mycelium-db.js clear demo.mycs --json
node integrations/vant/bin/mycelium-db.js delete-many demo.mycs \
  --keys '["doc-1","doc-2"]' --json
node integrations/vant/bin/mycelium-db.js compare-and-set demo.mycs --key doc-1 \
  --vector '[0.1, 0.2, ...]' --payload '{"state":"ready"}' \
  --expected-payload '{"state":"draft"}' --json
```

`compact` loads a single snapshot and rewrites it with a full durable save,
removing any delta sidecar. `init` creates a new packed-residual-e8 snapshot. `--dim` must be a positive
multiple of 8, and an existing path is refused. With `--file BATCH`, the seed
records fit the base codec; without it, the empty snapshot uses unit base scale
until the first records are written. `inspect` reports count, dim, codec,
`code_nbytes`, lane visibility, checksum, and file bytes (plus delta counts when
present). `search` reports the ranked key, distance, and payload. `search FILE|DIR --where JSON` applies the
same payload predicate as Python before the global top-k; sharded search scans
each shard's full candidate set, so a matching low-ranked record is not lost.
`scan` reports key-ordered pages with `--prefix`, `--where`, `--limit`,
`--start`, `--end`, `--after`, `--before`, `--reverse`, and `--vectors`;
`count` accepts the same filters without a limit; sharded scans merge the union
in global key order. `put`, `put-many`, `delete`, `delete-many`,
`update`, `update-where`, `update-range`, `batch`, `delete-where`, `delete-range`,
`delete-prefix`, `clear`,
`compare-and-set`, and `delete-if` write a single `MYCS3` snapshot with a full
durable save. Writes
require a packed-residual-e8 or packed-e8 snapshot; shard directories stay
read-only. The Node writer does not take the Python lock, so use one writer
process.
`verify` re-checks the `MYCS3` SHA-256 and metadata. `inspect-shards` validates
the `mycelium-shard-portable@1` manifest
and every per-shard checksum before reporting. Every command accepts `--json`.

Exit codes: `0` ok, `2` usage or validation, `3` missing file, shard, or key,
`5` integrity failure. `--where` accepts the predicate documented in
`docs/FILTERS.md`; invalid JSON or an invalid operator exits `2`. The CLI uses only Node built-ins and the local snapshot readers, and is
covered by `node --test tests/db_cli_node.test.mjs`.

## Install into Vant

If you cannot use the npm package, copy the files you need into Vant:

```text
lib/connectors/mycelium.js
lib/connectors/mycelium-snapshot.js
lib/adapters/mycelium.js
lib/mycelium-snapshot.js
lib/payload-filter.js
lib/payload-index.js
lib/mycelium-range.js
lib/sharded-snapshot.js
```

`lib/mycelium-snapshot.js` requires `../../../shared/codec-core.js`, so a
manual copy into a different layout must also provide or adjust that import.
The npm package ships `shared/codec-core.js` at the matching path.

Then use either the connector directly:

```js
const { VectorStorage } = require('../storage/vector');
const { MyceliumConnector } = require('./mycelium');
const { HashEmbedder } = require('../embedders/hash');

const embedder = new HashEmbedder();
const store = new VectorStorage({
  connector: new MyceliumConnector({
    url: 'http://127.0.0.1:8765',
    embed: (text) => embedder.generate(text)
  })
});

const health = await store.connector.connect();
await store.addAsync('doc-1', 'Vant persists memory in a brain...');
const hits = await store.searchAsync('how does memory persist?', { topK: 5 });
```

or the adapter, which also chunks a brain/docs directory:

```js
const { VectorStorage } = require('../storage/vector');
const { HashEmbedder } = require('../embedders/hash');
const { MyceliumAdapter } = require('./mycelium');

const embedder = new HashEmbedder();
const adapter = new MyceliumAdapter({
  VectorStorage,
  embed: (text) => embedder.generate(text),
  url: 'http://127.0.0.1:8765'
});

await adapter.connect();
await adapter.indexBrain('/path/to/vant/docs', { maxFiles: 120 });
const hits = await adapter.search('sidecar contract', { topK: 5 });
await adapter.close();
```

The connector is intentionally async. Vant's sync `add` / `search` / `delete`
surfaces throw a typed `MYCELIUM_ASYNC_ONLY` error instead of silently writing
to the local map or returning an empty result.

## Limits and fit

- Vant's hash embedder is lexical; relevance is modest. Point the connector at
  Vant's active embedder (hash, local, or OpenAI) and keep one width per store.
- The sidecar is a Python process. Reads can use the portable snapshot (T18)
  and single-process writes can use the writable snapshot (T20). The sidecar
  remains the durable WAL/group-commit path for multi-process or crash-heavy
  writes.
- Vant's `lib/geometry` is 3D icosahedral addressing; Mycelium is a D4/E8
  vector index. They compose: geometry gives stable addresses, Mycelium gives
  approximate nearest-neighbor lookup over the addressed content.
- This is a prototype, not a Vant release. No Vant files were modified in this
  repo; use the npm package, or copy the connector and adapter into Vant. The
  snapshot readers also need the shared codec core import path above.
