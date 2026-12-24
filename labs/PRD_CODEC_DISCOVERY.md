# PRD - codec discovery and community contributions

**Version:** 0.1 draft
**Status:** active; follow-ups 1-8 shipped; follow-up 9 intentionally not started
**Owner:** unassigned
**Updated:** 2026-12-24
**Related:** [PRD_INDEX.md](PRD_INDEX.md), [PRD.md](PRD.md),
[PRD_FEATURES.md](PRD_FEATURES.md), [CODEC_SEARCH.md](CODEC_SEARCH.md),
[../docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md),
[../docs/ALGORITHMS.md](../docs/ALGORITHMS.md),
[../docs/CODECS.md](../docs/CODECS.md), [TASKS.md](TASKS.md)

## Agent brief

- **Build:** the contributor loop from hypothesis to verified lane result or
  codec proposal: fixed profiles, package CLI, reproduction verifier, codec
  scaffold, arena transform/fit proposals, idea and negative-result archive,
  issue validation, and the browser lane builder.
- **Start here:** follow-ups 1-8 are shipped. Read the work breakdown and
  acceptance evidence below, then use the standalone contributor path in
  [../docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md).
- **Do not:** start follow-up 9, invent voters, aliases, ballots, codec
  proposals, or results, execute submitted JSON, commands, URLs, or
  third-party code, add a production backend or automatic upload, change the
  default lane, rewrite existing snapshot bytes, or reuse community vote
  packet data.
- **Done when:** each shipped follow-up has a test or receipt listed under
  acceptance evidence, the contributor docs name the safe path, and the site
  build and focused checks pass.
- **Blocked by:** follow-up 9 only. It needs four real community seats filled
  through the recorded process; do not fabricate seats or open a ballot.
- **Read next:** [../docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md),
  [../labs/CODEC_SEARCH.md](../labs/CODEC_SEARCH.md), [TASKS.md](TASKS.md).

## Problem

A contributor could run one 64D synthetic lane or propose a codec, but the path
was split across experiment scripts and browser helpers. Contributors could not
test common embedding sizes or a real holdout, could not build a custom lane
and export a result that Python accepts, and had no single command to verify a
result. New codec authors had a checklist but no scaffold or one-command parity
gate. Transform and fit ideas could not enter the arena as data. Useful starter
ideas and negative results were buried in reports, and issue submissions needed
manual shape checks. The community vote path (follow-up 9) stays closed until
four real seats exist.

## Goals

1. Bench one lane across fixed dimensions, a real holdout, and explicit search
   profiles without changing legacy 64D receipts.
2. Reproduce a submitted result locally with one data-only command.
3. Generate a codec starter package outside the registry and run one
   Python/Node parity gate on golden fixtures.
4. Accept data-only transform and fit proposals in the arena and measure them
   in process.
5. Publish grounded starter hypotheses and a searchable negative-results
   archive.
6. Validate template issue JSON safely and apply one triage label without
   executing anything from the issue.
7. Expose `mycelium lane bench`, `mycelium lane submit`, and
   `mycelium lane verify` from the base package.
8. Build a custom lane in `/lab`, filter the sweep, choose a fixed corpus, and
   export a submission that Python validates and verifies.
9. Keep community seat collection and ballots out of scope until real people
   are confirmed.

## Non-goals

- Community seats, aliases, ballots, votes, or promotion decisions (follow-up
  9). The default lane and existing votes do not change.
- Arbitrary code or plugins in submissions, dynamic imports, or executing the
  `command` field.
- A server, database, automatic upload, telemetry, or remote verification.
- New codec kernels or changes to snapshot formats, `MYCS3`, or `MYCS4`.
- Real-holdout claims from fixed synthetic profiles or claims that browser
  timings are benchmark evidence.
- IVF, graph, or ADC runtime search inside `lane bench`; flat and exact only
  are measured there. Store search policy remains separate.
- Changing an existing collection's lane or opening a promotion vote.

## Scope

In scope: the eight follow-ups above, their tests, the contributor docs, the
PRD and task log. Out of scope: follow-up 9 and any default-lane change.

### Shared fixed profiles

`synthetic-64` is the legacy profile and keeps its existing hash, metrics, and
worker command. `fixed-64`, `fixed-128`, `fixed-384`, and `fixed-768` use a
shared SplitMix32 generator in Python and JavaScript so a browser export
matches Python bytes and hashes. `digits-64` is an optional real holdout from
`sklearn.datasets.load_digits` with pinned hash `d86da8d1...`; its metadata
validates without scikit-learn, while bench and verify load it lazily and fail
closed with install guidance when scikit-learn is absent. Fit vectors and
held-out queries are separate for the fixed and real profiles.

### Search profiles

`lane bench` and the browser builder support `flat` (decoded candidates
against raw transformed queries) and `exact` (raw transformed candidates).
Other `SearchSpec` policies stay identity metadata and fail closed with a clear
message rather than silently producing misleading metrics.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| L1 | Multi-dimension, real-holdout, and flat/exact lane profiles in `mycelium/lane_lab.py` and worker | - | `tests/test_lane_lab_core.py`, `tests/test_lane_worker.py`, `tests/lane_builder.test.mjs` |
| L2 | One-command verifier `mycelium lane verify` / worker `--verify` | L1 | reproduced/measured/invalid tests in `tests/test_lane_lab_core.py` and `tests/test_lane_submit.py` |
| L3 | Codec scaffold and Python/Node golden parity gate | - | `scripts/codec_scaffold.py`, `scripts/check_codec_parity.py`, `tests/test_codec_scaffold.py` |
| L4 | Data-only transform and fit proposals in arena | - | `tests/test_algo_proposals.py`, `tests/test_algo_arena.py`, schema and registry validators |
| L5 | Starter hypotheses and negative-results archive at `/ideas` | L1 | `labs/data/codec_ideas.json`, `labs/data/codec_negative_results.json`, `tests/test_ideas_archive.py` |
| L6 | Safe issue JSON validation and triage label workflow | L1, L4 | `scripts/validate_issue.py`, `.github/workflows/validate-issue.yml`, `tests/test_issue_validation.py` |
| L7 | Package-native `mycelium lane bench/submit/verify` | L1, L2 | `tests/test_lane_lab_core.py`, `tests/test_cli.py` |
| L8 | Browser custom lane builder, filters, and validated export | L1 | `tests/lane_builder.test.mjs`, `tests/lane_lab.test.mjs`, site build |
| L9 | Community seats and vote collection | real four-seat roster | intentionally not started; no code or data |

## Acceptance evidence

- `mycelium lane bench`, `mycelium lane verify`, and `mycelium lane submit`
  work from the base package; CLI tests prove no `experiments` import.
- Fixed-profile hashes match in Python and Node; the actual `/lab` browser
  download returned `reproduced` from `mycelium lane verify`. The real
  `digits-64` holdout ran and verified with scikit-learn installed, while
  pinned metadata validated without it.
- Legacy `synthetic-64` worker output and cached score validation still pass.
- A codec scaffold writes only under `--out`; the parity gate passes all
  committed golden fixtures and fails on a tampered fixture.
- Transform and fit proposals validate as data only and run in the arena when
  the `codec_id` is registered; unknown codecs stay valid shapes that do not
  run.
- `/ideas` filters committed hypotheses and negative results; every source path
  exists and no executable fields are present.
- Issue validation handles valid lane/codec JSON, missing or malformed JSON,
  unknown or forbidden fields, non-integer code widths, oversized bodies, and
  never runs the `command` field. Local workflow-step and label-step checks
  pass; actual GitHub Actions execution waits for a push.
- `/lab` keeps the local sweep, adds filters and a custom builder, and exports
  the shared submission shape with no network upload.
- Full joined checks on this branch are recorded in
  [reports/T341_CODEC_DISCOVERY_FOLLOWUPS.md](reports/T341_CODEC_DISCOVERY_FOLLOWUPS.md).

## Risks

| Risk | Mitigation |
| --- | --- |
| Browser and Python corpora drift | Shared generator spec, pinned hashes, Node tests, Python verification of browser-shaped exports |
| Submitted JSON treated as code | Data-only validators reject unknown fields and forbidden keys, with allowlists and no subprocess/eval/import/URL fetch in validators |
| Legacy receipts shift | Legacy profile, command, and cache checks kept unchanged |
| Synthetic profiles read as real evidence | Docs and UI label fixed profiles as synthetic; real-holdout option is explicit |
| Scikit-learn absent in lean installs | Pinned metadata validates without scikit-learn; bench and verify lazily import it with clear install guidance |
| Issue workflow side effects | One triage label only, trusted checkout, no issue-code execution, no comments |
| Follow-up 9 scope creep | Explicit no-go in this PRD; no seat, ballot, alias, or vote data added |

## Open questions

- Should future `lane bench` search profiles add IVF or graph runtime metrics
  with a minimal package index, or stay flat/exact while the store index remains
  separate?
- Should a committed small real-holdout fixture replace the optional
  scikit-learn profile for base installs?
- Which browser profile sizes should be added before 768D is too slow for a
  quick local smoke check?

## Handoff

- Follow-ups 1-8 are built on branch `freebuff/codec-followups` and committed
  for review. Focused Python, Node, site build, parity, task-key, browser
  download, desktop/mobile eyes, workflow-step, WASM, and native checks pass;
  see the evidence report.
- Follow-up 9 is the only open item. It waits for four real confirmed community
  seats through [../docs/COMMUNITY.md](../docs/COMMUNITY.md) and
  [../docs/VOTES.md](../docs/VOTES.md). Do not create placeholder seats,
  aliases, ballots, or votes.
- Do not touch the default lane, existing promotion records, snapshot formats,
  or committed historical receipts while closing documentation or CI follow-ups.
- Docs updated with this slice: PRD index, codec proposals guide, algorithms
  guide, lanes guide, codec guide, codec search framing, and `TASKS.md`.
