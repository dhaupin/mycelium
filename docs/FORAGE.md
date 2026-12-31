---
permalink: forage
layout: default
title: "Pinned forays and colonies"
description: "Run a pinned lane grid, verify and sign receipts, and sync a colony over a Gistory chain with the data-only forage commands."
---

# Pinned forays and colonies

`mycelium forage` runs one pinned lane grid, writes data-only receipts, and can
sign them. A colony is a shared Gistory chain that carries those receipts
between devices. The commands never run submitted code or write a credential to
disk.

Install the optional `forage` crypto extra before `forage keygen`, signing,
verifying a signed receipt, or using a colony:

```bash
pip install "mycelium-db[forage]"
```

From a checkout, install the same extra with
`pip install -e '.[forage]'`.

`forage run` and `forage verify` on unsigned receipts work with the base
install. The base install depends on `gistory-sync>=1.3.0` for transport; the
`forage` extra adds `cryptography>=42` for Ed25519 signatures and Gistory's
AES-GCM framing.

## Official pools

The official pools are a shipped catalog of public forays, not a chain and not
a membership. `mycelium forage pools` lists them; `*` combines all of them.

```bash
mycelium forage pools
mycelium forage symbiont --pool '*' --out ./haul --max-units 1 --once --always
```

The symbiont runs locally unless `--publish` is passed or both credential
variables (`MYCELIUM_SYMBIONT_TOKEN` and `MYCELIUM_SYMBIONT_PASSPHRASE` by
default) are set and `--no-publish` is not passed. Contribute to an official
pool without joining anything; publish to your own colony, or any colony whose
token you hold, when you choose. See [Symbiont mode](/mycelium/symbiont).

## See your work

`forage work` reads a receipt directory and groups it by foray and official
pool. `forage pools --dir` compares the local receipts with each pool's full
unit count:

```bash
mycelium forage work ./haul
mycelium forage pools --dir ./haul
```

Both commands are read-only and local. `work` verifies each receipt's own hash;
it does not recompute the measurement. Use `forage verify` for that. Neither
command uploads anything, chooses a default, or changes a collection.

## In the browser

Two site pages show the same views without the CLI:

- [Official pools](https://mycelium.creadev.org/pools) reads a local haul folder
  in the tab and shows the same pool progress as `forage pools --dir`: units
  done per pool, signed and unsigned receipts, and what is left. No token is
  needed, and the files never leave the browser.
- [Colony view](https://mycelium.creadev.org/colony) reads a colony roster over
  the relay when you enter a pairing token and passphrase and press a button.
  It shows the same fields as `forage devices`: name, last seen, current shard,
  claims, and receipt count. It can also join the browser as a device, which
  pushes one encrypted snapshot. The passphrase and token stay in the tab and
  are never written to disk.

The browser client speaks the same Gistory protocol as the CLI and defaults to
the self-hosted relay at `https://mycelium-sync.creadev.org`. It counts
receipts by shard and signature presence; it does not recompute receipt
metrics, hashes, or Ed25519 signatures. Use `forage verify` for that. The
roster is a view, not an authority: write access is chain-wide and a device
leaves by losing the chain credentials.

Relay calls in the browser use the vendored `@creadev.org/qos` `0.7.2` helpers
in `web/public/js/vendor/creadev-qos/`. Each attempt gets a fresh 15-second
timeout signal. Idempotent reads retry twice with exponential backoff and honor
`Retry-After`; handshake and push are single-attempt. A small circuit breaker
opens after five failed relay calls for 30 seconds and fails fast with a
`circuit_open` error. Update the vendored copies with
`node scripts/vendor_qos.mjs` after a version bump.

## Run and verify a foray

A foray is a JSON manifest with schema `mycelium-foray@1`. It names a corpus
profile and hash, pins the code version and harness, and gives the grid of lane
specs to evaluate.

```bash
mycelium forage run foray.json --out receipts/
mycelium forage verify receipts/
```

`forage run` expands the grid and writes one content-addressed receipt per unit
to `<out>/receipts/<shard>.json`. It refuses a corpus whose hash does not match
the manifest. Use `--max-units N` to stop early, `--device LABEL` to label the
receipts, or `--shard ID` (repeatable) to run only named shards.

`forage verify` recomputes every receipt and fails on a moved metric or hash.
It also reports how many receipts are unsigned. `--require-signature` fails when
any receipt is unsigned.

## Sign receipts

`mycelium forage keygen` prints a base64url Ed25519 seed and its public key.
Keep the seed in a secret manager, never in a file. Set it in the environment
named by `--signing-key-env` (default `MYCELIUM_FORAGE_KEY`):

```bash
export MYCELIUM_FORAGE_KEY='...'
mycelium forage run foray.json --out receipts/ --sign
mycelium forage verify receipts/ --require-signature
```

A signed receipt carries an `ed25519:<public>:<signature>` value over its
`receipt_hash`. Verification checks the signature when present. Signing needs
`mycelium-db[forage]`.

## Join a colony

A colony is a Gistory chain. Use the pairing token and passphrase for your
Gistory colony chain (Mycelium does not create chains); keep them in
environment variables:

```bash
export MYCELIUM_FORAGE_TOKEN='GS1-...'
export MYCELIUM_FORAGE_PASSPHRASE='...'
mycelium forage join --device-name hypha-1
mycelium forage status
mycelium forage publish receipts/receipts/
```

`join` registers this device and pushes the merged colony state. `status` pulls
the chain and reports counts and the roster size. `publish` merges receipts
from a forage receipt directory into the chain and pushes.

A claim gives a device a short lease on free shards:

```bash
mycelium forage claim foray.json --count 2 --expires-minutes 15
mycelium forage run foray.json --out receipts/ --shard <shard> --sign
```

Claims are last-write-wins by expiry, and live claims are skipped. Receipts
merge as a set; a receipt whose hash does not match is refused.

To see the roster and what each device has contributed:

```bash
mycelium forage devices
```

The view pulls and decrypts the chain locally, then prints each device's name,
last-seen time, current shard, claim count, and receipt count. It is a view, not
an authority: write access is chain-wide, and the roster is advisory. A device
leaves by losing the chain credentials; there is no pool membership to revoke.

## Keep a local colony store

Every colony command re-reads the chain, and a device that is offline has
nothing to show. Pass `--store DIR` (or set `MYCELIUM_FORAGE_STORE`) and each
command records what it learned in that directory: the handshake, the shards
this device claimed, the signed receipts it published, and the head it last
read.

```bash
export MYCELIUM_FORAGE_STORE="$HOME/.mycelium/colony"
mycelium forage join --device-name hypha-1
mycelium forage claim foray.json --count 1
mycelium forage publish receipts/receipts/
mycelium forage store            # answers from disk, no relay
```

`forage store` prints the head, the roster, the claimed shards, and the receipt
hashes. It never contacts the relay, so it works on a plane and in a script that
only needs to know what this device already did. It also refuses a path that
holds no store instead of answering with an empty colony, so a mistyped `--store`
fails loudly and a reader never invents a state.

The directory holds one colony. `journal.jsonl` is an append-only log with a
CRC on every line, and `state.json` is a checkpoint of it; opening the store
replays the journal past the checkpoint. A process killed mid-write leaves a
torn last line, which is truncated and counted; a damaged line anywhere else
stops the store with an error instead of guessing. Two processes may use one
directory: writers serialize on a lock and replay each other's lines, and
readers need no lock.

What it does not do: it is not a cache of chain payloads, not an authority on
who owns a shard, and not a substitute for the relay. Treat everything the relay
returns as untrusted input: a blob that does not decrypt is an error, never an
empty colony, so nothing is swallowed to keep a command moving. Nothing is encrypted
beyond what the OS provides, so keep the directory with the same care as the
receipts it describes. Recording happens after a command succeeds, so a process
killed between a successful push and its record loses only that record; the
next `status` fills it in from the chain.

## Opt in to idle-cycle foraging

`mycelium forage symbiont` is the bounded, opt-in version of a forager. It runs
a pinned foray only while the host is idle, uses a separate compute chain, and
never reads the user's collection. See [Symbiont mode](/mycelium/symbiont) for the consent
contract, the `--share`/`--max-minutes` caps, and the verification rule.

The default relay is `https://gistory.creadev.org`. Set `MYCELIUM_FORAGE_RELAY`
or pass `--relay` to use another relay, including the self-hosted
`https://mycelium-sync.creadev.org`. `--token-env` and `--passphrase-env` name
other environment variables for the credentials, and `--device` selects a
stable device id instead of one derived from `--device-name`.

The token must be a `GS1-<chainId>.<writeSecret>` pairing token. The commands
never write the token, passphrase, or signing key to disk. Colony commands need
`mycelium-db[forage]` for AES-GCM encryption and decryption.

## Command reference

See [CLI.md](/mycelium/cli) for every option and the JSON output fields. For the
lane profiles that a foray can pin, see [LANES.md](/mycelium/lanes) and
[CODEC_PROPOSALS.md](/mycelium/codec-proposals).
