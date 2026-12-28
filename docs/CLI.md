---
permalink: cli
layout: default
title: "Command-line interface"
description: "python -m mycelium and the installed mycelium console script expose the local database without importing experiments/, web/, or web/functions/."
---

# Command-line interface

`python -m mycelium` and the installed `mycelium` console script are thin
shells over `MyceliumDB` for local commands and make no network calls. Opt-in
network commands are `serve-http`, `serve-snapshots`, `remote-info`,
`remote-record`, `replicate --target-url`, and the colony commands under
`forage`. `serve-http` imports the optional `mycelium_ext` package only when it
runs; importing `mycelium.cli` does not load extension code.

## Install and run

```bash
pip install mycelium-db           # from a checkout: pip install -e .
mycelium --version
python -m mycelium --help
```

Both entry points call `mycelium.cli:main` and behave identically.

## Synopsis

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

`--json` works before or after the command name for every command.

## Commands

| Command | Meaning |
| --- | --- |
| `init` | Create a local database; refuses an existing path. `--dim` sets dimension; see [Storage](#storage-export-and-import). |
| `put` | Write or replace one key; `--vector` is a JSON number array, `--payload` any JSON value. |
| `put-many` | Write a JSON or JSONL batch; see [Batch files](#batch-files-and-operations). |
| `batch` | Apply ordered `put`/`delete` operations as one atomic WAL frame. See [BATCHES.md](/mycelium/batches). |
| `update` | Replace vector/payload or shallow-merge payload. Missing key gives `updated: false` unless `--create` (needs `--vector`). |
| `get` | Read one record with decoded vector and payload. |
| `delete` | Delete one key. |
| `delete-many` | Delete keys from a JSON array; missing keys are ignored and `deleted` is reported. |
| `compare-and-set` | Write only on a matching payload/vector; `--create` creates a missing key. Mismatch returns `updated: false`. |
| `delete-if` | Delete only on a matching payload/vector; needs one expected value. |
| `search` | Squared-L2 search. `--where` prefilters; `--explain` reports the filter plan; `--source` picks vectors or decoded codes; `--budget`/`--calibration` add budgets and measured plans. See [FILTERS.md](/mycelium/filters) and [BUDGET.md](/mycelium/budget). |
| `scan` | Key-order scan. `--after`/`--before` exclusive, `--start` inclusive, `--end` exclusive; `--prefix`/`--where` filter, `--reverse`, `--vectors`. See [SCAN.md](/mycelium/scan). |
| `count` | Count all or filtered records with the same bounds as `scan`. Node accepts a portable shard directory and returns `kind: "sharded"`. |
| `compact` | Flush WAL frames into the snapshot; report reclaimed bytes. |
| `warm-index` | Build and persist the configured search index. |
| `build-payload-index` | Build and persist the payload index for filtered search, scan, count, update, and delete. |
| `update-where` | Replace or shallow-merge payloads on matches; vectors kept; one WAL frame. |
| `update-range` | Same for keys in `[start, end)`; vectors kept; one WAL frame. |
| `delete-range` | Delete keys in `[start, end)`; either bound is optional. |
| `delete-where` | Delete matches in one batch-delete frame. A missing filter is an error; use `clear` for all. |
| `stats` | Show database and storage state; fields are listed below. |
| `export` | Write checksummed `MYCS3`/`MYCS4`; see [Storage](#storage-export-and-import). |
| `lane-add` | Add a `LaneSpec` JSON object to `private/` or `public/` by visibility; `--metadata` stores JSON metadata. |
| `lane-recommend` | Pick a measured Pareto lane by dimension, byte/recall/MSE limits, and preference. `--high-recall` uses only opt-in `e8-hp`/`e8-e8`; `--near-exact` needs recall@10 >= 0.999; `--verified` uses the verified ledger (or `--candidates`); `--index` overrides the heuristic. See [HIGH_RECALL.md](/mycelium/high-recall). |
| `vector-shard-train` | Fit deterministic k-means centroids from JSON/JSONL vectors; write a vector shard spec. |
| `vector-shard-route` | Route one vector to its nearest shard and an `nprobe` list. |
| `changes` | Read the opt-in local change feed with an exclusive sequence cursor. |
| `backup-snapshot` | Create a checksummed named backup in a managed directory. |
| `backups` | List backup manifests. |
| `backup-show` / `backup-verify` | Show or verify one backup manifest. |
| `backup-restore` | Restore into a new database; `--overwrite` replaces an existing target. |
| `backup-delete` / `backup-prune` | Delete one backup or keep only recent backups. |
| `replicate` | Incrementally copy a local database to a local database or HTTP target; `--keep-extra` keeps target-only keys; `--dry-run` only compares. |
| `serve-http` | Serve the JSON, D1-style SQLite, and read-only PostgREST HTTP API over one database. `/v1/collections/{name}` checks the SQL catalog and uses the served database; SQLite schemas can hold multiple tables for SQL queries. `--read-only` rejects writes; `--token` enables bearer auth and repeatable `--api-key TOKEN:SCOPE` adds read/write/admin scopes; `--native-threads`, `--nprobe`, `--candidates` tune startup search; `--calibration` loads a measured plan; `--no-auto-defaults` keeps stored index settings and default native threads; `--portable` serves `MYCS3`/`MYCS4` read-only (refuses `--workers` > 1 or `--warm-index`); `--sql-dialect` picks the grammar. |
| `serve-snapshots` | Serve `MYCS4` snapshots over HTTP Range requests with optional bearer tokens and per-token access. |
| `lane-list` | List catalog entries in read order, private then public; `--visibility` filters one root. |
| `lane-show` | Show one catalog entry by lane id. |
| `lane-release` | Move a private lane to the public root; write the public spec and new hash; record `released_from`. |
| `lane bench` | Run one lane id on a fixed profile and write a data-only submission JSON; `--backend store` uses the compact store; `--profile` defaults to `synthetic-64`. See [LANES.md](/mycelium/lanes). |
| `lane submit` | Validate a submission without running its command; `--receipt` writes the validation receipt. |
| `lane verify` | Rebuild the profile and recompute metrics without running the command; `--receipt` writes the verification receipt. |
| `lane profiles` | List named profiles and pinned digests; `--check` rebuilds and fails on drift, skipping a missing optional dependency. |
| `import` | Create a new local database from a portable `MYCS1`/`MYCS2`/`MYCS3`/`MYCS4` snapshot. |
| `backup` | Copy a consistent local snapshot. |
| `restore` | Copy a backup to a new local database path. |
| `verify` | Check a local database or a portable snapshot. |
| `remote-info` | Read a remote `MYCS4` header and manifest over HTTP Range requests; report requests, bytes read, count, dimension, and codec. |
| `remote-record` | Read one remote record by index over bounded HTTP Range requests; `--verify` re-reads and checks every section. |
| `branch` | Flush and create an immutable named snapshot branch with parent, hash, count, dimension, and lane metadata. |
| `branches` | List branch manifests and show `HEAD`. |
| `branch-log` | Walk branch ancestry from `HEAD` or a named branch. |
| `branch-diff` | Compare two branches: added, removed, and changed keys. |
| `branch-merge` | Three-way merge `base`, `left`, `right` into a new branch; `fail` stops on conflicts, `left`/`right` resolve. |
| `branch-checkout` | Restore a branch into a new writable database and move `HEAD` to it. |
| `branch-delete` | Delete a branch; `HEAD` needs `--force`. |
| `branch-gc` | Keep the newest `N` branches and always keep `HEAD`. |

### Forage commands

`devices`, `join`, `status`, `publish`, and `claim` accept `--relay`,
`--token-env`, `--passphrase-env`, `--device`, and `--device-name`. The pairing
token and passphrase come from environment variables and are never written to
disk.

| Command | Meaning |
| --- | --- |
| `forage run` | Expand a `mycelium-foray@1` grid; write one content-addressed receipt per unit. `--max-units` bounds, `--shard` selects, `--device` labels, `--sign` signs with `--signing-key-env` (default `MYCELIUM_FORAGE_KEY`). |
| `forage verify` | Recompute every receipt in a directory; fail on mismatch; `--require-signature` refuses unsigned receipts. |
| `forage keygen` | Print a base64url Ed25519 seed and public key; keep the seed in a secret manager, never a file. Keygen and signing need `mycelium-db[forage]`. |
| `forage work` | Show local receipts grouped by foray and official pool; reads `DIR` (default `haul`), verifies each receipt hash, and never uses the network. |
| `forage pools` | List official pools, foray names, corpora, and unit counts; `*` combines all. `--dir DIR` adds local progress (distinct shards, receipts, signed receipts). The catalog is data only, with no credential. |
| `forage devices` | Pull the colony chain and show the roster: name, last-seen time, current shard, claim count, and receipt count; marks this device. |
| `forage join` | Join a colony chain: handshake, pull, add this device, and push. |
| `forage status` | Pull the chain and print counts and the relay roster size. |
| `forage publish` | Merge a receipt directory into the colony chain and push; `--require-signature` refuses unsigned receipts. |
| `forage claim` | Claim up to `--count` free shards with a lease in `--expires-minutes`; skip live claims and push state. |
| `forage symbiont` | Bounded opt-in loop on a foray or official pool; no foray defaults to `--pool '*'` (all official pools). `--share` is the idle duty cycle, `--max-minutes` caps active time, `--max-units` caps receipts, `--always` disables idle gating, `--once` runs one unit. Local is the default; `--publish` uses the compute chain, `--no-publish` forces local even with credentials. `--sign` uses `--signing-key-env`; `--require-signature` refuses unsigned receipts. Default token, passphrase, and signing-key variables are `MYCELIUM_SYMBIONT_TOKEN`, `MYCELIUM_SYMBIONT_PASSPHRASE`, and `MYCELIUM_SYMBIONT_KEY`, separate from the primary colony. |

### Batch files and operations

`put-many` accepts a JSON array, an object with an `items` list, or JSONL with
one record per line:

```json
[{"key": "a", "vector": [0.1, 0.2], "payload": {"source": "x"}},
 {"key": "b", "vector": [0.3, 0.4]}]
```

Each record is `{"key", "vector", "payload"}`; `id` is accepted as a key alias.
Unknown fields, duplicate keys in one batch, a non-string key, a non-array
vector, and a wrong-length vector are validation errors.

`batch` accepts a JSON list or an object with an `items` list:

```json
[{"op": "put", "key": "a", "vector": [0.1, 0.2], "payload": {"source": "x"}},
 {"op": "delete", "key": "b"}]
```

Operations run in order; deletes of missing keys are ignored. `--file` and
`--ops` are mutually exclusive, and an empty list is a successful no-op.

### Storage, export, and import

`init` uses compact storage by default when `--dim` is a multiple of 8 with
`packed-residual-e8`. A multiple of 4 that is not a multiple of 8 needs
`--compact` and then defaults to `packed-d4`; other dimensions need `--compact`
and an explicit `--codec` such as `scalar-int8`. `--no-compact` disables compact
storage for a multiple-of-8 dimension. `--codec` also accepts `packed-e8`
(dimension multiple of 8) and the opt-in high-recall
`packed-residual-e8-hp` and `packed-residual-e8-e8` (dimension multiple of 8;
10 residual bits by default). `--residual-bits` accepts 2-8 for
`packed-residual-e8` and 2-16 for the high-recall codecs. No pilot is a default
lane. `--lane-visibility private` keeps the lane (index + codec) local until an
export explicitly releases it. `--select-lane` opts in to verified-candidate
lane selection at creation and needs compact storage; `--candidates` names a
ledger JSON (default: committed ledger) and `--min-recall` sets the recall@10
floor (default 0.8).

`export` writes the portable format Node readers consume and needs a compact
database. A private lane requires `--release-lane`, which publishes the codec
recipe and `lane_visibility` in the manifest without changing the local
database. For reproducible bytes on one zlib implementation, pass
`--sort-keys --no-timestamps`: records are ordered by key and the volatile
`created` field is omitted.

`import` reads a portable snapshot into a new compact local database,
preserving keys, payloads, dimension, and codec family; a `MYCS3` delta sidecar
is applied when present. The target must not exist.

### Backup, restore, and verify

`backup` flushes the open database, then atomically copies the local `.npz`
snapshot; the copy is self-contained and needs no WAL.

`restore` verifies the backup, copies it to the target, and removes a stale
`<target>.wal` so old writes cannot replay into the restored generation. The
target must not exist unless `--force` is passed. It expects a local backup,
not a portable snapshot; use `import` for `MYCS3`.

`verify` detects the format from the file magic:

- **Local database:** opens a shared read-only handle, replays the WAL without
  repairing it, and checks count, unique keys, finite vectors of the right
  dimension, serializable payloads, and compact codes.
- **Portable snapshot:** checks the magic, SHA-256 checksum when present,
  manifest/code lengths, count, unique keys, finite vectors, and payloads.

Corrupt, truncated, or inconsistent files exit `5`.

### Lanes, forays, and signing

`lane` and `forage` write and verify data-only files. `lane` uses the profiles
`fixed-64`, `fixed-128`, `fixed-128-lg`, `fixed-384`, `fixed-768`,
`uci-iris-8`, `uci-wine-16`, `uci-cancer-32`, `digits-64`, and `synthetic-64`
in [LANES.md](/mycelium/lanes). `forage` evaluates a pinned grid and writes one
receipt per unit; the colony actions and `forage symbiont` are the only
network-using forage commands. Keygen, signing, signed-receipt verification,
and colony commands need `pip install "mycelium-db[forage]"`. Credentials stay in environment variables:
`MYCELIUM_FORAGE_KEY` for signing, `MYCELIUM_FORAGE_TOKEN` and
`MYCELIUM_FORAGE_PASSPHRASE` for a colony, and `MYCELIUM_FORAGE_RELAY` for the
relay. See [FORAGE.md](/mycelium/forage), [SYMBIONT.md](/mycelium/symbiont),
and [CODEC_PROPOSALS.md](/mycelium/codec-proposals).

```bash
export MYCELIUM_FORAGE_KEY='...'
python -m mycelium forage run foray.json --out receipts/ --sign
python -m mycelium forage verify receipts/ --require-signature

export MYCELIUM_FORAGE_TOKEN='GS1-...' MYCELIUM_FORAGE_PASSPHRASE='...'
python -m mycelium forage join --device-name hypha-1
python -m mycelium forage publish receipts/receipts/

python -m mycelium forage symbiont --pool '*' --out haul --max-units 1 --once --always
```

## Exit codes

| Code | Name | Meaning |
| ---: | --- | --- |
| `0` | ok | Command completed. |
| `2` | validation | Bad arguments, bad JSON, wrong vector dimension, unsupported operation. |
| `3` | not found | Database, key, batch file, or portable snapshot is missing. |
| `4` | locked / conflict | Another writer holds the lock, a target already exists, or a read-only handle rejected a write. |
| `5` | integrity | A snapshot failed verification, is corrupt, or is truncated. |

Argument-parsing errors also exit `2`; with `--json` they produce the same
error object as any other validation failure.

## JSON output

Every JSON response uses `schema: "mycelium-cli@1"`.

```json
{"schema": "mycelium-cli@1", "ok": true, "command": "get", ...}
```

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
`locked`, `integrity`, plus `internal` for an unexpected failure, which also
exits `5`.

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

`search` distances are squared L2, matching `MyceliumDB.search`. `--where`
takes the predicate in [FILTERS.md](/mycelium/filters); invalid JSON or a bad
predicate exits 2. `--explain` adds a `plan` object with `mode` (`index` or
`scan`), `indexed`, and `candidate_count`; without it `plan` is `null`.
`--budget` takes the budget in [BUDGET.md](/mycelium/budget) and adds a `budget`
explain object; without it `budget` is `null`. `--source codes` ranks decoded
codes instead of stored vectors. `scan --after` is an exclusive key cursor, not
an offset; `next_after` is `null` when `has_more` is false.
`stats.snapshot_bytes` is the on-disk snapshot size, not the WAL size.

## Node CLI

`mycelium-db` (or `npx mycelium-db`) is the Node CLI. `search`, `scan`, `count`,
and `inspect-shards` read portable shard directories. Writes use one snapshot
file and a full save. Node reads and writes all six codecs:
`packed-residual-e8`, `packed-e8`, `packed-d4`, `scalar-int8`,
`packed-residual-e8-hp`, and `packed-residual-e8-e8`.

All commands accept `--json`. JSON results go to stdout; JSON errors go to
stderr as `{"ok": false, "code": <exit code>, "error": "..."}`. The Python CLI
uses `mycelium-cli@1` errors on stdout instead. Node exit codes are `0` ok, `2`
usage or validation, `3` missing or not found, and `5` integrity or unexpected
failure.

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

```bash
python -m mycelium init demo.npz --dim 64
python -m mycelium put-many demo.npz --file batch.jsonl
python -m mycelium batch demo.npz --file ops.json --json
python -m mycelium get demo.npz --key doc-1 --json
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --where '{"bucket": 2, "score": {"$gte": 0.5}}' --json
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --where '{"bucket": 2}' --explain
python -m mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --budget '{"bytes_budget": 250000, "recall_target": 0.95}' --json
python -m mycelium scan demo.npz --prefix doc- --limit 50 --json
python -m mycelium count demo.npz --where '{"kind":"drop"}' --json
python -m mycelium compact demo.npz --json
python -m mycelium update-where demo.npz --where '{"kind":"drop"}' \
  --merge-payload '{"seen":true}' --json
python -m mycelium update demo.npz --key doc-1 \
  --merge-payload '{"state":"ready"}' --json
python -m mycelium compare-and-set demo.npz --key doc-1 \
  --vector '[0.1, 0.2, ...]' --payload '{"state":"ready"}' \
  --expected-payload '{"state":"draft"}' --json
python -m mycelium stats demo.npz
```

Calibrated search needs a receipt that matches the database index and
dimension; the committed `labs/data/search_perf_1m.json` is a 64D `e8ivf`
receipt:

```bash
python -m mycelium init calibrated.npz --dim 64 --index e8ivf
python -m mycelium search calibrated.npz --vector "[0.1, 0.2, ...]" -k 5 \
  --budget '{"recall_target": 0.95}' \
  --calibration labs/data/search_perf_1m.json --json
```

Move, back up, and restore:

```bash
python -m mycelium export demo.npz demo.mycs
python -m mycelium import demo.mycs copy.npz
python -m mycelium verify demo.mycs
python -m mycelium backup demo.npz demo-backup.npz
python -m mycelium restore demo-backup.npz demo-restored.npz
python -m mycelium verify demo-restored.npz --json
```

## Lifecycle compatibility and limits

The CLI prefers lifecycle methods when present: `backup` uses
`MyceliumDB.backup(output)`, `restore` uses
`MyceliumDB.restore(backup, target)`, `import` uses
`MyceliumDB.import_portable(source, target)`, and `verify` uses
`MyceliumDB.verify()`. When absent, it falls back to flush plus an atomic
snapshot copy for `backup`, a locked snapshot copy for `restore`,
`MyceliumDB.open(...).put_many(...)` for `import`, and a read-only consistency
check for `verify`. A forced `restore` always uses the local copy path, so
`--force` replaces an existing generation even if a lifecycle restore refuses
to.

Local commands expose one writer per path and shared local readers. SQL, HTTP,
replication, and remote snapshots use the opt-in commands above; `serve-http`
imports `mycelium_ext` only when it runs. The local contract does not include
multi-writer consensus, cross-shard transactions, or online rebalancing. See
[DB.md](/mycelium/db) for the database contract.
