# User flows: hobbyist, developer, agent

One engine, three surfaces. The core does not fork by audience; the onboarding,
vocabulary, and defaults do.

## Flow 1: Hobbyist

**Goal:** "I have notes or images; I want search that works without setup."

What they see:

- one install command
- one default lane (E8 residual, batched, portable)
- a short quick start
- a visual result, not a metrics table
- plain labels: *compact*, *exact enough*, *portable*, *fast*
- a safe path: no codec tuning, no benchmark setup, no distributed anything

What stays hidden until asked:

- E8/D4, parity bits, residual packing, ADC, Pareto frontiers
- lane specs, manifest versions, corpus hashes

Success test: a hobbyist can index a small folder and find a known item without
reading `labs/`.

## Flow 2: Developer

**Goal:** "I need to choose a lane, prove it on my corpus, and ship it."

What they see:

- Python and Node APIs
- `MyceliumKV` / `MyceliumDB` and the portable `MYCS3`/`MYCS4` formats
- a lane workflow: sweep, inspect, and submit through
  `python -m experiments.lane_sweep`, `lane_worker`, and `lane_submit`; the
  local catalog uses `lane-add`, `lane-list`, `lane-show`, and `lane-release`,
  and `lane-recommend` selects from measured Pareto data. A single
  `mycelium lane` parent command is not implemented
- `--lane-visibility private` plus a per-export `--release-lane`
- reproducible JSON reports and Pareto output
- explicit failure modes: unknown codec, corrupt delta, dimension mismatch
- a path to swap search policy without changing stored bytes

What they can extend:

- `LaneSpec` and `SearchSpec` today; `TransformSpec`, `CodecSpec`, and
  `RerankSpec` as reviewed extensions
- custom lane parameters through the registry
- new kernels as reviewed code with conformance tests
- the codec contribution path in
  [docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md): a fixed-corpus lane
  result for a registered codec, or a data-only codec proposal with an issue
  and optional reviewed code

Success test: a developer can reproduce a lane result and explain the tradeoff
from the report.

## Flow 3: Agent

**Goal:** "Give me stable operations, machine-readable output, and no prose."

What they see:

- deterministic commands with `--json`
- stable IDs and spec hashes
- explicit schemas and exit codes
- explicit writes; dry-run on copy and audit commands
- machine-readable errors with remediation
- no hidden downloads, no interactive prompts
- reports that can be diffed across runs

Agent-friendly surface:

```text
mycelium-db inspect demo.mycs --json
mycelium-db search demo.mycs --vector "[0.1, 0.2, ...]" --k 5 --json
mycelium-db verify demo.mycs --json
python -m experiments.lane_sweep
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5 --output /tmp/lane-result.json
python -m experiments.lane_submit --result /tmp/lane-result.json
python -m experiments.algo_arena --check-submission /tmp/proposal.json
```

Success test: an agent can plan, execute, verify, and report without scraping
human prose.

## Shared marketing starter

**Tagline:** A database engine for geometric vector codes.

**Three promises:**

1. Compact codes you can decode, not opaque approximations.
2. Portable snapshots that Python and Node read the same way.
3. A measurable lane frontier, not a single magic index.

**Proof points:**

- 93 bytes/code E8 residual vs 48 bytes/code D4 at 64D.
- Historical MYCS2 918-chunk Vant slice: 0.747 MB portable snapshot, 21.5 ms Node load.
- Delta journal: 100 appends in 30.3 ms / 0.160 MB.
- Python and Node round-trip deltas with matching keys.
- Batched replay: 5.5x faster than per-record replay.

**Language ladder:**

| hobbyist | developer | agent |
| --- | --- | --- |
| compact search | codec lane | `LaneSpec` + `codec_id` |
| good enough | recall@k / MSE | metrics schema |
| portable file | `MYCS3` snapshot | magic + manifest + checksum |
| fast search | ADC / IVF / rerank | `SearchSpec` |
| keep a lane local | private lane | `LaneSpec.visibility` + `.private` id |
| save changes | delta journal | `MYCD3` records + CRC32 |

## Non-goals

- Do not make the hobbyist read the geometry lab.
- Do not hide the lane spec from the developer.
- Do not require an agent to parse marketing copy.
- Do not let leaderboard promotion silently rewrite existing collections.
