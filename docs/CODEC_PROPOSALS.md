---
permalink: codec-proposals
layout: default
title: "Find and submit a codec or lane"
description: "The one path for a person or an agent who wants to test a codec lane or propose a new codec, with exact commands and what happens next."
---

# Find and submit a codec or lane

Mycelium gets better when people test lanes and propose codecs. You do not need
to change the default lane to help. This page is the whole path for a person or
an agent.

## Pick your track

Ask one question: **does the idea need new bytes or a new decoder?**

| If the answer is... | Your track | What you submit |
| --- | --- | --- |
| No. A registered codec with different bits, parameters, transform, or search setting can do it. | **A. Lane result** | A data-only JSON result from the fixed corpus, checked with `experiments.lane_submit`. |
| Yes. You need a new codec, kernel, packing, fit, or decoder. | **B. Codec proposal** | A data-only proposal JSON, an issue with the codec template, and optional reviewed code with tests. |

Both tracks are data first. A JSON file never runs code. A proposal is not a
lane until a maintainer reviews it, adds in-process code and tests, and
registers it as an opt-in pilot. Only the promotion path in
[promotion](/mycelium/promotion) can change the default lane.

## Track A: test a lane on a registered codec

Use this for a new bit width, residual size, transform, dimension, or search
setting on a codec that already exists. The registered codecs are `packed-d4`,
`packed-e8`, `packed-residual-e8` (the default), `scalar-int8` (pilot), and the
two high-recall pilots `packed-residual-e8-hp` and `packed-residual-e8-e8`. The
registry table is in [codecs](/mycelium/codecs).

1. **Look at what is already measured.** Open [the lane
   leaderboard](/mycelium/lanes) for the synthetic fixed corpus and the 20
   Newsgroups real holdout. In a checkout, get the tools:

   ```bash
   pip install -e ".[dev,experiments]"
   ```

   The browser lab at `/lab` runs the 56-lane sweep locally, with no upload.
2. **Pick one lane and one hypothesis.** For example, `e8.v1.d64.b8.q7.r5` adds
   8 bytes and measured about +0.6 recall points on 20 Newsgroups. Write down
   the lane id and what you expect to win or cost.
3. **Run the fixed-corpus worker.** This writes only your output file:

   ```bash
   python -m experiments.lane_worker \
     --lane e8.v1.d64.b8.q7.r5 \
     --submitter <your-github-handle> \
     --notes "one line on the hypothesis" \
     --output /tmp/lane-result.json
   ```

   Leave out `--lane` to run the default lane. `--lane` accepts any valid
   `LaneSpec` id, for example `d4.v1.d64.b4.q7` or `e8-hp.v1.d64.b8.q6.r10`.
4. **Check the result.** The validator never runs the submitted command:

   ```bash
   python -m experiments.lane_submit --result /tmp/lane-result.json
   ```

   `valid: true` with status `reproduced` means the metrics match a cached
   fixed-corpus score. A lane that is not in the cache reports `measured`, which
   is valid too.
5. **Submit it.** Open an issue with the [lane result
   template](https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md)
   and paste the JSON and the validator output. If you also want a report in
   the repository, open a pull request to `staging` and add a short file under
   `labs/reports/`. Use your own filename if you are an outside contributor; a
   maintainer assigns a task key when the work is picked up.

What happens next: a maintainer reproduces the lane, checks the tradeoff
(bytes, MSE, recall, latency), and adds it to the leaderboard evidence if it is
useful. A default change still needs the evidence gates, a recorded decision,
and a release. A strong lane does not rewrite existing collections.

## Track B: propose a new codec, kernel, transform, or fit

Use this when no registered codec can produce the bytes you want.

1. **Write a data-only proposal.** Copy `labs/data/algo_submission_example.json`
   (also served at `/data/algo_submission_example.json`) to
   `/tmp/proposal.json`. Change `id`, `family`, `codec_id`, `params`, and
   `description`. The schema is `schemas/algo_submission.schema.json`
   (`mycelium-algo-submission@1`). No code, imports, module paths, commands, or
   URLs go in the JSON.
2. **Check its shape locally.**

   ```bash
   python -m experiments.algo_arena --check-submission /tmp/proposal.json
   ```

   The check validates the schema and reports `codec_registered`. If it is
   `true`, run the arena on the fixed corpora:

   ```bash
   python -m experiments.algo_arena --profile quick --corpora synthetic \
     --submission /tmp/proposal.json \
     --out /tmp/proposal-arena.json \
     --report /tmp/proposal-arena.md
   ```

   Use `--profile standard` for the larger fixed corpora when their datasets
   are available. If `codec_registered` is `false`, the idea needs a new
   in-process codec first. That is expected for a new codec; the check still
   proves the JSON shape is valid.
3. **Open an issue.** Use the [codec proposal
   template](https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/codec_proposal.md).
   Include the JSON, the check output, any arena output, the fixed corpus
   hashes and seed, and the failure modes. A negative result is welcome.
4. **If you can write the code, add it in a pull request to `staging`.** A new
   codec enters as an opt-in pilot. The pull request checklist is in
   [codecs](/mycelium/codecs#submit-a-codec):
   - the Python codec class that passes `validate_codec()`;
   - a registry entry in `mycelium/store/codec_registry.py`;
   - golden fixtures in `labs/data/codec_golden/` and a Python test;
   - the Node and browser implementation in `shared/codec-core.js` (refresh
     `web/public/js/codec-core.js` with `python -m experiments.build_web`) with
     matching codes and decoded bytes;
   - fail-closed tests for non-finite input, wrong code width, wrong manifest
     fields, and corrupt fit arrays;
   - manifest fields and the width rule in `docs/FORMAT.md`, plus a row in
     `docs/CODECS.md`;
   - Rust, native, and WASM parity only if the codec joins those readers.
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
- **Real evidence, not synthetic 100%.** A synthetic self-hit is a smoke test,
  not a real-corpus claim.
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
| Fixed-corpus worker and validator | `experiments/lane_worker.py`, `experiments/lane_submit.py` |
| Default lane and promotion | `labs/LANE_DEFAULT.md`, [docs/PROMOTION.md](/mycelium/promotion) |
| Community vote and decision packet | [docs/VOTES.md](/mycelium/votes), [docs/COMMUNITY.md](/mycelium/community) |
| Leaderboard | `/lanes` and `/community` |
| Search framing and idea list | `labs/CODEC_SEARCH.md` |
