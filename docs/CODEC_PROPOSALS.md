---
permalink: codec-proposals
layout: default
title: "Find and submit a codec or lane"
description: "The one path for a person or an agent who wants to test a codec lane or propose a new codec, with exact commands and what happens next."
---

# Find and submit a codec or lane

Mycelium gets better when people test lanes and propose codecs; you do not
need to change the default lane to help. This is the whole path for a person or
an agent.

## Pick your track

Ask: **does the idea need new bytes or a new decoder?**

| If the answer is... | Your track | What you submit |
| --- | --- | --- |
| No. A registered codec with different bits, parameters, transform, or search setting can do it. | **A. Lane result** | A data-only JSON result from a fixed corpus, checked with `mycelium lane verify` or `experiments.lane_submit`. |
| Yes. You need a new codec, kernel, packing, fit, or decoder. | **B. Codec proposal** | A data-only proposal JSON, an issue with the codec template, and optional reviewed code with tests. |

Both tracks are data first. A JSON file never runs code. A proposal is not a
lane until a maintainer reviews it, adds in-process code and tests, and
registers it as an opt-in pilot. Only [promotion](/mycelium/promotion) can
change the default lane.

## Start with a stored idea or negative result

[Ideas](https://mycelium.creadev.org/ideas) lists grounded starter hypotheses
and a searchable negative-results archive; every entry cites committed
evidence. [Lab](https://mycelium.creadev.org/lab) builds one lane on a fixed
corpus and downloads a data-only submission JSON. Its local-data mode reads a
file in the browser, splits it deterministically, hashes, and evaluates it
without upload, exporting schema `mycelium-local-lane-result@1` with
`evidence: "local"` as local-only evidence, not a fixed-profile submission.
Neither page uploads data or runs a server job. `/lanes` shows the verified
candidate ledger of locally reproduced rows marked `not-promoted` plus the
attested lane-results ledger, empty until the trusted workflow records a live
Sigstore attestation; `/ideas` shows starter hypotheses, separately labeled
negative results, and the same attested results ledger.

## Track A: test a lane on a registered codec

Use this for a new bit width, residual size, transform, dimension, or search
setting on an existing codec: `packed-d4`, `packed-e8`, `packed-residual-e8`
(default), `scalar-int8` (pilot), or high-recall pilots
`packed-residual-e8-hp`/`packed-residual-e8-e8`. See
[codecs](/mycelium/codecs).

1. **Look at what is already measured.** Open [the lane
   leaderboard](/mycelium/lanes) for the legacy synthetic fixed corpus and the
   20 Newsgroups real holdout. In a checkout, get the tools with
   `pip install -e ".[dev,experiments]"`; add `graph`
   (`.[dev,experiments,graph]`) for optional store-backed graph search.

   `/lab` runs the local sweep, filters rows, builds one lane on `fixed-64`,
   `fixed-128`, `fixed-128-lg`, `fixed-384`, or `fixed-768`, and evaluates a
   local file without upload. `/lanes` shows the verified candidate ledger:
   locally reproduced data-only submissions marked `not-promoted`, separate
   from default-lane decisions.
2. **Pick one lane and one hypothesis.** For example, `e8.v1.d64.b8.q7.r5` adds
   bytes per code and measured about +0.6 recall points on 20 Newsgroups. Write
   down the lane id and what you expect to win or cost.
3. **Run one fixed-profile lane.** The package CLI defaults to the legacy
   `synthetic-64` profile. It writes only your output file:

   ```bash
   mycelium lane bench e8.v1.d64.b8.q7.r5 \
     --profile fixed-384 \
     --submitter <your-github-handle> \
     --notes "one line on the hypothesis" \
     --output /tmp/lane-result.json
   ```

   Profiles:

   | Profile | Shape | Notes |
   | --- | --- | --- |
   | `synthetic-64` | 64D, 128 fit vectors, self-hit queries | Legacy T35 profile; keeps the historical metrics and hash |
   | `fixed-64`, `fixed-128`, `fixed-384`, `fixed-768` | 64D/128D/384D/768D with held-out queries | Shared SplitMix32 generator; hashes match the browser builder |
   | `fixed-128-lg` | 128D, 512 fit vectors, 128 held-out queries | Same generator; for 128D recall estimates that need more than 24 queries |
   | `digits-64` | 64D real digits, 256 fit vectors, 64 held-out queries | Pinned hash validates without scikit-learn; bench and verify load it lazily, so install `.[experiments]` first |
   | `uci-iris-8`, `uci-wine-16`, `uci-cancer-32` | 8D/16D/32D public UCI holdouts, 3 frozen splits each | Base-install package data; CC BY 4.0 attribution in `mycelium/data/holdout/ATTRIBUTION.md`; public holdouts, not hidden tests |

      The UCI holdouts run across all frozen splits and report mean, sample
   standard deviation, and a 95% confidence interval for `mse`, `self_hit`, and
   `recall_at_10`, plus deterministic `candidates_scanned` and `bytes_read`
   counters. `synthetic-64` keeps its historical eight-key metrics and hash.

   Search profiles `flat` (decoded candidates) and `exact` (raw transformed
   candidates) run in the compute backend; other `SearchSpec` policies fail
   closed. `--backend store` runs through the real compact store path: `flat`
   reads decoded store codes, `exact` uses flat exact search, `ivf` uses the
   store IVF index with exact rerank, and `graph` uses the graph index with
   exact rerank when `mycelium-db[graph]` is installed. It records
   `bench_backend: "store"` and verifies the same way. The experiment command
   still works for the legacy corpus:

   ```bash
   python -m experiments.lane_worker \
     --lane e8.v1.d64.b8.q7.r5 \
     --submitter <your-github-handle> \
     --notes "one line on the hypothesis" \
     --output /tmp/lane-result.json
   ```

   Add `--profile fixed-384` for a shared fixed profile. Omit `--lane` for the
   default; `--lane` accepts any valid `LaneSpec` id, such as
   `d4.v1.d64.b4.q7` or `e8-hp.v1.d64.b8.q6.r10`.
4. **Verify and validate.** The verifier rebuilds the profile and compares
   metrics; the validator checks shape, hashes, and known scores. Neither runs
   the submitted `command`:

   ```bash
   mycelium lane verify /tmp/lane-result.json
   python -m experiments.lane_submit --result /tmp/lane-result.json
   ```

   `valid: true` with status `reproduced` matches a fresh local run or cached
   fixed-corpus score; a valid new lane reports `measured`. Unknown top-level
   fields and keys such as `code`, `url`, `import`, or `module` are rejected;
   `command` is metadata only. The old worker also accepts
   `--verify /tmp/lane-result.json`. Maintainers rebuild the committed candidate
   ledger and Pareto board from verified JSON with
   `python scripts/codec_ledger.py build <files-or-dir>`; rows are deduplicated,
   sorted, reproduced locally, and marked `not-promoted`.
5. **Submit it.** Open an issue with the [lane result
   template](https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md)
   and paste the JSON (one fenced `json` block) and verifier output. The
   validation workflow labels it `submission-valid`, `submission-invalid`, or
   `submission-needs-json` and never runs the command or opens URLs. After
   `submission-valid`, the `verify-lane-result` workflow checks out the trusted
   default branch, rebuilds the frozen profile with
   `mycelium.lane_lab.verify_submission`, and comments the result; it never
   checks out the submitter's commit or runs the JSON `command`. Editing re-runs
   verification; invalid edits remove the label, and the outcome comment and
   Sigstore attestation include the issue body hash and update time, canonical
   submission sha256, trusted commit, runner, and compared metrics (timing
   excluded). For a repository report, open a PR to `staging` with a short file
   under `labs/reports/` (own filename for outside contributors; a maintainer
   assigns a task key). Maintainers run `python scripts/preflight.py --changed`
   and use the PR template (task key or external-proposal marker, fresh base,
   and a `changelog.d/` fragment for user-facing changes).

What happens next: a maintainer reproduces the lane, checks the tradeoff
(bytes, MSE, recall, latency), and adds it to the leaderboard evidence if it is
useful. A default change still needs the evidence gates, a recorded decision,
and a release. A strong lane does not rewrite existing collections. A negative
result stays in the archive after review.

## Track B: propose a new codec, kernel, transform, or fit

Use this when no registered codec can produce the bytes you want. Transform and
fit proposals can run in the arena now when they select a registered in-process
setting. From a checkout, use the Track A install
(`pip install -e ".[dev,experiments]"`); the pilot gate runs pytest and the
parity gate runs Node.

1. **Write a data-only proposal.** Copy `labs/data/algo_submission_example.json`
   (also served at `/data/algo_submission_example.json`) to
   `/tmp/proposal.json`. Change `id`, `family`, `codec_id`, `params`, and
   `description`. The schema is `schemas/algo_submission.schema.json`
   (`mycelium-algo-submission@1`). No code, imports, module paths, commands, or
   URLs go in the JSON. Optional proposal fields:
   - `proposal_type`: `codec`, `transform`, or `fit` (default `codec`);
   - `transform`: `identity`, `hadamard`, seeded `orthogonal`, seeded
     `permutation`, or `dct` (`identity` and `dct` require seed 0; seeded
     transforms take an unsigned 32-bit `transform_seed`);
   - `fit`: `per-block-center-scale` (current codec fit),
     `coordinate-standardize`, `global-standardize`, or
     `per-block-standardize` (learned from the fit split only; arena-only).
2. **Check its shape locally.**

   ```bash
   python -m experiments.algo_arena --check-submission /tmp/proposal.json
   ```

   The check validates the schema and reports `proposal_type`, `transform`,
   `fit`, and `codec_registered`. If `codec_registered` is `true`, run the
   arena on fixed corpora:

   ```bash
   python -m experiments.algo_arena --profile quick --corpora synthetic \
     --submission /tmp/proposal.json \
     --out /tmp/proposal-arena.json \
     --report /tmp/proposal-arena.md
   ```

   Use `--profile standard` for larger fixed corpora when their datasets are
   available. If `codec_registered` is `false`, the idea needs a new in-process
   codec first. That is expected for a new codec; the check still proves the
   JSON shape is valid. `coordinate-standardize` is measured in the arena only
   and does not change snapshot bytes or become a runnable lane by itself.
3. **Open an issue.** Use the [codec proposal
   template](https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/codec_proposal.md).
   Include the JSON in one fenced `json` block, the check output, any arena
   output, fixed corpus hashes and seed, and failure modes. The validation
   workflow labels the issue after the edit and never imports or runs anything
   from the issue JSON. A negative result is welcome.
4. **If you can write the code, start from the scaffold.** Generate a starter
   package outside the registry:

   ```bash
   python scripts/codec_scaffold.py --codec-id demo-lattice --dim-multiple 8 --out /tmp/demo-lattice
   ```

   It writes a working deterministic scalar-int8 package (`python_codec.py`,
   `node_adapter.mjs`, starter tests, a real `golden.json`, README) only under
   `--out`, without editing the registry or a default. Pass the pilot gate:

   ```bash
   python scripts/check_codec_pilot.py --package /tmp/demo-lattice --json
   ```

   The pilot gate checks package files, the Python `validate_codec()` contract,
   starter tests, golden fixture integrity, Python/Node parity, adversarial
   fail-closed cases, registry compatibility, and docs. For a registered codec
   also run `python scripts/check_codec_parity.py --all --json` (committed
   fixtures in Python and Node; a new codec needs its Node helper wired first).
   Then follow the [codec PR checklist](/mycelium/codecs#submit-a-codec): codec
   class and registry entry, golden fixtures and parity tests, Node/browser
   implementation in `shared/codec-core.js` (refresh
   `web/public/js/codec-core.js` with `python -m experiments.build_web`),
   fail-closed tests, manifest fields in `docs/FORMAT.md`, and Rust/native/WASM
   parity only if the codec joins those readers.
5. **Do not change the default.** `packed-residual-e8` 6+5 stays the default
   until a release says otherwise. No existing collection changes.

What happens next: a maintainer reviews the issue or pull request, checks the
evidence and the code, and decides whether to register the codec as an opt-in
pilot. If it clears the [promotion bar](/mycelium/codecs#promotion-bar), it can
become a default later through [promotion](/mycelium/promotion).

## What makes a good submission

- **One hypothesis.** State what should improve and by how much.
- **Honest data.** Report bytes per code, MSE, recall, and speed separately. Do
  not tune on the holdout.
- **Reproducible.** Give the exact command, seed, and corpus hash.
- **Real evidence, not synthetic 100%.** A synthetic self-hit or fixed profile
  is a smoke test, not a real-corpus claim.
- **Negative results stay.** If it does not win, record why. That saves the
  next person time.
- **No secrets or private data.** Use public or synthetic vectors only.
- **Portable bytes.** If you claim a codec, Python and Node must decode the same
  bytes. A codec that wins bytes but breaks recovery or parity is rejected.

## For agents

The path is the same. Work on one bounded hypothesis in your own branch from
`staging`; do not merge, force-push, or push to `main`.

1. Read `.agents/agents/mycelium-lane-scout.md` and follow it.
2. Run a Track A or Track B command above. Write receipts to `/tmp` or your
   branch.
3. Report the command, result, verdict (`supported`, `rejected`, or
   `inconclusive`), and the issue or pull request.
4. Open a pull request to `staging` for code, tests, or a report. Use the lane
   scout report format in the agent file. If a maintainer gave you a task key,
   put it in the title. If you work outside the maintainer flow, do not invent
   one: state `Task ID: none (external proposal)` in the pull request body and a
   maintainer assigns a key if the work lands.
5. Never change the default lane, the community vote packet, or a committed
   receipt from another task.

## Where things live

| Need | Path |
| --- | --- |
| Codec contract, registry, pull request checklist | [docs/CODECS.md](/mycelium/codecs) |
| Deterministic arena and corpora | [docs/ALGORITHMS.md](/mycelium/algorithms) and `experiments/algo_arena.py` |
| Lane identity and sweep | [docs/LANES.md](/mycelium/lanes) and `experiments/lane_sweep.py` |
| Shared lane profiles, validation, and verification | `mycelium/lane_lab.py`, `mycelium lane bench/submit/verify` |
| Fixed-corpus worker and validator | `experiments/lane_worker.py`, `experiments/lane_submit.py` |
| Codec scaffold, pilot gate, and parity gate | `scripts/codec_scaffold.py`, `scripts/check_codec_pilot.py`, `scripts/check_codec_parity.py` |
| Verified candidate ledger and Pareto board | `/lanes`, `scripts/codec_ledger.py`, `labs/data/codec_candidates.json` |
| Public UCI holdouts and attribution | `mycelium/data/holdout/`, `mycelium/data/holdout/ATTRIBUTION.md` |
| Issue JSON validation, lane-result attestation, and negative-result intake | `scripts/validate_issue.py`, `scripts/verify_lane_issue.py`, `.github/workflows/validate-issue.yml`, `.github/workflows/verify-lane-result.yml`, `.github/ISSUE_TEMPLATE/negative_result.md` |
| Default lane and promotion | `labs/LANE_DEFAULT.md`, [docs/PROMOTION.md](/mycelium/promotion) |
| Community vote and decision packet | [docs/VOTES.md](/mycelium/votes), [docs/COMMUNITY.md](/mycelium/community) |
| Leaderboard | `/lanes` and `/community` |
| Starter ideas and negative results | `/ideas`, `labs/data/codec_ideas.json`, `labs/data/codec_negative_results.json` |
| Search framing and idea list | `labs/CODEC_SEARCH.md` |
| Discovery PRD and evidence | `labs/PRD_CODEC_DISCOVERY.md`, `labs/reports/T341_CODEC_DISCOVERY_FOLLOWUPS.md`, `labs/reports/T349_CODEC_DISCOVERY_BUILDOUT.md` |
