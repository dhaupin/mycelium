# PRD - shared engine

**Version:** 0.1 draft
**Status:** active; Phases 0-3 are complete. Phase 4 is deferred: the browser
WASM cutover is a no-go for now and Node stays on the JavaScript codec. Phase 5
is not started.
**Updated:** 2026-12-16
**Related:** [PRD.md](PRD.md), [PRD_RUNTIMES.md](PRD_RUNTIMES.md),
[PRD_FEATURES.md](PRD_FEATURES.md), [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_REPO.md](PRD_REPO.md), [PRD_SERVERLESS_WRITES.md](PRD_SERVERLESS_WRITES.md),
[TASKS.md](TASKS.md),
[DECISIONS.md](DECISIONS.md), [../docs/DB.md](../docs/DB.md),
[../docs/PACKAGE.md](../docs/PACKAGE.md), [../docs/FORMAT.md](../docs/FORMAT.md),
[../docs/FORMAT_PLAN.md](../docs/FORMAT_PLAN.md)

## Agent brief

- **Build:** the shared byte/storage contract and conformance harness, then a
  timeboxed Rust core spike.
- **Start here:** Phases 0-3 are complete; Phase 4 is deferred and Phase 5 is
  not started. Do not start Phase 5 without a measured need.
- **Do not:** rewrite the database; change snapshot bytes without a succession
  plan; move filesystem, locks, or KV into the core; add a native Node addon
  before a measured miss.
- **Done when:** Python, Node, and browser produce identical bytes on the
  conformance corpus, and the Phase 2 go/no-go is recorded (done).
- **Blocked by:** no active work; Phase 4 is deferred after the no-go and Phase
  5 needs a measured need.
- **Read next:** `PRD_INDEX.md`, `PRD_COMPATIBILITY.md`, `TASKS.md`.

## Decision summary

Node and Python are both first-class runtimes. The project should stop treating
Node as a port of Python and Python as the only source of truth.

The architecture is:

- one shared core for byte-level formats and storage semantics;
- thin, idiomatic Python and Node wrappers;
- a Rust core exposed through PyO3 for Python;
- the shared JavaScript codec for Node and the browser, after the WASM cutover
  was rejected;
- native Node bindings remain uncommitted; revisit only after a measured miss;
- Python remains the reference oracle until parity is proven;
- the edge validation and receipt functions stay outside the core.

This was a staged migration, not a rewrite. Phase 2 adopted the Rust core for
Python; the browser WASM cutover was rejected.

## Why this exists

Before Phase 1, the repo had three implementations of the same low-level ideas:

| Layer | Main files | Approx. size |
| --- | --- | ---: |
| Python core | `mycelium/db.py`, `mycelium/store/*`, `mycelium/portable*.py` | ~5k lines |
| Node snapshot + CLI | `integrations/vant/lib/*.js`, `integrations/vant/bin/mycelium-db.js` | ~3.2k lines |
| Browser codec | `web/public/js/lane-codec.mjs` | ~425 lines |

Those layers independently implemented D4/E8 encode and decode, packed codes,
CRC32, `MYCS3` snapshot headers, `MYCD3` frames, manifests, filters, and lane
ids.

T62 through T73 made the cost visible: almost every storage feature needed a
Python implementation, a Node implementation, and a cross-language receipt.
The receipts are valuable evidence, but they also measure duplicated work.

The risk is not only effort. It is divergence:

- a Python write that Node cannot read;
- a Node compact that changes bytes Python does not expect;
- a browser codec that agrees on easy vectors and drifts on edge cases;
- a format change that has to be discovered by tests instead of designed once.

## Goals

1. Make the byte-level format and core operations have one implementation.
2. Keep Python and Node as first-class, idiomatic surfaces.
3. Make new storage features land once, with bindings, not twice.
4. Preserve every existing `MYCS3`, `MYCD3`, key, and receipt.
5. Keep `pip install mycelium-db` free of a Rust toolchain.
6. Keep `npm install` free of a native build by default.
7. Reuse the same core in the browser where it makes sense.
8. Open a stable path for future languages through WASM or a narrow ABI.
9. Keep the Python reference implementation available during migration.
10. Leave the edge Functions as a small HTTP/KV layer, not a database.

## Non-goals

- Rewriting the whole DB in this pass.
- Moving research geometry, NumPy/SciPy experiments, or lane sweeps into Rust.
- Running a filesystem database inside Cloudflare Pages Functions.
- Replacing the Python API with a Rust-shaped API.
- Replacing the Node connector with a Python sidecar.
- Changing lane semantics, default lane, or promotion rules.
- Adding a new storage backend before the core is stable.
- Promising a performance win before measuring it.

## Consumers and constraints

### Python

- Installed with `pip install mycelium-db`; editable installs use
  `pip install -e .` for development.
- Python 3.11+.
- Base install must not require Rust, Cargo, or a compiler.
- Native extension must ship as wheels for supported platforms.
- Pure-Python fallback must remain possible for research and unsupported
  platforms.
- NumPy/SciPy stay for research code and current index paths.

### Node

- First-class runtime, not a compatibility reader.
- `npm install` must not require a native compiler by default.
- WASM was the intended shared-core delivery; Phase 4 rejected it, so the
  shipped Node/browser path is the shared JavaScript codec.
- Native N-API addon is optional and only after benchmarks justify it.
- Node needs filesystem access for snapshots, delta journals, and CLI operations.
- The existing connector and CLI behavior must remain.

### Browser

- No filesystem, no Python, no Node built-ins.
- Memory storage only.
- The browser bundle must stay small enough for the lane lab and Pages hosting.
- No network or hidden compute.
- The browser codec may share the core codec without sharing the DB layer.

### Edge Functions

- Stateless request validation and bounded KV receipt storage.
- No database engine, no WAL, no filesystem.
- May share validation helpers later, but is not a core consumer.

Runtime and packaging details live in [PRD_RUNTIMES.md](PRD_RUNTIMES.md).
Differentiated features live in [PRD_FEATURES.md](PRD_FEATURES.md).

## Architecture

```text
                    mycelium-db (Rust)
        codec | packed formats | CRC | manifest | WAL frames | filters
                 |                    |                    |
             PyO3 bindings       WASM bindings       optional N-API
                 |                    |                    |
          Python package       Node + browser       native Node addon
                 |                    |
          filesystem adapter   filesystem or memory adapter
```

### Core responsibilities

The first core scope is deliberately narrow:

- D4 and E8 encode/decode.
- Packed D4/E8 codecs.
- `MYCS3` and `MYCS4` headers, manifests, checksums, and section layout.
- `MYCD3` record framing and CRC.
- Canonical JSON for lane specs and receipt ids where it affects bytes,
  including `SearchSpec` and lane visibility.
- Filter and predicate evaluation once the format layer is stable.

The core owns bytes and pure operations. It does not own:

- opening files;
- fsync;
- directory layout;
- process locks;
- HTTP;
- Cloudflare KV;
- NumPy/SciPy research code.

### Storage adapters

The host language supplies storage:

- Python: filesystem adapter.
- Node: filesystem adapter.
- Browser: memory adapter.
- Edge: no adapter; KV remains outside the core.

This is the key portability rule. A filesystem assumption inside the core would
make the browser and edge impossible.

### Binding rules

- Do not expose Rust structs directly across the boundary.
- Use byte buffers, plain records, and explicit error codes.
- Keep one format version and one canonical byte order.
- Map errors into each language's existing exception/error style.
- Keep Python and Node APIs idiomatic; bindings are implementation details.
- The core must be usable without the Python or Node wrappers.

### Delivery order

Rust is the core language because it has mature PyO3, wasm-bindgen, and N-API
tooling, memory safety, and no runtime GC. The WASM binding exists as a spike,
but the browser path stays on JavaScript. Alternatives considered:

- **C/C++:** fast and universal, but more memory-safety and build complexity.
- **Zig:** promising, but the binding and packaging ecosystem is less mature.
- **Pure JavaScript:** would unify Node and browser, but not Python.
- **Python sidecar:** adds a process boundary and does not help browser/edge.

## Phases

### Phase 0 - contract and conformance harness

**Status:** complete, 2026-12-10. The normative spec is
[../docs/FORMAT.md](../docs/FORMAT.md), the section plan is
[../docs/FORMAT_PLAN.md](../docs/FORMAT_PLAN.md), the executable gate is
[../experiments/conformance/README.md](../experiments/conformance/README.md),
and the boundary audit is
[reports/e1-format-boundary-audit.md](reports/e1-format-boundary-audit.md).

**Goal:** make the format and expected bytes explicit before moving code.

Deliverables:

- A format spec covering `MYCS3`, `MYCD3`, packed codes, CRC, manifests, lane
  ids, search identity, lane visibility, and canonical JSON.
- A format plan for a section directory with offsets and lengths, so serverless
  and browser reads can fetch only what they need. This may be `MYCS4`; the
  `MYCS3` compatibility path must be explicit. See
  [PRD_FEATURES.md](PRD_FEATURES.md).
- A conformance harness that runs the same vectors through Python, Node, and the
  browser codec.
- Golden vectors from existing receipts and tests.
- A list of every operation that must be byte-identical.

Acceptance:

- the harness fails on a one-byte change in each format;
- every current cross-language receipt is represented;
- the spec names versioning and endianness rules.

Evidence: `python -m experiments.conformance` reports `verdict: parity` with
123/123 checks; `labs/reports/conformance_phase0.json` is compared to a live run
by `tests/test_conformance.py`; `tests/test_codec_golden.py` and
`tests/codec_golden.test.mjs` pin non-64D E8 code bytes. The boundary audit
records the mutations each reader rejects and the remaining gaps.

### Phase 1 - deduplicate the JavaScript codec

**Status:** complete, 2026-12-10. `shared/codec-core.js` is the single source;
Node requires it, and `web/public/js/codec-core.js` is the generated browser copy.
See [ADR-52](DECISIONS.md).

**Goal:** remove the cheapest duplication before adding Rust.

Deliverables:

- one shared JS codec module used by the Node snapshot layer and the browser
  lane codec;
- no second `nearestE8`/`decodeE8` implementation;
- browser build copies or bundles the shared module;
- parity tests for both consumers.

Acceptance:

- Node and browser produce identical bytes and decoded vectors;
- browser lane lab still runs;
- no new runtime dependency.

Evidence: `tests/codec_shared.test.mjs` covers 18 dim/bit combinations through
both consumers; `tests/test_codec_shared.py` pins the generated copy and the
single-definition rule; `python -m experiments.conformance` remains 123/123; the
browser lab completed one 56-lane sweep after the change. `shared/` is in the
npm package file list.

This phase is useful even if the Rust core is rejected.

### Phase 2 - Rust core spike

**Goal:** prove or reject the shared core on the byte-level layer. Timebox the
spike to 10 working days.

Scope:

- codec;
- packed formats;
- CRC;
- `MYCS3` header/manifest;
- `MYCD3` frame encoding.

Deliverables:

- `mycelium-db` crate;
- PyO3 binding;
- WASM binding;
- a benchmark harness against the current Python and Node implementations;
- a parity report.

Go criteria:

- byte-for-byte parity on all golden vectors;
- no API break in Python or Node;
- Python import and Node startup remain acceptable;
- put/search/compact/load regressions stay inside the agreed budget;
- if WASM is revived, its bundle stays inside the browser budget;
- the core removes more code than it adds after Phase 3/4.

No-go criteria:

- WASM is materially slower than the JS codec;
- Python wheels become a release burden without a clear win;
- the Rust core needs filesystem or platform assumptions;
- the spike cannot preserve existing bytes.

**Outcome (2026-12-10):** Go for the native Rust core and PyO3. Golden vectors,
`MYCS3`, and `MYCD3` are byte-identical; native Rust is roughly 2-4x faster than
Node on the codec kernels. It is about 200x faster than the pure-Python
per-vector codec oracle, but that is not an end-to-end database number. Browser
WASM is a no-go for now: the codec-only bundle is about 57 KiB gzip versus
3.2 KiB for `shared/codec-core.js`, and its speed is mixed. Keep the JavaScript
codec in the browser. Details and measurements:
`reports/e1-rust-spike.md`.

### Phase 3 - Python integration

**Progress (2026-12-11):** the optional PyO3 bridge is in place. `MYCELIUM_NATIVE`
selects `auto`, `off`, `on`, or `shadow`; the Python codec remains the fallback.
Shadow mode compares bytes and float bits. The `native-python` CI job builds an
abi3 `mycelium-db-native` wheel with maturin, installs it, and runs the full
suite.
The PyO3 methods use NumPy buffers, and a native squared-L2 scan accelerates
every index search. Phase 3 acceptance is met on Linux: pure
Python install, all tests, receipts, shadow mode, and latency budgets. Wheels ship in the current release. Report: `reports/e1-native-python.md`.

**Goal:** make Python use the core without breaking the package.

Deliverables:

- optional native extension;
- pure-Python fallback;
- `mycelium` API unchanged;
- wheels in CI for supported platforms;
- a feature flag for shadow comparison.

Acceptance:

- `pip install mycelium-db` works without Rust;
- all existing Python tests pass;
- cross-language receipts pass;
- import time and search latency stay within budget;
- fallback path is tested.

### Phase 4 - Node and browser integration

**Goal:** make Node first-class on the shared core.

**Outcome (2026-12-12):** no-go for the browser WASM cutover. Node stays on the
JavaScript codec; the browser uses the same shared JS codec. Revisit only after
a measured Node miss or a bundle-size requirement that JS cannot meet.

Planned deliverables (not adopted):

- WASM package for Node;
- Node snapshot and CLI use the core;
- browser lane lab uses the same codec;
- native N-API addon remains optional.

Acceptance:

- Node CLI behavior is unchanged;
- Node reads and writes existing snapshots;
- browser bundle budget is met;
- Node and Python produce identical bytes;
- no native compiler required for normal install.

### Phase 5 - WAL and DB semantics

**Goal:** move upward only after the byte layer is stable.

Scope:

- WAL framing and replay;
- batch frames;
- manifests and shard routing;
- filters and counts;
- DB operations where the core boundary is clean.

Acceptance:

- existing `MyceliumDB` behavior and tests pass;
- one writer lock and atomic replace remain host-owned;
- crash/replay tests pass;
- performance does not regress;
- Python reference remains available until parity is proven.

### Phase 6 - optional native Node addon

Only if a measured Node target is missed; the WASM path was rejected. Native
builds add distribution cost and must be justified by a benchmark, not by
preference.

### Indicative effort

| Phase | Effort |
| --- | --- |
| 0 - contract and harness | 1-2 days |
| 1 - JS codec dedupe | 2-4 days |
| 2 - Rust spike | 10 working days, timeboxed |
| 3 - Python integration | 1-2 weeks |
| 4 - Node/browser integration | 1-2 weeks |
| 5 - WAL/DB semantics | 2-4 weeks |
| 6 - native Node addon | only after a measured miss |

These are planning bands, not commitments. Phase 2 decides whether the later
phases happen.

## Performance plan

Measure the same workloads in every implementation:

- 512 x 64D batch put;
- 10k x 64D compact snapshot;
- 918 x 384D real LSA snapshot;
- search at 1, 10, and 100 queries;
- WAL replay;
- portable import/export;
- Python import time;
- Node startup;
- browser bundle size and first search.

Record:

- wall time;
- peak memory;
- bytes written;
- output bytes and checksums;
- platform and toolchain versions.

The current Python numbers are the baseline, not a promise: batch put around
11.8 ms, search around 0.086 ms, compact around 261 ms, export around 40 ms.
Rust is not justified by speed alone until these are compared.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Rust learning curve | Spike only the byte layer; keep Python oracle; pair/review |
| Python wheel matrix | Optional extension; pure-Python fallback; CI matrix |
| WASM slower than JS | Benchmark before cutover; native N-API only if needed |
| Node native build pain | shared JS default; native addon optional |
| Format churn | Spec and versioning before extraction |
| Dual maintenance during migration | Freeze new format features; port only after parity |
| Debugging across FFI | Golden vectors, shadow mode, byte diffs |
| Browser bundle growth | Size budget in CI; shared JS codec |
| Edge scope creep | Keep edge Functions outside the core |
| Rust core grows too large | Narrow phase scope; stop at no-go gate |

## Migration strategy

1. Add the core alongside existing code.
2. Keep the Python and Node public APIs unchanged.
3. Run shadow comparisons on writes and reads.
4. Cut over one operation at a time.
5. Keep the old implementation behind a flag until parity is proven.
6. Remove duplicate code only after the receipts pass.
7. Record every cutover in `labs/DECISIONS.md` and `labs/TASKS.md`.

Rollback is a flag change, not a revert of the product.

## Current repository layout

```text
crates/
  mycelium-core/          Cargo package mycelium-db; Rust format and codec core
                          (python and wasm features in the same crate)
shared/
  codec-core.js           one JS codec for Node and browser
integrations/vant/        Node adapter, CLI, and sidecar client
```

The directory keeps the historical `mycelium-core` path; the public Cargo
package is `mycelium-db` and the library crate is `mycelium_core`. Split binding
crates are a future option, not a current boundary.

## Open questions

1. ~~Which package names and Node boundary?~~ Resolved: `mycelium-db` is the
   separate unscoped npm package; `integrations/vant` stays an adapter. R2
   extraction remains open in `PRD_REPO.md`.
2. What is the browser bundle budget?
3. Is a pure-Python fallback required forever, or only during migration?
4. ~~Which platforms must ship Python wheels in the first release?~~ Resolved:
   the current release carries Linux x86_64, Linux aarch64, macOS arm64, and
   Windows x86_64 wheels.
5. Does Node need full DB semantics, or snapshot read/write plus CLI first?
6. What performance regression is acceptable for the first shared-core release?
7. Is a native N-API addon ever worth the distribution cost?
8. Do we need a C ABI for future languages, or is WASM enough?

## Immediate next actions

No Phase 0-3 action remains. Revisit Phase 4 only after a measured Node miss or
a bundle-size requirement that JavaScript cannot meet. Phase 5 waits for a
measured need.

## Success definition

The shared engine is successful when:

- a new format or storage feature is implemented once;
- Python and Node remain first-class and idiomatic;
- existing bytes and receipts still pass;
- browser code uses the same codec where practical;
- a new language can bind to the core without reimplementing the format;
- the maintenance cost is lower than the current two-engine model.

Until then, this is a proposal, not a commitment to rewrite.
