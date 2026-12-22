# PRD - game and real-time world state

**Version:** 0.1 draft
**Status:** proposed
**Owner:** unassigned
**Updated:** 2026-12-21 (Godot 4.7.2 pinned; C ABI specified)
**Related:** [PRD.md](PRD.md), [PRD_FEATURES.md](PRD_FEATURES.md),
[docs/BRANCHES.md](../docs/BRANCHES.md), [docs/CHANGEFEED.md](../docs/CHANGEFEED.md),
[docs/TRANSACTIONS.md](../docs/TRANSACTIONS.md), [docs/REMOTE.md](../docs/REMOTE.md),
[docs/SHARDING.md](../docs/SHARDING.md), [labs/PRD_SCALE.md](PRD_SCALE.md)

## Agent brief

- **Build:** one documented vocabulary for world state that game engines and
  real-time apps can map onto without inventing their own, implemented as thin
  layers over primitives that already ship: `World` (seed and ruleset),
  `Tick` (append-only, hash-chained ledger), `Action` (at-most-once, idempotent),
  `Heartbeat` (lease with TTL), `Checkpoint` (tick to branch), `Replay` (verify
  a tick range). Plus a Godot 4.7.2 vertical slice that loads a `MYCS4` level pack
  over range reads and branches a save per playtest, and a C ABI so Unity and
  Unreal bind without us writing three plugins.
- **Start here:** `mycelium/world.py` (new), `schemas/world.schema.json` (new),
  `examples/godot/` (new), `tests/test_world_ledger.py` (new). Read
  `mycelium/branches.py`, `mycelium/changefeed.py`, and
  `mycelium/transactions.py` first: the primitives exist and are tested.
- **Do not:** build an ECS; write transform or per-frame state; implement
  netcode, UDP, or snapshot interpolation; store texture/mesh blobs in payloads;
  add a second storage path; ship engine marketplace plugins in v1; promise
  bit-exact replay across platforms or builds; claim a frame-rate guarantee.
- **Done when:** a 1,000-tick headless run writes a ledger whose every hash
  verifies, replaying it reproduces the same hashes, the Godot demo loads a
  `MYCS4` pack over range reads and branches a save, two processes hold and
  expire presence leases, and a receipt records p50/p99 commit latency and bytes
  per tick.
- **Blocked by:** nothing.
- **Read next:** `docs/BRANCHES.md`, `docs/TRANSACTIONS.md`,
  `docs/CHANGEFEED.md`, `docs/REMOTE.md`, `labs/PRD_SCALE.md` (for the latency
  budget evidence), `integrations/vant/lib/mycelium-range.js` (the browser
  reader the Godot web export uses).

## Problem

Game engines and real-time apps need durable state, and they build it badly and
repeatedly: an ad hoc save format per project, a replay format that cannot be
verified, presence handled with a heartbeat table that is never audited, and an
action log that loses idempotency on reconnect. Every one of those is a solved
shape, and none of them need a new storage engine.

Mycelium already has the pieces and no vocabulary for them:

| Need | Existing primitive | Evidence |
| --- | --- | --- |
| Save state, playtest branches, rollback | `BranchStore` immutable snapshots with lineage and `HEAD` | `docs/BRANCHES.md`, `tests/test_branches.py` |
| Action log, "what changed since tick N" | `ChangeFeed` JSONL with exclusive `seq` cursors | `docs/CHANGEFEED.md` |
| At-most-once actions, multi-record effects | `compare_and_set`, `Transaction`, one-frame `write_batch` | `docs/TRANSACTIONS.md`, `docs/CONDITIONAL_WRITES.md` |
| Level and asset packs, streaming slices | `MYCS4` sections, `RangeSource`, `mycelium-range.js` | `docs/REMOTE.md`, `docs/FORMAT.md` |
| Presence and liveness | sidecar `/health`, `worker_id`, counters, leases via TTL | `srv/CONTRACT.md`, `docs/HTTP_API.md` |

The gap is the contract, not the machinery. Synmergia is the first consumer and
needs both halves: save-state durability, and real-time multiplayer durability.

## Goals

1. Six nouns exist as a documented, schema-backed contract (`World`, `Tick`,
   `Action`, `Heartbeat`, `Checkpoint`, `Replay`) with a stable key layout, so
   two engines can share one save and one replay format.
2. A 1,000-tick headless run writes one ledger record per tick, each hash
   chained to its predecessor, and `world.verify()` proves the chain with no
   gaps.
3. Recording the same tick twice with the same state hash is idempotent;
   recording it with a different hash fails closed.
4. An action applies at most once. Re-sending the same idempotency key returns
   the recorded result and writes nothing.
5. A checkpoint is a named branch. `world-checkout` restores a tick into a new
   database and `world.verify()` passes on the restored copy.
6. `Replay` re-applies a tick range through a caller-supplied handler and
   compares every state hash; a mismatch names the first divergent tick.
7. Presence: two processes hold leases for different actors, a stale lease
   expires after its TTL, and an expired actor is not reported live.
8. A Godot 4.7.2 demo loads a `MYCS4` level pack through HTTP range reads (only
   the sections it needs), writes one save branch per playtest, and restores
   one.
9. A C ABI exists (`mycelium_open`, `put`, `get`, `search`, `close`, `free`) with
   a generated header, and one Unity P/Invoke and one Unreal third-party-module
   sample call it.
10. A receipt records p50/p99 commit latency and bytes per tick at 10 Hz and
    20 Hz, so the real-time boundary is measured rather than asserted.

## Non-goals

- **An ECS, or a frame-loop store.** 60 Hz is 16.6 ms. The measured p99 for one
  SIFT query is 6.65 ms and the site pilot is 255 QPS at p99 6.73 ms; putting a
  store in the frame loop is the classic mistake. Transforms, velocities, and
  physics state stay in engine memory.
- **A netcode protocol.** No UDP, no snapshot interpolation, no delta
  compression on the wire, no lag compensation. Those belong to the engine's
  netcode. This PRD is the durable layer behind it.
- **A renderer, an editor integration, a marketplace plugin.** v1 ships a demo
  and a C ABI, not three store plugins.
- **Cross-platform bit-exact replay.** Floating-point determinism across
  engines, compilers, and platforms is not ours to promise. Replay verifies
  state hashes on the same build and platform; fixed-point math is the game's
  choice.
- **Binary asset blobs in payloads.** Textures, meshes, and audio are
  out-of-band files referenced by SHA-256. Payloads stay JSON.
- **Matchmaking, identity, authentication beyond an actor id.** The engine or
  the platform owns identity.
- **A second storage path.** Everything is `MyceliumDB`, branches, and the
  existing doors.

## Scope

**v1:** the Python contract and key layout, the headless tick ledger, actions
with idempotency, presence leases, checkpoints, replay verification, the Godot
demo, the receipt, and `docs/GAMES.md`.

**v2:** the C ABI plus Unity and Unreal samples; a `MYCS4` pack builder helper
(`world-pack`) with a manifest of sections and blob digests.

**v3:** Synmergia integration and the real-time slice at 20 Hz with a per-tick
action budget, measured against the receipt.

**Boundary:** v1 touches `mycelium/` (a new module), `examples/`, `schemas/`,
`docs/`, and `experiments/`. It does not touch the default lane, the SQL
layers, the site, or the release lane.

## Design

### The six nouns

| Noun | Contract |
| --- | --- |
| `World` | `{id, seed, ruleset, tick_rate, created, schema}`; the seed is an integer, the ruleset is a string the game versions |
| `Tick` | `{tick, state_hash, actions, actions_digest, prev_hash, hash}`; `hash = sha256(canonical_json({prev_hash, tick, state_hash, actions_digest}))`, genesis `prev_hash` is 64 zeros |
| `Action` | `{actor, op, args, idem, result}` at `(tick, seq)`; `idem` is the caller's idempotency key |
| `Heartbeat` | `{tick, lease_until, endpoint, meta}` per actor; `lease_until` is a tick or a wall-clock time, caller's choice, stored as given |
| `Checkpoint` | `{branch, tick, records, sha256}`; the branch name is `world-<id>-tick-<n>` |
| `Replay` | `{from, to, verified, hashes_checked, first_divergence}` |

### Key layout

```
world:<id>:meta                          world record
world:<id>:tick:<n:016d>                 tick record
world:<id>:action:<n:016d>:<seq:04d>     action record
world:<id>:actor:<actor>:lease           presence lease
world:<id>:checkpoint:<n:016d>           checkpoint pointer
world:<id>:replay:<n:016d>               replay receipt
```

Zero-padded keys mean `MyceliumDB.scan(prefix=...)` returns ticks in order and
`delete_prefix` bounds retention. The prefix is the API: an engine that speaks
only HTTP can read the same layout through `/rest/v1` or the sidecar.

### One write per tick

`record_tick()` stages the tick record and every action record in one
`Transaction` and commits through `write_batch`, so a tick is one WAL frame.
Crash recovery replays the frame or nothing; a half-written tick cannot exist.
That is the durability guarantee engines actually need, and it is already
tested (`tests/test_transactions.py`, `tests/test_wal.py`).

Idempotency is a `compare_and_set` on the action key: absent, write it and
record the result; present with the same `idem`, return the recorded result;
present with a different `idem`, raise. Reconnect storms and duplicate sends
therefore cannot double-apply.

### Checkpoints and retention

`world.checkpoint(tick)` calls `db.branch("world-<id>-tick-<n>")` and records
the pointer. Restoring is `branch-checkout` into a new path. Retention is a
policy the caller sets: keep every Nth tick plus the last K, and prune the rest
with `branch-delete`/`branch-gc`. A checkpoint costs one snapshot copy, so the
documented default is every 100 ticks plus the last 10.

### Replay

`world.replay(from, to, handler)` walks the ledger, feeds each tick's actions to
`handler(tick, actions)` (the game's own apply function), reads the resulting
`state_hash` back from the handler, and compares it with the ledger. The first
mismatch stops with `first_divergence`. Replay is verified within a build; the
doc says so plainly.

### The real-time boundary

| Property | v1 guarantee |
| --- | --- |
| Durable acknowledgement | yes: one WAL frame per tick, fsync per commit |
| Per-actor ordering | yes: `(tick, seq)` |
| At-most-once actions | yes: idempotency key with CAS |
| Cross-actor ordering | no: the caller assigns ticks |
| Presence | lease with TTL; no failure detector beyond expiry |
| Commit budget | measured, not promised: target p99 at or under 25 ms for 200 actions per tick on four cores |
| Frame loop | never; the engine calls us at checkpoint cadence or on action flush |
| Netcode | out of scope |

The intended shape is: the engine owns the frame, batches the tick's durable
actions, calls `record_tick()` once, and moves on. At 10 Hz that is one commit
per 100 ms; at 20 Hz, one per 50 ms. The receipt decides whether 20 Hz is
comfortable on the reference host, and the doc states the measured number.

### Level packs

A `MYCS4` artifact is the pack: one section per level or chunk, so a client
fetches only what it needs. The browser path already exists in
`integrations/vant/lib/mycelium-range.js`, which means a Godot web export reads
a pack over HTTP ranges with no new engine code. Large binaries (textures,
meshes, audio) stay out of the pack as separate files referenced by SHA-256 in
the payload.

### Engine bindings, in order

1. **Godot 4.7.2** first, because it is open source and because Synmergia, the
   first consumer, is on 4.7.2. Desktop builds talk to the sidecar `/call`
   contract from GDScript; web exports use the JS/WASM `MYCS4` range reader,
   because a browser export cannot spawn a process. Pin `4.7` in
   `project.godot` (`config_version=5`) and `4.7.2` in the demo's README, since
   a GDExtension must match the interface header of the editor that built it.
2. **C ABI** next, once the contract is stable: one `cdylib` in
   `crates/mycelium-core` that Unity, Unreal, and a Godot GDExtension all call.
3. **Unreal and Unity samples** are documentation plus a small project each,
   not marketplace packages.

### The C ABI

A C ABI is the narrowest stable calling convention: plain exported functions
with C types, no name mangling, no exceptions, no garbage collector, and no
compiler-version coupling. It is the one surface every engine can call:

| Engine | How it calls in |
| --- | --- |
| Unity | `[DllImport]` P/Invoke into the shared library |
| Unreal | a `ThirdParty` module linking the static or dynamic library |
| Godot | a thin GDExtension over the same functions, or GDScript over the sidecar |
| Anything else | Rust/Zig FFI, Python `ctypes`, Go `cgo` |

Three plugins would be three copies of the same bugs. One library and one header
is one implementation with three thin callers.

The v1 surface, deliberately small:

```c
typedef struct mycelium_db mycelium_db;            /* opaque handle */

typedef enum {
    MYC_OK = 0, MYC_ERR_IO = 1, MYC_ERR_CLOSED = 2, MYC_ERR_LOCKED = 3,
    MYC_ERR_BAD_ARG = 4, MYC_ERR_NOT_FOUND = 5, MYC_ERR_DIM = 6,
    MYC_ERR_READONLY = 7, MYC_ERR_CRYPTO = 8, MYC_ERR_INTERNAL = 9
} myc_status;

typedef struct { uint8_t *ptr; size_t len; } myc_bytes;

uint32_t    myc_abi_version(void);
const char *myc_version(void);

myc_status myc_open(const char *path, int32_t dim, uint32_t flags,
                    mycelium_db **out);
void       myc_close(mycelium_db *db);

myc_status myc_put(mycelium_db *db, const char *key,
                   const float *vector, size_t dim,
                   const char *payload_json, size_t payload_len);
myc_status myc_get(mycelium_db *db, const char *key,
                   myc_bytes *vector_out, myc_bytes *payload_out);
myc_status myc_search(mycelium_db *db, const float *query, size_t dim,
                      int32_t k, myc_bytes *keys_out, float *distances_out);
myc_status myc_flush(mycelium_db *db);
myc_status myc_branch(mycelium_db *db, const char *name);

void        myc_free(void *ptr);          /* releases a myc_bytes.ptr */
const char *myc_last_error(void);         /* thread-local, borrowed */
```

Seven rules keep it callable from any engine:

1. **Opaque handle.** No struct layout is exposed, so internals can change
   without breaking a caller's compiled binary.
2. **Ownership is explicit.** Inputs are borrowed and read only during the call.
   Every returned `myc_bytes` belongs to the caller and is released with
   `myc_free`. `myc_last_error` is borrowed and valid until the next call on
   that thread.
3. **No exceptions, no callbacks, no longjmp.** Every function returns a status
   integer and the message is a separate borrowed string. Callbacks across FFI
   invite GC and exception bugs, so v1 has none.
4. **Lengths, not just NULs.** Outputs carry a length, so keys and payloads with
   unusual bytes cannot truncate.
5. **Threading.** A handle is not thread-safe: one handle per thread, or the
   caller's mutex. That matches the one-writer rule and is the honest contract
   for an engine's job system.
6. **Additive versioning.** `myc_abi_version()` is checked at load, and
   functions are only added, never reordered or retyped.
7. **Generated header.** `cbindgen` emits `mycelium.h` from the Rust source and
   a test diffs the committed header against it, so the header cannot drift.

`float` vectors are `float32`, matching the flat index's f32 rows (T207).
`crate-type = ["cdylib", "staticlib"]` produces `libmycelium_core.so` /
`.dylib` / `.dll` plus a static archive, so a console or a static-link-only
engine can use it too.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| G1 | `mycelium/world.py`: `World`, key layout, `record_tick`, `verify` | - | `tests/test_world_ledger.py` |
| G2 | `schemas/world.schema.json` and the tick/action records; `scripts/check_extensions.py`-style validation | G1 | schema test |
| G3 | Actions with idempotency and one-frame commit | G1 | `tests/test_world_actions.py` (duplicate send, conflicting send, crash replay) |
| G4 | Presence leases with TTL and two-process test | G1 | `tests/test_world_presence.py` |
| G5 | Checkpoints over `BranchStore`, retention policy, restore and re-verify | G1 | `tests/test_world_checkpoint.py` |
| G6 | `Replay` with first-divergence reporting | G3 | `tests/test_world_replay.py` |
| G7 | Godot 4.7.2 demo: `MYCS4` pack over range reads, save branch per playtest, restore | G5 | `examples/godot/` + demo receipt |
| G8 | C ABI in the Rust core (`capi.rs`), `cbindgen` header, header diff test | G1 | `cargo test -p mycelium-core capi`, header diff check |
| G9 | Unity P/Invoke and Unreal third-party samples (docs plus minimal project) | G8 | docs check, sample build note |
| G10 | `python -m experiments.game_tick_receipt`: 1,000 ticks at 10 Hz and 20 Hz, p50/p99, bytes per tick, replay verification | G6 | `labs/data/game_tick_receipt.json` |
| G11 | Synmergia integration slice: its save/restore and ledger | G7, G10 | integration report |

## Acceptance evidence

```bash
python -m pytest -q tests/test_world_ledger.py tests/test_world_actions.py \
  tests/test_world_presence.py tests/test_world_checkpoint.py tests/test_world_replay.py
python -m experiments.game_tick_receipt          # labs/data/game_tick_receipt.json
cargo test -p mycelium-core capi                 # after G8
python scripts/check_docs.py
```

The receipt must record: ticks committed, p50/p99 per-tick commit latency at
10 Hz and 20 Hz, bytes per tick, ledger verification result, replay result, and
the checkpoint restore time. The Godot demo check is a documented manual step
with a screenshot in `labs/reports/`.

**Definition of done for v1:** a reviewer can run the headless harness, read the
receipt, restore a checkpoint, and replay 1,000 ticks with every hash matching,
without opening the engine. The demo proves the pack and the save branch.

## Risks

| Risk | Mitigation |
| --- | --- |
| Scope creeps into an ECS or netcode | Non-goals name both; the contract is six nouns and no frame-loop API exists |
| Latency promises outrun measurements | The receipt is the only source of numbers; docs quote it |
| Replay "works" only because the handler is trivial | The harness includes a handler with non-trivial state (inventory plus position) and a deliberate divergence test |
| Checkpoints bloat storage | Documented retention default; `branch-gc`; per-checkpoint size in the receipt |
| Engine APIs churn | The C ABI is the stable surface; samples are documentation, not packages |
| Float determinism surprises | Same-build verification only; stated in the doc and in `Replay`'s error text |
| Asset sizes break the pack | Blobs stay out of band; the pack manifest records digests, not bytes |

## Open questions

1. **Resolved: Synmergia is on Godot 4.7.2.** G7 comes first, and the demo
   pins `4.7` in `project.godot` and `4.7.2` in its README. Unity and Unreal
   stay behind the C ABI, because Synmergia does not need them and a plugin we
   do not run is a plugin we cannot keep honest.
2. **Is 20 Hz a requirement or an aspiration?** The receipt measures it; if it
   misses the budget, v1 documents 10 Hz and v3 takes the optimization. Owner:
   maintainer, answered by G10's numbers.

## Handoff

- **What changed:** nothing yet; this is the first written contract for the
  lane.
- **Next unblocked task:** G1.
- **Do not touch:** the SQL layers, the default lane, the site, the release
  lane, `MYCS3`/`MYCS4` bytes.
- **Docs to update before stopping:** `docs/GAMES.md`, `README.md`,
  `labs/TASKS.md`, `CHANGELOG.md`, and the PRD's own status line.

## Author checklist

- [x] Agent brief is filled in.
- [x] Goals are observable.
- [x] Non-goals include the likely wrong turns.
- [x] Work breakdown has dependencies and evidence.
- [x] Acceptance has a command or artifact.
- [x] Open questions are real decisions, not todos.
- [x] Linked from `PRD_INDEX.md` and `README.md`.
- [x] Added to `TASKS.md` when work starts.
