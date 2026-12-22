# PRD - encrypted, portable, airgapped artifacts

**Version:** 0.1 draft
**Status:** proposed
**Owner:** unassigned
**Updated:** 2026-12-21 (Vant horcrux interop resolved)
**Related:** [PRD.md](PRD.md), [PRD_FEATURES.md](PRD_FEATURES.md),
[docs/FORMAT.md](../docs/FORMAT.md), [docs/SITE_SECURITY.md](../docs/SITE_SECURITY.md),
[docs/BACKUPS.md](../docs/BACKUPS.md), [labs/DECISIONS.md](DECISIONS.md) (ADR-55),
[docs/PUBLISHING.md](../docs/PUBLISHING.md)

## Agent brief

- **Build:** an opt-in envelope, `MYCE1`, that seals any Mycelium artifact
  (a `MYCS3`/`MYCS4` portable snapshot, a backup file, or a raw snapshot copy)
  into one portable file and opens it back. The cipher, KDF, and key wrapping
  live in the Rust core and are exposed to Python and to WASM. A reader can
  verify integrity without the key. Search over a sealed artifact is
  client-side: the host serves opaque chunks.
- **Start here:** `crates/mycelium-core/src/crypto.rs` (new),
  `mycelium/envelope.py` (new), `mycelium/crypto.py` (new, native binding),
  `tests/test_crypto_envelope.py` (new). Read `docs/FORMAT.md` and ADR-55
  first; `MYCS3` and `MYCS4` are frozen and are **not** modified by this PRD.
- **Do not:** make encryption the default; put the DEK or any key material in
  the artifact; add server-side search over ciphertext in v1; add searchable
  symmetric encryption (trapdoors/SSE); add convergent encryption; ship a
  second cipher implementation in Python or JavaScript; log, echo, or place a
  key in `argv`; change `MYCS3`/`MYCS4` bytes; claim protection from a live
  attacker who holds the key.
- **Done when:** the tamper matrix, wrong-key, truncation, chunk-swap, and
  cross-file splice tests all fail closed; golden vectors are pinned; `mycelium
  seal`, `open`, and `seal-verify` work; a throughput receipt is committed;
  `docs/ENCRYPTION.md` states exactly what leaks; the default run mode is
  unchanged.
- **Blocked by:** nothing. The native wheel already ships for four platforms
  and the WASM build already exists.
- **Read next:** `docs/REMOTE.md` (range reads), `srv/CONTRACT.md` (sidecar),
  `mycelium/snapshot_server.py` (the dumb-host shape this PRD assumes).

## Problem

Mycelium's current privacy story is policy, not cryptography. `lane_visibility`
gates export and portable-shard acceptance, and a private lane refuses to
export without `release_lane=True`; but a `MYCS3` or `MYCS4` artifact is
plaintext, a `BackupStore` entry is a byte copy, and `verify()` is a checksum,
not a secret. Anyone holding the file reads every vector and every payload.

That is a real gap for the two situations this project already serves. This PRD
names them **T1** and **T2** everywhere below:

1. **T1, stolen or compromised media.** Portable and airgapped transfer. A `MYCS4` artifact on a USB stick, a
   laptop that travels, or a factory-floor machine that is patched by hand.
   The file *is* the risk; there is no server to authenticate against.
2. **T2, an untrusted host operator.** A sidecar or `serve-http` process running on
   somebody else's machine, or in a shared VM, holding a snapshot it should not
   be able to read.

Two facts make this urgent rather than theoretical:

- **E8/D4 codes are near-invertible.** An attacker holding the code blob
  decodes approximate embeddings. Encrypting payloads while shipping codes in
  the clear is not confidentiality. Any mode has to cover codes, which means it
  also covers the index.
- **`MYCS4`'s value is bounded random access.** `RangeSource`,
  `snapshot_server`'s `If-Match`/range support, `VectorShardedRemote`'s
  `nprobe` fanout, and `remote-record` all depend on reading a slice. A single
  whole-file AEAD would delete that property. The envelope therefore has to be
  chunked.

## Goals

1. `seal` then `open` round-trips any `MYCS3`, `MYCS4`, or backup file, and the
   opened bytes are identical to the input (SHA-256 compared).
2. Any single-byte change in the header, any chunk, or any wrapped key makes
   `open` fail with a stable error code and leaves no partial output file.
3. A wrong passphrase, wrong recipient key, or wrong share set fails closed the
   same way. No plaintext is written before authentication succeeds.
4. `seal-verify --receipt` proves ciphertext integrity with no key, and
   `--pubkey` proves who sealed it.
5. One artifact opens for several recipients (passphrase, X25519, hardware
   key), and an M-of-N share split opens only when M shares are present. Shares
   are written in the shard record shape `dhaupin/vant` already uses, so a Vant
   carrier can print or scan them without new Mycelium code.
6. `EnvelopeReader` reads at chunk granularity, so a host can serve ciphertext
   ranges and a client decrypts only the chunks it touches. The test asserts
   that fetching N chunks costs N chunks of I/O.
7. Sealing is non-deterministic by default (fresh DEK, fresh nonces), and
   deterministic only under an explicit test spec.
8. A throughput receipt exists for seal and open on the reference host, and the
   plaintext default is unchanged in every command and constructor.
9. Nothing about a key reaches logs, `/health`, `stats()`, `verify()` output, or
   process arguments.

## Non-goals

These are the wrong turns an agent is most likely to take. All are out of scope
without a new ADR:

- **Making encryption the default.** The user's rule: opt-in unless it is a
  total win. It is not, because it costs the native wheel, a key ceremony, and
  client-side search.
- **Searchable encryption / trapdoors (SSE).** Leaks access patterns, query
  equality, and result sizes; every homegrown variant has been broken. Not
  happening.
- **Convergent encryption** (key derived from content). Leaks equality between
  artifacts and enables confirmation attacks.
- **Plaintext routing with encrypted codes** (the "encrypted but fast ANN"
  mode). It leaks cluster geometry. It is a v2 research item with its own ADR
  and leakage doc, not a v1 feature, and no code should imply it exists.
- **Server-side search over ciphertext.** v1 decrypts client-side. A host that
  holds a key is not a zero-knowledge host.
- **Encrypting the live local store in place.** v1 seals *artifacts* (export,
  backup, transfer). A working database file is the operating system's disk
  encryption problem, and a half-encrypted WAL is a durability hazard.
- **Protection from a live attacker with the key.** If the process is
  compromised while it holds a key, plaintext is visible. Say so in the docs.
- **Traffic, size, or timing analysis resistance.** Ciphertext length leaks the
  plaintext length; a host sees which chunks a client fetches.
- **Key escrow, recovery services, HSM/FIPS compliance claims.**

## Scope

**v1 (this PRD):** the `MYCE1` envelope over files, the Rust cipher/KDF/wrap
implementation, the Python API, a WASM reader, the `seal` / `open` /
`seal-verify` CLI, a detached receipt, the tamper matrix, golden vectors,
throughput and cost receipts, and `docs/ENCRYPTION.md`.

**v1.1 (same PRD, second slice):** the doors. `serve-http --portable` and
`mycelium_ext`'s SQL door accept a sealed artifact plus a key source and
decrypt to a private temporary file at open. `BackupStore.create(encrypt=True)`
writes `.myce`. The sidecar reports `encrypted: true` in `/health` and never
the key.

**v2 (not this PRD):** a `MYCS5` section format with per-section encryption and
an explicit leakage contract, and an `EnvelopeRangeSource` that decrypts only
fetched chunks for the remote path. Both need an ADR.

**Boundary:** v1 changes no existing format, adds no default, and adds no new
dependency to the base install.

## Design

### Why an envelope, not a new snapshot version

`MYCS3` and `MYCS4` are frozen (ADR-55). A new outer container keeps them
frozen, lets one cipher wrap a snapshot, a backup, or any future artifact
byte-for-byte, and lets a reader answer "is this sealed?" from six bytes without
parsing anything. It also means the inner format's own tooling (`verify`,
`remote-info`, `inspect-shards`) keeps working after `open`.

### Envelope layout

```
MYCE1\n                              8 B   magic
version                     u16 LE   2 B   must be 1
header_length               u32 LE   4 B
header (canonical JSON)              header_length B
header_digest (SHA-256)             32 B   over the header bytes
chunks                               n x (nonce 24 B || ciphertext || tag 16 B)
```

Header fields (all authenticated as AAD, none secret):

| Field | Meaning |
| --- | --- |
| `aead` | `xchacha20poly1305` |
| `kdf` | `argon2id` or `none` (X25519-only artifacts) |
| `kdf_params` | `{salt, m_cost, t_cost, p_cost}`; bounds enforced |
| `chunk_size` | default 65536 |
| `chunk_count` | number of chunks |
| `plaintext_length` | exact byte length |
| `inner_magic` | e.g. `MYCS4\n`, so `open` can refuse a mislabeled file |
| `nonce_base` | 24 random bytes; chunk nonce is `base XOR index` |
| `artifact_id` | 16 random bytes; binds every chunk to this artifact |
| `recipients` | list of `{id, alg, nonce, wrapped_dek, params}` |

Chunk AAD is `header_digest || index (u64 LE) || chunk_count (u64 LE) ||
inner_magic`. That single line is what makes reorder, truncation, and
cross-artifact splice fail: the index is authenticated, the count is
authenticated, and the header digest carries a random artifact id.

No plaintext digest goes in the envelope. A digest of the plaintext inside a
ciphertext container is a confirmation oracle for a guessed plaintext, and the
per-chunk AEAD plus the authenticated length already prove integrity. Integrity
for a courier comes from the **detached receipt**: a JSON file with
`ciphertext_sha256`, `plaintext_sha256`, `artifact_id`, `recipients` (ids only),
and an optional Ed25519 signature. `seal-verify` checks the ciphertext digest
with no key and the signature with `--pubkey`.

### Key management

Envelope encryption, two layers:

- **DEK:** 32 random bytes per artifact.
- **KEK:** derived per recipient. `passphrase` runs Argon2id with a 16-byte
  salt and writes its parameters into the header (bounds: `m_cost` 8 MiB to
  1 GiB, `t_cost` 1 to 10, `p_cost` 1 to 4). `x25519` derives from an
  age-compatible recipient; the KEK is `HKDF-SHA256(shared, salt=header salt,
  info="myce1-dek-wrap")`. `share` is a Shamir split of the DEK over GF(256),
  each share wrapped to its own recipient or printed as words for paper.
- **Wrap:** XChaCha20-Poly1305 over the DEK, random 24-byte nonce stored in the
  recipient record, AAD `header_digest || recipient_index`.

### Shard records and carriers (Vant interop)

A `share` recipient splits the DEK and writes each share as the record shape
`dhaupin/vant` already uses for horcrux shards (`lib/horcrux-census.js`), so one
file set can be carried by either tool:

| Field | Meaning |
| --- | --- |
| `index` | 1-based position |
| `total` | shard count, 2 to 255 |
| `threshold` | shards needed, 1 to `total` |
| `payloadHash` | SHA-256 of the whole DEK |
| `data` | this share's bytes, base64 |
| `shardHash` | SHA-256 of the canonical JSON of the five fields above |

The rules are copied deliberately, because Vant already got them right: a shard
is not trusted because it exists; a corrupt shard is named and excluded from the
quorum; fewer than `threshold` valid shards refuses; the rebuilt payload must
match `payloadHash` or the read refuses instead of returning plausible garbage;
and one set may not mix shards from two `setId`s. Mycelium keeps its own typed
codes (`MYCELIUM_CRYPTO_*`) but the file is the same shape, and the quorum,
census, and strict-read semantics match.

Carriers stay Vant's layer. Vant renders a payload into a lane (`svg`, `qr`,
`json`, `stone`, `nsc9`) with a hash pin and a decode sentence, and Mycelium
does not implement steganographic carriers in v1: it emits the JSON shard
record, and a Vant carrier can print it onto a stone or a QR page for the airgap
handoff. One owner per job, and a paper share of a `MYCE1` artifact then needs no
new Mycelium code.

Rotation stays two separate operations, and both are cheap because codes are
the payload: **rekey** rewraps the DEK for new recipients without touching
chunks; **re-encrypt** rewrites chunks under a new DEK without re-encoding
vectors.

### Search over a sealed artifact

v1 is client-side, and that is the honest zero-knowledge claim:

| Party | Sees |
| --- | --- |
| Host (sidecar, HTTP server, blob store) | ciphertext, chunk count, total size, which chunks a client fetches, timing |
| Client with the key | everything, after decrypting the chunks it asked for |

So the remote path keeps its shape: the host serves ranges over opaque bytes,
`If-Match`/ETag work unchanged (they are over ciphertext), and the client
decrypts the shards it routed to. What the client cannot do is avoid decrypting
the code sections of the shards it probes. That is the cost of the guarantee,
and it belongs in the docs rather than in a clever index.

### Where the code lives

| Layer | File | Notes |
| --- | --- | --- |
| Cipher, KDF, wrap, Shamir | `crates/mycelium-core/src/crypto.rs` | `chacha20poly1305`, `argon2`, `x25519-dalek`, `hkdf`, `zeroize`; `sha2` is already a dependency |
| Python binding | `crates/mycelium-core/src/python.rs` | `crypto_seal`, `crypto_open`, `crypto_wrap`, `crypto_unwrap`, `crypto_available` |
| WASM binding | `crates/mycelium-core/src/wasm.rs` | same surface, no filesystem |
| Python envelope | `mycelium/envelope.py` | header parse/validate, chunk reader/writer, receipt |
| Python handle | `mycelium/crypto.py` | native-only; raises `CryptoUnavailable` with the install hint |
| CLI | `mycelium/cli.py` | `seal`, `open`, `seal-verify`, `seal-rekey` |

One implementation, three callers. The base install has no AEAD and does not
grow one: `mycelium seal` without the native wheel prints the exact install
command and exits with the usage code. Node and the browser use the WASM
module and **fail closed** when it is missing; no path ever treats a sealed file
as plaintext.

Keys arrive by file or environment (`--key-file`, `MYCELIUM_ARTIFACT_KEY_FILE`,
`MYCELIUM_ARTIFACT_PASSPHRASE_FILE`) and never by `argv`, because `argv` is
world-readable on most systems. A passphrase on a TTY prompts with echo off.

### Errors

| Code | Meaning |
| --- | --- |
| `MYCELIUM_CRYPTO_UNAVAILABLE` | native/WASM cipher missing |
| `MYCELIUM_CRYPTO_BAD_KEY` | no recipient matched, or the wrap failed to open |
| `MYCELIUM_CRYPTO_TAMPERED` | AEAD tag failure on a chunk |
| `MYCELIUM_CRYPTO_TRUNCATED` | chunk count or length disagrees with the header |
| `MYCELIUM_CRYPTO_BAD_HEADER` | magic, version, bounds, or header digest |
| `MYCELIUM_CRYPTO_BAD_RECEIPT` | receipt digest or signature mismatch |

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| E1 | `crypto.rs`: XChaCha20-Poly1305 chunk seal/open, Argon2id KDF, DEK wrap/unwrap, Shamir split/combine | - | `cargo test -p mycelium-core crypto`, `cargo audit` |
| E2 | Golden vectors: fixed DEK, nonce base, salt, and plaintext; pinned header bytes and chunk bytes | E1 | `tests/data/crypto_golden.json`, parity test |
| E3 | `mycelium/envelope.py`: header build/parse, chunk writer, chunk reader, receipt | E1 | `tests/test_crypto_envelope.py` round trip |
| E4 | Tamper matrix: header bit flip, chunk bit flip, truncation, chunk swap, chunk replay across offsets, cross-artifact splice, wrong `inner_magic` | E3 | one test per row, all `MYCELIUM_CRYPTO_*` |
| E5 | Key handling: passphrase, X25519 recipient, multi-recipient, M-of-N shares, rekey | E3 | `tests/test_crypto_keys.py` |
| E5b | Shard records: Vant-compatible `{index,total,threshold,payloadHash,data,shardHash}`, census, quorum, strict read, mixed-set refusal | E5 | `tests/test_crypto_shards.py`, one recorded `vant horcrux census` run in the report |
| E6 | CLI `seal` / `open` / `seal-verify` / `seal-rekey`, key from file/env/TTY, exit codes | E5 | `tests/test_cli_crypto.py` |
| E7 | WASM reader and Node parity against the same vectors | E2 | `node --test tests/crypto_envelope.test.mjs` |
| E8 | Throughput and cost receipt: seal MB/s, open MB/s, Argon2id wall time per parameter set, open-then-search cost | E6 | `python -m experiments.crypto_receipt` |
| E9 | `docs/ENCRYPTION.md`: threat models T1/T2, leakage table, key ceremony, rotation, non-goals | E4 | docs check green |
| E10 | Doors (v1.1): `--portable` accepts `.myce` with a key source; `BackupStore.create(encrypt=True)`; `/health` reports `encrypted` | E6 | `tests/test_http_api.py`, `tests/test_backup.py` |

## Acceptance evidence

```bash
cargo test -p mycelium-core crypto
python -m pytest -q tests/test_crypto_envelope.py tests/test_crypto_keys.py tests/test_cli_crypto.py
node --test tests/crypto_envelope.test.mjs
python -m experiments.crypto_receipt          # writes labs/data/crypto_receipt.json
python scripts/check_docs.py
```

The receipt must record: seal and open throughput on the reference host, the
Argon2id wall time for the default and the bound-maximum parameters, the cost of
opening a 1M-record artifact, and the plaintext-versus-sealed size ratio
(overhead must stay under 0.1% at the default chunk size).

**Definition of done for v1:** every row of the tamper matrix fails closed with
a stable code, the golden vectors are pinned in the format-freeze test, the
receipt is committed, `docs/ENCRYPTION.md` is linked from `docs/FORMAT.md`, and
no default changed. A reviewer must be able to run `seal` on a fixture and
`open` it back with only the passphrase file.

## Risks

| Risk | Mitigation |
| --- | --- |
| A "fast encrypted search" shortcut quietly lands and leaks geometry | Non-goals name it; no API surface exists for it; the leakage doc is a review gate |
| Two cipher implementations drift | One Rust implementation; Python and WASM are bindings; golden vectors gate both |
| Native wheel unavailable on an airgapped host | Document the offline wheel install; `seal` fails closed with the exact command |
| Keys leak through logs, `stats()`, or `argv` | Key sources are files/env/TTY only; `tests/test_site_security.py` style assertions on `/health`, `stats()`, `verify()` |
| Chunked AEAD gets the nonce discipline wrong | Random 24-byte base plus index XOR, authenticated index, pinned vectors, and a fuzz pass |
| Users assume "encrypted" means "safe from a compromised process" | Threat-model table in `docs/ENCRYPTION.md`; the T2 row says exactly what it does not cover |
| Envelope overhead hurts the remote path | Chunk size is a header field; overhead measured in the receipt; ranges stay aligned to chunks |

## Open questions

1. **Resolved: Vant does not define an envelope, it defines shards and
   carriers.** `dhaupin/vant` splits payloads with Shamir over GF(256) into
   self-describing, hash-pinned shard records and renders payloads into
   carrier lanes (`svg`, `qr`, `json`, `stone`, `nsc9`). So `MYCE1` stays the
   envelope, shares adopt Vant's shard record shape byte for byte, and carriers
   remain Vant's layer (see "Shard records and carriers"). One recorded
   cross-tool census run is the only interop proof required, and it is manual
   because Vant is not a CI dependency of this tree.
2. **Does the native-wheel requirement hold for airgapped installs?** Assumed
   yes: wheels install offline. If not, the fallback is a documented
   `[crypto]` extra bound to `cryptography`, which doubles the implementation
   and is why it is not the default answer. Owner: maintainer.

## Handoff

- **What changed:** nothing yet; this is the first written contract for the
  lane.
- **Next unblocked task:** E1. It needs no decision from anyone.
- **Do not touch:** `MYCS3`/`MYCS4` bytes, the default lane, `site.config.js`,
  the release lane.
- **Docs to update before stopping:** `docs/ENCRYPTION.md`, `docs/FORMAT.md`,
  `docs/BACKUPS.md`, `README.md`, `labs/TASKS.md`, `CHANGELOG.md`.

## Author checklist

- [x] Agent brief is filled in.
- [x] Goals are observable.
- [x] Non-goals include the likely wrong turns.
- [x] Work breakdown has dependencies and evidence.
- [x] Acceptance has a command or artifact.
- [x] Open questions are real decisions, not todos.
- [x] Linked from `PRD_INDEX.md` and `README.md`.
- [x] Added to `TASKS.md` when work starts.
