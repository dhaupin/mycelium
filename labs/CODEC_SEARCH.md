# Codec/Lane Search: the haystack framework

> **Start here today.** The practical contributor path is
> [docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md): pick a track, run the
> fixed-corpus check, and open an issue or pull request. This file is the
> framing, the idea list, and the negative results behind that path.

## Premise

There are infinitely many geometric shapes, but the useful codec space is much
smaller. A codec is not a shape alone. It is a **lane**:

```text
kernel geometry + fit + quantizer + residual + packing + search policy
```

E8 and D4 are kernels. `packed-residual-e8` and `packed-d4` are lanes built from
those kernels. One kernel can produce many lanes by changing block layout, bits,
residual grouping, packing order, fit, and parity handling.

So the haystack is not "all shapes." It is the parameterized lanes around a small
set of kernels, plus a rare new kernel when one earns its way in.

## Candidate contract

A lane should be data, not arbitrary code:

```json
{
  "spec": 1,
  "kernel": "e8",
  "dim": 384,
  "block": 8,
  "base_bits": 6,
  "residual_bits": 5,
  "fit": "per-block-center-scale",
  "packing": "little-endian-contiguous",
  "search": {
    "spec": 1,
    "policy": "ivf",
    "candidate_budget": 128,
    "nprobe": 8,
    "rerank": "exact"
  },
  "visibility": "private"
}
```

The canonical lane id and spec hash are derived from this object; an explicit
`id` is not part of the spec. `search` and `visibility` are optional. Omitting
`search` means the flat default; omitting `visibility` means public. Both are
part of the lane identity:
`LaneSpec.spec_hash()` and `LaneSpec.lane_id()` cover them, and the Python and
edge canonicalizers must agree. A private lane keeps its codec recipe local
until the owner releases one portable export. `SearchSpec` is identity metadata
for store operations today, not a stored runtime plan, and `MYCS3` does not
carry it yet. `mycelium lane bench` and the browser lane builder evaluate only
the `flat` and `exact` search profiles; other policies fail closed there.

Required behavior:

- deterministic `fit(vectors)` and `describe()`
- `encode(vector) -> bytes`
- `decode(code) -> vector`
- fixed `code_nbytes`
- manifest round-trip (`lane` + legacy codec fields)
- Python and Node decode the same bytes, property-tested across d4 q2..q8 and
  e8 base/residual 2..8 at dims 64/128/384/768 in
  [`tests/test_lane_conformance_grid.py`](../tests/test_lane_conformance_grid.py)

## Sweep controls and budgets

A negative sweep needs a control and a stated budget. `python -m experiments.lane_control
--profile fixed-128` re-runs the default `e8 6+5` inside the sweep, fails when it drifts from a
`--baseline`, and records a `coverage` block (candidates, grid extent, timing repeats, seed) so
"nothing beat the frontier" says what was searched. It writes its own report and does not touch
`labs/data/lane_sweep_report.json`.

## Sweep a named profile

`python -m experiments.lane_sweep --profile fixed-128-lg --timing-free` uses the
profile's train split and held-out queries, records `corpus.profile` with the
pinned hash, and writes `labs/data/lane_sweep_fixed-128-lg.json` unless `--out`
names another path. The legacy `--dim`/`--samples` sweep keeps
`labs/data/lane_sweep_report.json` and its self-query metrics.

## Forage a pinned foray

`python -m mycelium forage run foray.json --out /tmp/forage` expands a grid of
lane specs on a pinned profile and writes one content-addressed receipt per
unit; `python -m mycelium forage verify /tmp/forage` recomputes every receipt.
Receipts are data only. The foray carries the corpus hash and the code/harness
pins, and the forager refuses a corpus that does not match. Signing and colony
sync are the next phase.

## Join a colony

A colony is a Gistory chain. The pairing token and passphrase stay in the
environment, never in a file.

```bash
export MYCELIUM_FORAGE_TOKEN='GS1-...'
export MYCELIUM_FORAGE_PASSPHRASE='...'
python -m mycelium forage join --device-name hypha-1
python -m mycelium forage status
python -m mycelium forage publish /tmp/forage
```

`join` registers the device and pushes the merged colony state. `status` pulls
and prints counts. `publish` appends the receipts in a forage directory.
`--relay` selects another Gistory relay, and `--token-env` / `--passphrase-env`
name a different environment variable. Set `MYCELIUM_FORAGE_RELAY` to change
the default for every command. The forager accepts only a
`GS1-<chainId>.<writeSecret>` token and writes no credential anywhere.

The self-hosted relay is `dhaupin/mycelium-sync` at
`https://mycelium-sync.creadev.org`: a coreforge site plus Gistory's sync
routes at `v1.2.0` (`27125938`). Point a colony at it with
`--relay https://mycelium-sync.creadev.org` or the environment variable; the
wire protocol is the same.

## Sign and claim

`forage keygen` prints an Ed25519 seed and its public key. Keep the seed in a
secret manager, never in a file.

```bash
export MYCELIUM_FORAGE_KEY='...'
python -m mycelium forage run foray.json --out /tmp/forage --sign
python -m mycelium forage verify /tmp/forage --require-signature
python -m mycelium forage claim foray.json --count 2 --expires-minutes 15
python -m mycelium forage run foray.json --out /tmp/forage --shard <shard> --sign
python -m mycelium forage publish /tmp/forage --require-signature
```

A receipt's signature covers its `receipt_hash`. Verification recomputes the
metrics and checks the signature when present; `--require-signature` refuses an
unsigned receipt. `claim` picks free shards by this device's hash priority,
skips live claims, and writes a lease that expires; `run --shard` then runs
only the claimed units.

## Reproduced and attested results

A lane result moves from validated to reproduced to attested without trusting the
issue. `.github/workflows/validate-issue.yml` labels a well-formed data-only JSON
submission `submission-valid`. That label starts
`.github/workflows/verify-lane-result.yml`, which checks out the trusted default
branch, rebuilds the frozen corpus, and recomputes the metrics with
`mycelium.lane_lab.verify_submission`. It never checks out the submitter's commit,
runs the JSON `command` field, imports submitted code, or fetches a URL.
`scripts/verify_lane_issue.py` writes the canonical submission JSON, a predicate
with the report sha256, trusted commit, runner, and compared metrics, and an issue
comment. `actions/attest` signs the predicate as a Sigstore attestation; timing
fields are excluded from the comparison. A tampered metric produces
`reproduced: false` and a named mismatch, not a pass.

A negative result in `.github/ISSUE_TEMPLATE/negative_result.md` now requires a
`control` object (`lane_id`, `profile`, `matched: true`, optional `evidence`), so a
sweep cannot record a null result when its own control did not reproduce the
reference. `experiments.lane_control` produces that control and budget block.

The attestation path is edit-safe: the predicate and comment include the issue
body hash and update time, issue edits re-run verification, invalid edits lose
the `submission-valid` label and get a short failure comment, comments are
deduplicated, and artifacts are uploaded. A manual `workflow_dispatch` self-test
reproduces a committed fixture and checks the Sigstore attestation. Trusted
reviewer outputs can be copied into the data-only `verified_lane_results.json`
ledger with `scripts/lane_evidence.py` after the live workflow records a real
attestation; `/lanes` and `/ideas` show the ledger and label the documented
negative-results archive separately. Report:
`labs/reports/T375_ATTESTATION_HARDENING.md` and
`labs/reports/T377_VERIFIED_LANE_BOARD.md`.

## Agent preflight

Before a sweep, `python -m experiments.doctor` checks numpy, scikit-learn, Node, and lists the
registered profiles; it prints the install line for anything missing. The submission contract is
readable without the source: `python -m experiments.lane_submit --print-schema` prints the schema
and allowed fields. Build a spec with `LaneSpec.d4(dim, bits)` or
`LaneSpec.e8(dim, base, residual)` instead of positional fields. `python -m experiments.codec_golden`
refuses to overwrite the committed fixtures unless you pass `--force`.

`python scripts/preflight.py --changed` selects focused checks for changed paths
and runs `experiments.doctor`; `--dry-run --json` only prints the plan.
`python scripts/pr_contract.py` checks a PR title or body for a canonical task
key (or the documented external-proposal marker) and can verify a fresh base.
CI wraps gate steps with `scripts/run_gate.py`, which emits a named error
annotation and step-summary line on failure. Reports:
`labs/reports/T376_PREFLIGHT_PR_CONTRACT_GATES.md` and
`labs/reports/T381_CHANGELOG_FRAGMENTS.md` (fragments and shared-doc rules).

## Reproducing a sweep

`labs/data/lane_sweep_report.json` embeds `generated_at` and per-lane milliseconds, so two machines
cannot produce the same file. `python -m experiments.lane_sweep --timing-free` omits the timestamp,
the cache flags, and `fit_ms`/`encode_ms`/`decode_ms`/`search_ms`, sets `timing_free: true`, and
leaves only deterministic metrics. Use that file as the reproduction artifact; keep the timed
report for latency decisions. `--out` and `--scores-out` let you write somewhere other than the
committed paths. `scripts/check_timing_free_report.py` enforces the timing-free shape (run it in
CI via `.github/workflows/timing-free.yml`).

`experiments/lane_sweep.py --search-budget-ms` records the RF-1 rate floor, search time, and a
within-budget flag summary. `scripts/lane_frontier.py` builds the committed
`labs/data/lane_frontier.json` (also copied to `web/public/data/`) and `/lanes` shows the floor
and cost table. `python -m experiments.lane_plan` reads the sweep and report data without running
new fits and prints the next untried experiments, deduplicating scored, reported, and candidate
lanes. The browser codec path is covered across all 224 LaneSpec grid cases by
`experiments/lane_browser_conformance.mjs` and its Python/Node tests. Reports:
`labs/reports/T378_LANE_FRONTIER_PLANNER.md` and
`labs/reports/T380_BROWSER_GRID_CONFORMANCE.md`.

## Codec versus search

Codecs and search are intertwined but separable.

- A **codec** maps a vector to fixed-width bytes and back.
- A **search policy** maps a query to candidate rows: flat ADC, IVF, graph, LSH,
  or exact rerank.
- A **lane profile** composes one codec with one search policy and a publication
  scope. The current data class is `LaneSpec`; `CodecSpec` and `LaneProfile` are
  design vocabulary, not separate runtime classes.

They must be benchmarked together, because a codec can look good under ADC and
bad under exact search. But they should not be fused in the spec: a user may want
the same E8 codec with flat, IVF, or exact search. The default profile can bundle
both; advanced users can swap the search half without changing stored bytes.

The leaderboard publishes profiles, not just codecs. The CLI keeps the local
catalog commands (`mycelium lane-list`, `lane-show`, `lane-add`, `lane-release`,
and `lane-recommend`) and adds the package-native contributor group:

```text
mycelium lane bench <lane-id> --profile fixed-384 --output /tmp/lane-result.json
mycelium lane verify /tmp/lane-result.json
mycelium lane submit /tmp/lane-result.json
```

`mycelium lane bench` defaults to the legacy `synthetic-64` profile. Fixed
profiles `fixed-64`, `fixed-128`, `fixed-128-lg`, `fixed-384`, and `fixed-768` share one
deterministic generator and hash in Python and the browser; `digits-64` is an
optional real holdout from scikit-learn. Every named profile asserts its pinned hash in
`build_profile`, so drift raises `ProfileHashMismatch`. `flat` and `exact` search profiles run
in the bench; other `SearchSpec` policies fail closed there. The experiment
scripts `python -m experiments.lane_sweep`, `python -m experiments.lane_worker`,
and `python -m experiments.lane_submit --result <result.json>` remain valid.

One command, one manifest, one validation path. Users should not need to write a
Python and a Node decoder just to test a parameter sweep.

## Leaderboard and promotion

A leaderboard entry moves through:

```text
proposed -> measured -> reproduced -> vetted -> accepted -> default
```

Promotion requires:

- a valid `LaneSpec` and conformance result;
- fixed-corpus scores with the corpus hash and code version;
- a reproducible command, not a screenshot;
- a holdout or hidden validation set to reduce overfitting;
- review and maintainer sign-off through the recorded community-vote or
  maintainer-decision path (ADR-63);
- a release that pins the new default while keeping old lanes readable.

“Move the system to the Pareto frontier by default” means the **next release**
ships the accepted profile as the default. It does not mean live databases are
silently rewritten.

Submission payload:

```json
{
  "schema": "mycelium-lane-submission@1",
  "spec": {"...": "..."},
  "spec_hash": "<64 lowercase hex>",
  "corpus_hash": "<64 lowercase hex>",
  "code_version": "<package-version>",
  "harness_version": "1",
  "metrics": {
    "bytes_per_code": 0,
    "compression_ratio": 0.0,
    "mse": 0.0,
    "self_hit": 0.0,
    "fit_ms": 0.0,
    "encode_ms": 0.0,
    "decode_ms": 0.0,
    "search_ms": 0.0
  },
  "command": "python -m experiments.lane_sweep --force",
  "notes": "optional"
}
```

The full reference payload is `labs/data/lane_submission_example.json`; the
schema is `labs/data/lane_submission.schema.json`. Newer banked submissions may
also carry `corpus_profile`, `recall_at_10`, and `query_count`; the verifier
ignores timing fields and compares bytes, MSE, and recall. A JSON file never
runs code, and `mycelium lane verify` rebuilds the profile locally instead of
executing the `command` string.

## Component map: beyond codec and search

Most vector-store work is not another codec. Split candidates into three rings.

### 1. Lane axes (measured together, candidate for the leaderboard)

- **TransformSpec** - normalize, whiten, PCA, random rotation, Hadamard,
  coordinate permutation, dimension reduction. This can change quantization
  error more than swapping E8 for D4.
- **FitSpec** - center/scale, per-block/per-cell, k-means codebooks, learned
  centroids, calibration corpus.
- **KernelSpec** - lattice, manifold, product construction, block mixing,
  parity/coset rules.
- **CodecSpec** - encode/decode and fixed-width residual layout.
- **PackingSpec** - bit order, endianness, code width, variable-length fallback.
- **SearchSpec** - flat ADC, IVF, graph, LSH, exact, candidate budget,
  multi-probe policy.
- **RerankSpec** - decoded rerank, exact float rerank, top-k merge, distance
  metric (L2, cosine, inner product).
- **FilterSpec** - metadata, ACL, tenant, time, or scalar range filters applied
  before/after candidate generation.

These are swappable and can change measured recall, latency, or bytes. They
belong in a `LaneProfile`, but only when we can test them independently.

### 2. Store axes (gates, not leaderboard columns)

- snapshot format and versioning
- WAL, delta journal, compaction, vacuum
- transactions, MVCC, concurrency, isolation
- cache, memory budget, eviction
- encryption, checksums, crash recovery
- schema, migration, lane re-encoding
- deletion, retention, tombstone cleanup

These are correctness and operability requirements. A candidate that wins bytes
but corrupts recovery is not a candidate. Keep them as pass/fail gates and
separate benchmarks.

### 3. Ecosystem axes (separate tracks)

- embedding model, inference, chunking, ingestion, deduplication
- API/protocol: Python, Node, HTTP, sidecar
- benchmark corpus, ground truth, oracle, holdout design
- registry, leaderboard, signing, promotion, deprecation
- visualizer, projections, residual heatmaps, folding-style UI
- security, sandboxing, resource limits, untrusted submissions
- sharding, replication, remote indexes, distributed execution
- observability: metrics, traces, per-query explanations

These matter to adoption, but they are not codec geometry. Mixing them into the
lane score makes the frontier meaningless.

### The practical rule

An axis joins `LaneProfile` only if:

1. it has a stable, testable contract;
2. it can be swapped independently;
3. it changes a metric we care about;
4. it can be reproduced on a fixed corpus.

Everything else is a gate, a context label, or a separate roadmap. Do not build
one giant universal spec. Build small specs that compose.

## Make the haystack finite

Apply these constraints before generating candidates:

- fixed dimension and block size
- fixed code-byte budget
- O(1) random access
- decode in Python and Node
- bounded fit cost
- one manifest, no hidden state

A practical sweep is roughly:

```text
kernel:       e8, d4, mixed-block
block layout: contiguous, interleaved, rotated, permuted
base bits:    2..8
residual bits: 0..8
residual group: per-block, per-vector, shared
fit:          global, per-block, per-cell
packing:      little/big endian, coordinate order
parity:       explicit, shared
```

That is a large but finite space, and most combinations can be pruned cheaply.

## The funnel

Do not run the full corpus on every candidate.

1. **Schema check** - spec validates, numbers are in range.
2. **Conformance** - round-trip a handful of adversarial vectors.
3. **Proxy** - predicted bytes, scale, and quantization error.
4. **Small benchmark** - 64-256 vectors, fixed seeds.
5. **Full corpus** - top candidates only.
6. **Interop** - Python encode, Node decode, and the reverse.
7. **Robustness** - zeros, duplicates, outliers, odd dimensions.

Failures are recorded, not silently dropped.

## Ranking and cache

Report a Pareto frontier, not one score:

- bytes per code
- reconstruction MSE / top-1 self-hit
- build/encode/decode time
- search time and memory
- Node compatibility

Every result carries:

```text
spec_hash + corpus_hash + code_version + metrics + timestamp
```

Cache results in JSONL or SQLite. Symmetric or semantically identical specs are
canonicalized and deduplicated.

## Community version (MVP)

The SETI/amino-folding analogy works if candidates are **data-only**:

- contributors run a local worker on a fixed corpus
- they submit data-only JSON receipts, not arbitrary executables
- a trusted job re-runs or verifies the winning candidates
- a leaderboard shows the Pareto frontier
- a visualizer projects lattice points and residuals so the search is legible

Do not `eval` community code or accept arbitrary decoder plugins. Parameter sweeps
can be generic and safe. New kernels should arrive as reviewed code plus
conformance tests.

Phases:

1. **Parameter sweep** - E8/D4 bits, layout, residual grouping; web leaderboard.
2. **Kernel proposals** - reviewed Python/Node implementations with tests.
3. **Visual search** - 4D/8D projections, residual heatmaps, folding-style UI.

## What to build first

T33: `LaneSpec` dataclass, canonical spec hash, `experiments/lane_sweep.py`, and
a JSONL scoreboard over E8/D4 parameters. Do not add a new kernel yet.

T34: publish the scoreboard as a static/Pareto page, add the data-only submission
format and verification flow, and write the promotion rules into the PRD. Do not
run community code.

T33 landed: 56 E8/D4 candidates, 56 conformance passes, 15 Pareto lanes, and
56/56 cache reuse. T34 landed the static leaderboard (now `/lanes`), the
data-only validator, and the promotion checklist (labs/LANE_DEFAULT.md).
T35 added a fixed-corpus worker and a bounded Pages Function edge validator;
the heavy sweep stays off the edge. T269 added the data-only algorithm arena
(`experiments/algo_arena.py`, `schemas/algo_submission.schema.json`). The
current intake for new codecs and lane results is
[docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md).

Follow-ups 1-8 landed under [PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md):
multi-dimension and real-holdout profiles plus flat/exact search in
`mycelium/lane_lab.py`; package-native `mycelium lane bench/submit/verify` and
the local reproduction verifier; the codec scaffold and Python/Node golden
parity gate (`scripts/codec_scaffold.py`, `scripts/check_codec_parity.py`);
data-only transform and fit proposals in the arena; grounded starter
hypotheses and the negative-results archive at `/ideas`; safe fenced-JSON issue
triage with one label; and the `/lab` custom lane builder with filterable sweep
results and a browser export verified by the same Python hashes. Follow-up 9
(community seat collection and ballots) is intentionally not started and stays
blocked until four real seats exist.

That gives us a reusable harness before we chase exotic geometry. The first
question is not "is there a better shape?" It is "which lane parameters around
the kernels we already trust are on the Pareto frontier?"

## Open questions

- Are rotations/permutations of E8 genuinely different lanes or one lane?
- Can 12-5 duoprism blocks mix cleanly with E8/D4 blocks at fixed code width?
- How should a query planner choose a runtime index while `SearchSpec` remains
  part of the lane identity?
- How much fit cost is acceptable for a static snapshot versus a live write path?
- What is the smallest corpus that predicts full-corpus ranking?
