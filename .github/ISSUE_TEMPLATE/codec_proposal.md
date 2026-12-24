---
name: Codec or lane proposal
about: Propose a new codec, kernel, transform, fit, or parameter lane for the arena
title: "Codec proposal: <name>"
labels: enhancement
---

Start with `docs/CODEC_PROPOSALS.md`. Use this template for a new codec, kernel,
transform, or fit. For a registered codec with new parameters, use the
[lane result template](https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md) instead.

## Summary

- Proposal type: new codec / new kernel / transform / fit / parameter lane
- Namespaced id (`<family>.<name>`):
- Codec id (use a registered id for a parameter lane):
- Parameters:
- Transform (if any: identity, or hadamard with seed):
- Fit profile (if any: for example per-block-center-scale or standardize):
- Bytes per code formula:
- Dimension multiple:
- Hypothesis (one sentence: expected win or cost):
- Negative-result or prior evidence links (existing issues or reports):
- Existing codec or paper this builds on:

## Data-only proposal JSON

The schema is `schemas/algo_submission.schema.json`. Copy the shape from
`labs/data/algo_submission_example.json` and paste your JSON here. Use
`mycelium-algo-submission@1`. Do not include code, imports, module paths,
commands, or URLs. An automated workflow validates this fenced JSON block as
data only; it never runs or imports anything named in the JSON.

```json
{
  "schema": "mycelium-algo-submission@1",
  "id": "family.name",
  "version": 1,
  "family": "family",
  "codec_id": "registered-codec-id",
  "params": {},
  "description": "..."
}
```

## Local check and measurements

- Output of `python -m experiments.algo_arena --check-submission <file>`:
- Scaffold and parity gate status (`scripts/codec_scaffold.py`, `scripts/check_codec_parity.py`), when code is included:
- Arena command (when `codec_id` is registered):
- Receipt path or attached output:
- Fixed corpus hashes, seed, and profile:
- Bytes per code, MSE, recall@10, exact query rate:

## Conformance and failure modes

- Python and Node status for this codec or parameter lane:
- Non-finite input:
- Wrong code width or wrong manifest field:
- Corrupt fit arrays:

## Checklist

- [ ] The JSON is data only. No code, import, module path, command, or URL appears in it.
- [ ] I ran `python -m experiments.algo_arena --check-submission <file>` and pasted the result.
- [ ] I read `docs/CODEC_PROPOSALS.md`, `docs/ALGORITHMS.md`, `docs/CODECS.md`, and the promotion bar.
- [ ] I understand a proposal is not a lane. A maintainer reviews it, adds in-process code with tests and parity evidence, and registers it as an opt-in pilot.
- [ ] I understand the default lane changes only through the recorded decision path in `docs/PROMOTION.md` and a release.
- [ ] This issue contains no private vectors, secrets, or personal data.
- [ ] The JSON block is fenced as `json`; automated validation labels this issue after the edit.
