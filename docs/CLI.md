---
permalink: cli
layout: default
title: "Command-line interface"
description: "python -m mycelium and the installed mycelium console script expose the local database without importing experiments/, web/, or web/functions/."
---

# Command-line interface

`python -m mycelium` and the installed `mycelium` console script expose the
local database without importing `experiments/`, `web/`, or `web/functions/`.
The local database commands are a thin shell over `MyceliumDB` and make no
network calls. The same binary also exposes opt-in network surfaces:
`serve-http`, `serve-snapshots`, `remote-info`, `remote-record`,
`replicate --target-url`, and the colony commands under `forage`. `serve-http`
imports the optional `mycelium_ext` package only when the command runs;
importing `mycelium.cli` does not load extension code.

## Install and run

```bash
pip install mycelium-db
mycelium --version
python -m mycelium --help
```

From a checkout, use `pip install -e .` instead. Both entry points call
`mycelium.cli:main` and behave identically.

## Commands

```text
mycelium [--json] COMMAND ...

init     PATH --dim N [--index INDEX] [--nlist N] [--nprobe N] [--codec CODEC]
         [--residual-bits N] [--lane-visibility public|private]
         [--compact | --no-compact]
         [--select-lane [--candidates FILE] [--min-recall F]]
put      PATH --key KEY --vector JSON [--payload JSON]
put-many PATH --file BATCH
batch    PATH (--file OPS | --ops JSON)
update   PATH --key KEY [--vector JSON] [--payload JSON | --merge-payload JSON]
         [--create]
get      PATH --key KEY
get-many PATH --keys JSON
delete   PATH --key KEY
delete-many PATH --keys JSON
delete-prefix PATH --prefix P [--limit N]
clear    PATH
compare-and-set PATH --key KEY --vector JSON [--payload JSON]
         [--expected-payload JSON] [--expected-vector JSON] [--create]
delete-if PATH --key KEY [--expected-payload JSON] [--expected-vector JSON]
search   PATH --vector JSON [-k N] [--where JSON] [--budget JSON]
         [--calibration FILE] [--source vectors|codes] [--explain]
scan     PATH [--prefix P] [--where JSON] [--limit N] [--after KEY]
         [--before KEY] [--start KEY] [--end KEY] [--reverse] [--vectors]
count    PATH [--where JSON] [--prefix P] [--after KEY] [--before KEY]
         [--start KEY] [--end KEY]
compact  PATH
warm-index PATH
build-payload-index PATH
update-where PATH --where JSON (--payload JSON | --merge-payload JSON)
update-range PATH [--start KEY] [--end KEY] (--payload JSON | --merge-payload JSON)
delete-where PATH --where JSON
delete-range PATH [--start KEY] [--end KEY]
stats    PATH
export   PATH OUTPUT [--format mycs3|mycs4] [--release-lane] [--sort-keys] [--no-timestamps]
import   SOURCE PATH
backup   PATH OUTPUT
restore  BACKUP PATH [--force]
verify   PATH
lane-add ROOT --spec JSON [--metadata JSON] [--overwrite]
lane-recommend --dim N [--report PATH] [--max-bytes N] [--min-recall F]
               [--max-mse F] [--kernel d4|e8|e8-hp|e8-e8]
               [--high-recall] [--near-exact]
               [--verified [--candidates FILE]]
               [--prefer bytes|recall|mse|balanced|latency] [--index INDEX]
vector-shard-train --input FILE --shards N [--dim N] [--metric l2|cosine]
                   [--seed N] [--iterations N] [--output FILE]
vector-shard-route --spec FILE --vector JSON [--nprobe N]
changes PATH [--feed FILE] [--after N] [--limit N] [--consumer NAME]
        [--checkpoint] [--no-save] [--follow] [--interval SECONDS]
        [--max-polls N] [--verify] [--prune-keep N]
backup-snapshot PATH [--root DIR] [--name NAME] [--message TEXT]
backups PATH [--root DIR]
backup-show PATH NAME [--root DIR]
backup-verify PATH NAME [--root DIR]
backup-restore PATH NAME TARGET [--root DIR] [--overwrite]
backup-delete PATH NAME [--root DIR]
backup-prune PATH [--root DIR] [--keep N]
replicate SOURCE [TARGET] [--target-url URL] [--collection NAME]
          [--target-token-env VAR] [--target-token-file FILE] [--after KEY]
          [--expect-count N] [--expect-fit-sha256 HASH] [--keep-extra]
          [--batch-size N] [--dim N] [--dry-run]
serve-http PATH [--host HOST] [--port PORT] [--table NAME] [--key NAME]
            [--vector NAME] [--token TOKEN] [--api-key TOKEN:SCOPE]
            [--cors ORIGIN] [--max-body BYTES] [--read-only]
            [--native-in-workers] [--native-threads N] [--nprobe N]
            [--candidates N] [--calibration FILE] [--max-concurrent N]
            [--request-timeout SECONDS] [--workers N] [--warm-index]
            [--no-preload] [--no-auto-defaults] [--portable]
            [--sql-dialect DIALECT]
serve-snapshots [--snapshot NAME=PATH] [--snapshot-dir DIR]
            [--snapshot-allow TOKEN=NAME[,NAME]] [--host HOST] [--port PORT]
            [--token TOKEN] [--api-key TOKEN:SCOPE] [--cors ORIGIN]
lane-list ROOT [--visibility public|private]
lane-show ROOT LANE_ID
lane-release ROOT LANE_ID [--metadata JSON]
lane     bench LANE_ID [--profile PROFILE] [--backend compute|store]
         [--submitter NAME] [--notes TEXT] [--output FILE]
lane     submit RESULT [--receipt FILE]
lane     verify RESULT [--receipt FILE]
lane     profiles [--check]
forage   run FORAY --out DIR [--max-units N] [--device LABEL] [--shard SHARD]
         [--sign] [--signing-key-env VAR]
forage   verify DIR [--require-signature]
forage   work [DIR]
forage   pools [--dir DIR]
forage   devices [--relay URL] [--token-env VAR] [--passphrase-env VAR]
forage   join [--relay URL] [--token-env VAR] [--passphrase-env VAR]
         [--device ID] [--device-name NAME]
forage   status [--relay URL] [--token-env VAR] [--passphrase-env VAR]
         [--device ID] [--device-name NAME]
forage   publish DIR [--require-signature] [--relay URL] [--token-env VAR]
         [--passphrase-env VAR] [--device ID] [--device-name NAME]
forage   claim FORAY [--expires-minutes N] [--count N] [--relay URL]
         [--token-env VAR] [--passphrase-env VAR] [--device ID]
         [--device-name NAME]
forage   symbiont [FORAY | --pool IDS] --out DIR [--share N] [--max-minutes N]
         [--max-units N] [--expires-minutes N] [--interval-seconds N]
         [--always] [--once] [--publish] [--no-publish] [--require-signature]
         [--sign] [--signing-key-env VAR] [--relay URL] [--token-env VAR]
         [--passphrase-env VAR] [--device ID] [--device-name NAME]
forage   keygen
remote-info URL [--header NAME=VALUE] [--token-file FILE] [--token-env VAR]
remote-record URL INDEX [--header NAME=VALUE] [--token-file FILE]
            [--token-env VAR] [--verify]
branch PATH NAME [--message TEXT] [--parent NAME] [--root DIR]
branches PATH [--root DIR]
branch-log PATH [NAME] [--root DIR]
branch-diff PATH LEFT RIGHT [--root DIR]
branch-merge PATH BASE LEFT RIGHT TARGET [--strategy fail|left|right]
             [--message TEXT] [--root DIR]
branch-checkout PATH NAME TARGET [--overwrite] [--root DIR]
branch-delete PATH NAME [--force] [--root DIR]
branch-gc PATH [--keep N] [--root DIR]
```

`--json` works before or after the command name. Every command supports it.

| Command | Meaning |
| --- | --- |
| `init` | Create a new local database. Refuses to overwrite an existing path. Compact storage is on by default only when `--dim` is a multiple of 8. `--codec` is `packed-residual-e8` (default for a compact multiple of 8), `packed-e8`, `packed-d4` (dimension multiple of 4; default for a compact multiple of 4 that is not a multiple of 8), `scalar-int8` (any dimension), or the opt-in high-recall `packed-residual-e8-hp` or `packed-residual-e8-e8` (dimension multiple of 8; 10 residual bits unless `--residual-bits` sets 2-16). No pilot is a default lane. `--lane-visibility private` keeps the lane (index + codec) local until an export explicitly releases it. `--select-lane` opts in to verified-candidate lane selection at creation and needs compact storage; `--candidates` names a ledger JSON (the committed ledger by default), and `--min-recall` sets the recall@10 floor (0.8 by default). |
| `put` | Write or replace one key. `--vector` is a JSON array of numbers; `--payload` is any JSON value. |
| `put-many` | Write a JSON or JSONL batch. Each record is `{"key", "vector", "payload"}`; `id` is accepted as a key alias. |
| `batch` | Apply ordered `put` and `delete` operations as one atomic WAL frame. See [BATCHES.md](/mycelium/batches). |
| `update` | Replace the vector and/or payload, or shallow-merge a payload object. A missing key returns `updated: false` unless `--create` is given; creating requires `--vector`. |
| `get` | Read one record and print its decoded vector and payload. |
| `delete` | Delete one key. |
| `delete-many` | Delete existing keys from a JSON array. Missing keys are ignored and the command reports `deleted`. |
| `compare-and-set` | Write only when the current payload and/or vector matches. `--create` creates a missing key. A mismatch returns `updated: false`, not an error. |
| `delete-if` | Delete only when the current payload and/or vector matches. Requires at least one expected value. |
| `search` | Squared-L2 nearest-neighbour search over the stored vectors. `--where` filters payloads before ranking; `--budget` adds a query budget and explain record; `--calibration` loads a measured plan receipt; `--source` selects vectors or decoded codes; `--explain` reports the filter plan. See [FILTERS.md](/mycelium/filters) and [BUDGET.md](/mycelium/budget). |
| `scan` | Enumerate records in key order with exclusive `--after` and `--before` bounds, or inclusive `--start` and exclusive `--end` bounds. `--prefix` and `--where` filter; `--reverse` reverses order; `--vectors` includes decoded vectors. See [SCAN.md](/mycelium/scan). |
| `count` | Count all records, or only those matching a payload filter and/or key bounds. `--after` is exclusive lower, `--before` exclusive upper; `--start` is inclusive lower and `--end` exclusive upper. Node accepts a portable shard directory and returns `kind: "sharded"`. |
| `compact` | Flush pending WAL frames into the snapshot and report reclaimed WAL bytes. |
| `warm-index` | Build and persist the configured search index so the first search does not pay the build cost. |
| `build-payload-index` | Build and persist the payload index for filtered search, scan, count, update, and delete. |
| `update-where` | Replace or shallow-merge payloads on every record matching a payload filter; vectors are preserved and the batch is one WAL frame. |
| `update-range` | Replace or shallow-merge payloads for keys in `[start, end)`; vectors are preserved and the batch is one WAL frame. |
| `delete-range` | Delete keys in `[start, end)`; either bound may be omitted. |
| `delete-where` | Delete every record matching a payload filter through one batch-delete frame. A missing filter is an error; use `clear` to delete all. |
| `stats` | Show path, dimension, count, index, compact codec, lane, lane visibility, fit state, WAL state, payload-index state, and snapshot size. |
| `export` | Write a checksummed `MYCS3` or `MYCS4` portable snapshot from a local database. A private lane requires `--release-lane`; the flag publishes the codec recipe and `lane_visibility` in the exported manifest without changing the local database. `--sort-keys` writes records in key order and `--no-timestamps` omits `created` for a reproducible export. |
| `lane-add` | Add a `LaneSpec` JSON object to a local catalog under `private/` or `public/` according to its visibility. `--metadata` stores an arbitrary JSON object. |
| `lane-recommend` | Pick a measured Pareto lane for a dimension, bytes/recall/MSE constraints, and preference. `--high-recall` chooses only the opt-in `e8-hp`/`e8-e8` rows and `--near-exact` requires recall@10 of at least 0.999. `--verified` chooses from the verified real-holdout candidate ledger and `--candidates` names a ledger JSON. The index is a heuristic unless `--index` overrides it. See [HIGH_RECALL.md](/mycelium/high-recall). |
| `vector-shard-train` | Fit deterministic k-means centroids from JSONL/JSON vectors and write a vector shard spec. |
| `vector-shard-route` | Route one vector to its nearest shard and an `nprobe` list. |
| `changes` | Read the opt-in local change feed with an exclusive sequence cursor. |
| `backup-snapshot` | Create a checksummed named backup in a managed backup directory. |
| `backups` | List backup manifests. |
| `backup-show` / `backup-verify` | Show or verify one backup manifest. |
| `backup-restore` | Restore a backup into a new database; `--overwrite` replaces an existing target. |
| `backup-delete` / `backup-prune` | Delete one backup or keep only recent backups. |
| `replicate` | Incrementally copy one local database into a local database or an HTTP target. `--keep-extra` keeps target-only keys; `--dry-run` only compares. |
| `serve-http` | Serve the JSON, D1-style SQLite, and read-only PostgREST-style HTTP API over one Mycelium database. The `/v1/collections/{name}` routes check the name against the SQL catalog and use the served database; SQLite schemas can hold multiple tables for SQL queries. `--read-only` rejects writes; `--token` enables bearer auth and repeatable `--api-key TOKEN:SCOPE` adds read, write, or admin scopes; `--native-threads`, `--nprobe`, and `--candidates` tune search at startup; `--calibration` loads a measured plan receipt for budgeted searches; `--no-auto-defaults` keeps stored index settings and the default native thread pool; `--portable` serves a `MYCS3`/`MYCS4` snapshot read-only and refuses `--workers` above 1 or `--warm-index`; `--sql-dialect` selects the SQL grammar dialect. |
| `serve-snapshots` | Serve `MYCS4` snapshots over HTTP Range requests with optional bearer tokens and per-token snapshot access. |
| `lane-list` | List catalog entries in read order, private first then public. `--visibility` filters one root. |
| `lane-show` | Show one catalog entry by lane id. |
| `lane-release` | Move a private lane to the public root, write the public spec and new hash, and record `released_from`. |
| `lane bench` | Run one lane id on a named fixed corpus profile and write a data-only submission JSON. `--backend store` runs the compact store path; `--profile` defaults to `synthetic-64`. See [LANES.md](/mycelium/lanes). |
| `lane submit` | Validate a data-only lane submission without running its command. `--receipt` writes the validation receipt JSON. |
| `lane verify` | Rebuild the profile and recompute the metrics in a lane submission without running its command. `--receipt` writes the verification receipt JSON. |
| `lane profiles` | List every named corpus profile and its pinned digest. `--check` rebuilds each profile and fails on a moved digest; an optional dependency is reported as skipped. |
| `forage run` | Expand a `mycelium-foray@1` foray, evaluate its lane grid, and write one content-addressed receipt per unit. `--max-units` bounds the run, `--shard` selects a shard, `--device` labels receipts, and `--sign` signs with the key in `--signing-key-env` (default `MYCELIUM_FORAGE_KEY`). |
| `forage verify` | Recompute every receipt in a forage output directory and fail on a mismatch. `--require-signature` refuses an unsigned receipt. |
| `forage keygen` | Print a new base64url Ed25519 seed and its public key. Store the seed in a secret manager, never in a file. Signing needs `mycelium-db[forage]`. |
| `forage work` | Show receipts already on this device, grouped by foray and official pool. It reads `DIR` (default `haul`), verifies each receipt's own hash, and never uses the network. |
| `forage pools` | List the official public pools, their foray names, corpora, and unit counts. `*` combines every pool. `--dir DIR` adds local progress: distinct shards done, receipts, and signed receipts per pool. The catalog is data only and carries no credential. |
| `forage devices` | Pull the colony chain and show the roster with each device's name, last-seen time, current shard, claim count, and receipt count. It marks this device. Accepts the same relay and device options as `join`. |
| `forage join` | Join a colony chain: handshake, pull, add this device, and push. The pairing token and passphrase come from environment variables. `--relay`, `--token-env`, `--passphrase-env`, `--device`, and `--device-name` override the defaults. |
| `forage status` | Pull the colony chain and print counts and the relay roster size. Accepts the same relay and device options as `join`. |
| `forage publish` | Merge receipts from a forage receipt directory into the colony chain and push. `--require-signature` refuses an unsigned receipt. Accepts the same relay and device options as `join`. |
| `forage claim` | Claim up to `--count` free shards for a foray with a lease in `--expires-minutes`. Skips live claims and pushes the updated colony state. Accepts the same relay and device options as `join`. |
| `forage symbiont` | Run a bounded, opt-in symbiont loop on an explicit foray or an official pool. With no foray, `--pool '*'` is the default; it combines the official pools. `--share` is the idle duty cycle, `--max-minutes` caps active time, `--max-units` caps receipts, `--always` disables idle gating, and `--once` runs one unit. Local is the default; `--publish` uses the compute chain, while `--no-publish` forces local even when credentials exist. `--sign` uses `--signing-key-env`; `--require-signature` refuses unsigned receipts. The default token and passphrase variables are `MYCELIUM_SYMBIONT_TOKEN` and `MYCELIUM_SYMBIONT_PASSPHRASE`, so a publishing chain is separate from the primary colony. |
| `remote-info` | Read a remote `MYCS4` header and manifest through HTTP Range requests; reports requests, bytes read, count, dimension, and codec. |
| `remote-record` | Read one remote `MYCS4` record by index through bounded HTTP Range requests. `--verify` re-reads and checks every section. |
| `branch` | Flush the database and create an immutable named snapshot branch with parent, hash, count, dimension, and lane metadata. |
| `branches` | List branch manifests and show `HEAD`. |
| `branch-log` | Walk branch ancestry from `HEAD` or a named branch. |
| `branch-diff` | Compare two branch snapshots: added, removed, and changed keys. |
| `branch-merge` | Three-way merge `base`, `left`, and `right` into a new branch. `fail` stops on conflicts; `left`/`right` resolve them. |
| `branch-checkout` | Restore a branch snapshot into a new writable database and move `HEAD` to it. |
| `branch-delete` | Delete a branch. `HEAD` requires `--force`. |
| `branch-gc` | Keep the newest `N` branches and always keep `HEAD`. |
| `import` | Create a new local database from a portable `MYCS1`/`MYCS2`/`MYCS3`/`MYCS4` snapshot. |
| `backup` | Copy a consistent local snapshot. |
| `restore` | Copy a backup to a new local database path. |
| `verify` | Check a local database or a portable snapshot. |

### Batch files

`put-many` accepts three shapes:

```json
[{"key": "a", "vector": [0.1, 0.2], "payload": {"source": "x"}},
 {"key": "b", "vector": [0.3, 0.4]}]
```

```json
{"items": [{"key": "a", "vector": [0.1, 0.2]}]}
```

```text
{"key": "a", "vector": [0.1, 0.2], "payload": {"source": "x"}}
{"key": "b", "vector": [0.3, 0.4]}
```

Unknown record fields, duplicate keys in one batch, a non-string key, a
non-array vector, and a vector whose length differs from the database dimension
are validation errors.

### Batch operations

`batch` accepts a JSON list or an object with an `items` list:

```json
[{"op": "put", "key": "a", "vector": [0.1, 0.2], "payload": {"source": "x"}},
 {"op": "delete", "key": "b"}]
```

Operations run in order. Deletes of missing keys are ignored. `--file` and
`--ops` are mutually exclusive; an empty list is a successful no-op.

### Export and import

`export` writes the portable format that Node readers consume. It needs a
compact database. `init` enables compact storage by default when `--dim` is a
multiple of 8, using `packed-residual-e8`. For other dimensions, compact
storage is off unless `--compact` is passed; a multiple of 4 that is not a
multiple of 8 then defaults to `packed-d4`, and other dimensions need an
explicit codec such as `scalar-int8`. Use `--no-compact` to disable compact
storage for a multiple-of-8 dimension when portable export is not required.

For a reproducible export, pass `--sort-keys --no-timestamps`. Records are
ordered by key and the volatile `created` field is omitted, so two databases
with the same records and fit produce identical bytes on one zlib
implementation.

`import` reads a portable snapshot and writes a new compact local database,
preserving keys, payloads, dimension, and codec family. A `MYCS3` delta sidecar
is applied when present. The target must not already exist.

### Backup and restore

`backup` flushes the open database, then atomically copies the local `.npz`
snapshot. The copy is self-contained; no WAL is needed because it was flushed
first.

`restore` verifies the backup, then copies it to the target path and removes a
stale `<target>.wal` so old writes cannot replay into the restored generation.
The target must not exist unless `--force` is passed. `restore` expects a local
backup, not a portable snapshot; use `import` for `MYCS3`.

### Verify

`verify` detects the format from the file magic:

- **Local database:** opens a shared read-only handle, replays the WAL without
  repairing it, and checks count, unique keys, finite vectors of the right
  dimension, serializable payloads, and compact codes.
- **Portable snapshot:** checks the magic, SHA-256 checksum when present,
  manifest/code lengths, count, unique keys, finite vectors, and payloads.

Corrupt, truncated, or inconsistent files exit `5`.

### Lanes, forays, and signing

The `lane` and `forage` commands write and verify data-only files. `lane`
commands use the fixed corpus profiles in [LANES.md](/mycelium/lanes). `forage`
commands evaluate a pinned foray grid, write one receipt per unit, and can sign
receipts; the colony actions under `forage` and `forage symbiont` are the only
`forage` commands that use the network. Signing and colony commands need the optional extra
`pip install "mycelium-db[forage]"`. Credentials stay in environment variables:
`MYCELIUM_FORAGE_KEY` for signing, `MYCELIUM_FORAGE_TOKEN` and
`MYCELIUM_FORAGE_PASSPHRASE` for a colony, and `MYCELIUM_FORAGE_RELAY` for the
relay. See [FORAGE.md](/mycelium/forage) for the full contract and
[CODEC_PROPOSALS.md](/mycelium/codec-proposals) for how a lane result enters
review.

## Exit codes

| Code | Name | Meaning |
| ---: | --- | --- |
| `0` | ok | Command completed. |
| `2` | validation | Bad arguments, bad JSON, wrong vector dimension, unsupported operation. |
| `3` | not found | Database, key, batch file, or portable snapshot is missing. |
| `4` | locked / conflict | Another writer holds the lock, a target already exists, or a read-only handle rejected a write. |
| `5` | integrity | A snapshot failed verification, is corrupt, or is truncated. |

Usage errors from argument parsing also exit `2`. With `--json`, they produce
the same error object as any other validation failure.

## JSON schema

Every JSON response uses `schema: "mycelium-cli@1"`.

Success:

```json
{"schema": "mycelium-cli@1", "ok": true, "command": "get", ...}
```

Failure:

```json
{
  "schema": "mycelium-cli@1",
  "ok": false,
  "command": "get",
  "error": {"code": "not_found", "message": "key not found: 'missing'"}
}
```

`command` is `null` when argument parsing fails before a command is selected.
Error codes match the exit-code names: `validation`, `not_found`, `conflict`,
`locked`, `integrity`, plus `internal` for an unexpected failure. Unexpected
internal errors also exit `5`.

Core command fields:

| Command | Fields |
| --- | --- |
| `init` | `path`, `dim`, `index`, `nlist`, `nprobe`, `compact`, `codec`, `lane_visibility`, `count` |
| `put` | `path`, `key`, `count` |
| `put-many` | `path`, `written`, `count` |
| `batch` | `path`, `written`, `deleted`, `count` |
| `update` | `path`, `key`, `updated`, `count` |
| `get` | `path`, `key`, `dim`, `vector`, `payload` |
| `get-many` | `path`, `dim`, `requested`, `found`, `results` |
| `delete` | `path`, `key`, `count` |
| `delete-many` | `path`, `keys`, `deleted`, `count` |
| `delete-prefix` | `path`, `prefix`, `deleted`, `count` |
| `clear` | `path`, `deleted`, `count` |
| `compare-and-set` | `path`, `key`, `updated`, `count` |
| `delete-if` | `path`, `key`, `deleted`, `count` |
| `search` | `path`, `k`, `dim`, `where`, `plan`, `budget`, `results[{key, distance, payload}]` |
| `scan` | `path`, `prefix`, `where`, `limit`, `after`, `before`, `start`, `end`, `reverse`, `has_more`, `next_after`, `results[{key, payload}]`; `--vectors` adds `vector` |
| `count` | `path`, `where`, `prefix`, `after`, `before`, `start`, `end`, `count` |
| `compact` | `path`, `dim`, `count`, `wal_bytes`, `snapshot_bytes`, `compacted` |
| `warm-index` | `path`, `index`, `count`, `built`, `persisted`, `snapshot_bytes` |
| `build-payload-index` | `path`, `built`, `keys`, `fields`, `values`, `postings`, `persisted`, `snapshot_bytes` |
| `update-where` | `path`, `where`, `updated`, `count` |
| `update-range` | `path`, `start`, `end`, `updated`, `count` |
| `delete-range` | `path`, `start`, `end`, `deleted`, `count` |
| `delete-where` | `path`, `where`, `deleted`, `count` |
| `stats` | `path`, `dim`, `count`, `index`, `index_ready`, `compact`, `codec`, `lane`, `space`, `scanned`, `lane_visibility`, `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, `reconstruction`, `wal`, `payload_index`, `snapshot_bytes` |
| `export` | `path`, `output`, `format`, `count`, `dim`, `lane_visibility`, `checksum`, `compressed`, `file_mb` |
| `import` | `source`, `path`, `count`, `dim` |
| `backup` | `path`, `output`, `count`, `bytes` |
| `restore` | `backup`, `path`, `count`, `dim` |
| `verify` | `path`, `kind` (`local` or `portable`), `count`, `dim`, `checks`; portable verification also reports `format` |
| `serve-snapshots` | `host`, `port`, `snapshots` |

Branch, backup, change-feed, lane, remote, and server commands return the
fields shown by their `--json` output and command descriptions above.

`search` distances are squared L2 distances, matching `MyceliumDB.search`.
`--where` accepts the JSON predicate documented in [FILTERS.md](/mycelium/filters);
invalid JSON or an invalid predicate exits 2. `--explain` adds a `plan` object
with `mode` (`index` or `scan`), `indexed`, and `candidate_count`; without the
flag `plan` is `null`. `--budget` accepts the JSON budget documented in
[BUDGET.md](/mycelium/budget) and adds a `budget` explain object; without it `budget`
is `null`. `--source codes` ranks decoded codes instead of stored vectors. `scan --after` is an exclusive key cursor, not an
offset; `next_after` is `null` when `has_more` is false. `stats.snapshot_bytes`
is the on-disk snapshot size, not the WAL size.

## Node CLI

`mycelium-db` (or `npx mycelium-db`) is the Node CLI. `search`, `scan`,
`count`, and `inspect-shards` read portable shard directories. Writes use one
snapshot file and a full save. Node reads and writes all six registered codecs:
`packed-residual-e8`, `packed-e8`, `packed-d4`, `scalar-int8`,
`packed-residual-e8-hp`, and `packed-residual-e8-e8`.

All commands accept `--json`. JSON results go to stdout; JSON errors go to
stderr as `{"ok": false, "code": <exit code>, "error": "..."}`. The Python CLI
uses `mycelium-cli@1` errors on stdout instead. Node exit codes are `0` ok,
`2` usage or validation, `3` missing or not found, and `5` integrity failure.

Run `npx mycelium-db --help` for the Node command list:

```text
mycelium-db init FILE --dim N [--codec CODEC] [--file BATCH] [--json]
mycelium-db compact FILE [--json]
mycelium-db inspect FILE [--json]
mycelium-db get FILE --key KEY [--json]
mycelium-db get-many FILE --keys JSON [--json]
mycelium-db search FILE|DIR --vector JSON [--k N] [--where JSON] [--json]
mycelium-db scan FILE|DIR [--prefix P] [--where JSON] [--limit N]
    [--start KEY] [--end KEY] [--after KEY] [--before KEY]
    [--reverse] [--vectors] [--json]
mycelium-db count FILE [--where JSON] [--prefix P]
    [--start KEY] [--end KEY] [--after KEY] [--before KEY] [--json]
mycelium-db update-where FILE --where JSON (--payload JSON | --merge-payload JSON)
    [--json]
mycelium-db update-range FILE [--start KEY] [--end KEY]
    (--payload JSON | --merge-payload JSON) [--json]
mycelium-db delete-where FILE --where JSON [--json]
mycelium-db delete-range FILE [--start KEY] [--end KEY] [--json]
mycelium-db put FILE --key KEY --vector JSON [--payload JSON] [--json]
mycelium-db put-many FILE --file BATCH [--json]
mycelium-db batch FILE --file OPS [--json]
mycelium-db update FILE --key KEY [--vector JSON] [--payload JSON]
    [--merge-payload JSON] [--create] [--json]
mycelium-db delete FILE --key KEY [--json]
mycelium-db delete-many FILE --keys JSON [--json]
mycelium-db delete-prefix FILE --prefix P [--limit N] [--json]
mycelium-db clear FILE [--json]
mycelium-db compare-and-set FILE --key KEY --vector JSON [--payload JSON]
    [--expected-payload JSON] [--expected-vector JSON] [--create] [--json]
mycelium-db delete-if FILE --key KEY [--expected-payload JSON]
    [--expected-vector JSON] [--json]
mycelium-db verify FILE [--json]
mycelium-db inspect-shards DIR [--json]
mycelium-db doctor [--url URL] [--token TOKEN] [--collection NAME] [--json]
mycelium-db --help
mycelium-db --version
```

`search --k` defaults to 5. `inspect` reads one snapshot, `inspect-shards`
reads a portable shard directory, and `doctor` checks a sidecar URL with an
optional token and collection. The Node library's `search()` returns hits with
`id`; the Node CLI returns `key`. See
[the Node README](https://github.com/dhaupin/mycelium/blob/main/integrations/vant/README.md)
for examples.

## Examples

Create, batch write, query, and inspect:

```bash
python -m mycelium init demo.npz --dim 64
python -m mycelium put-many demo.npz --file batch.jsonl
python -m mycelium batch demo.npz --file ops.json --json
python -m mycelium count demo.npz --where '{"kind":"drop"}' --json
python -m mycelium compact demo.npz --json
python -m mycelium update-where demo.npz --where '{"kind":"drop"}' \
  --merge-payload '{"seen":true}' --json
python -m mycelium count demo.npz --prefix doc- --after doc-0010 --before doc-0020 --json
python -m mycelium update-range demo.npz --start doc-0010 --end doc-0020 \
  --merge-payload '{"seen":true}' --json
python -m mycelium delete-range demo.npz --start doc-0010 --end doc-0020 --json
python -m mycelium delete-where demo.npz --where '{"kind":"drop"}' --json
python -m mycelium get demo.npz --key doc-1 --json
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 --json
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --where '{"bucket": 2, "score": {"$gte": 0.5}}' --json
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --where '{"bucket": 2}' --explain
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --budget '{"bytes_budget": 250000, "recall_target": 0.95}' --json
python -m mycelium get-many demo.npz --keys '["doc-1","missing"]' --json
python -m mycelium delete-prefix demo.npz --prefix scratch- --limit 100 --json
python -m mycelium update demo.npz --key doc-1 \
  --merge-payload '{"state":"ready"}' --json
python -m mycelium scan demo.npz --prefix doc- --limit 50 --json
python -m mycelium compare-and-set demo.npz --key doc-1 \
  --vector '[0.1, 0.2, ...]' --payload '{"state":"ready"}' \
  --expected-payload '{"state":"draft"}' --json
python -m mycelium delete-many demo.npz --keys '["doc-1","doc-2"]' --json
python -m mycelium stats demo.npz
```

Calibrated search needs a receipt that matches the database index and
dimension. The committed `labs/data/search_perf_1m.json` is a 64D `e8ivf`
receipt:

```bash
python -m mycelium init calibrated.npz --dim 64 --index e8ivf
# Write 64D vectors, then choose a measured plan for the recall target.
python -m mycelium search calibrated.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --budget '{"recall_target": 0.95}' \
  --calibration labs/data/search_perf_1m.json --json
```

Move a collection to another machine or language:

```bash
python -m mycelium export demo.npz demo.mycs
python -m mycelium import demo.mycs copy.npz
python -m mycelium verify demo.mycs
```

Back up and restore:

```bash
python -m mycelium backup demo.npz demo-backup.npz
python -m mycelium restore demo-backup.npz demo-restored.npz
python -m mycelium verify demo-restored.npz --json
```

## Lifecycle compatibility

The CLI prefers lifecycle methods when they are present on the public facade:

| Operation | Optional method |
| --- | --- |
| `backup` | `MyceliumDB.backup(output)` |
| `restore` | `MyceliumDB.restore(backup, target)` |
| `import` | `MyceliumDB.import_portable(source, target)` |
| `verify` | `MyceliumDB.verify()` |

When a method is absent, the CLI uses existing public operations: flush plus an
atomic snapshot copy for `backup`, a locked snapshot copy for `restore`,
`MyceliumDB.open(...).put_many(...)` for `import`, and a read-only consistency
check for `verify`. The fallbacks keep the CLI usable with minimal or older
handles; the lifecycle methods are the normal path. A forced `restore` always
uses the local copy path, so `--force` replaces an existing generation even if a
lifecycle restore refuses to.

## Limits

The local database commands expose one writer per path and shared local
readers. SQL, HTTP, replication, and remote snapshots use the opt-in commands
listed above; `serve-http` imports `mycelium_ext` only when it runs. The local
contract does not include multi-writer consensus, cross-shard transactions, or
online rebalancing. See [DB.md](/mycelium/db) for the database contract.
