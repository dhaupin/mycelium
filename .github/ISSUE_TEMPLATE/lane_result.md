---
name: Lane result
about: Submit a fixed-corpus result for a lane on a registered codec
title: "Lane result: <lane-id>"
labels: enhancement
---

Start with `docs/CODEC_PROPOSALS.md`. Use this template when a registered codec
with different parameters can do the job. For a new codec, kernel, transform,
or fit, use the codec proposal template instead.

## Lane

- Lane id (`<kernel>.v1.d64...`):
- Registered codec:
- Parameters changed from the default:
- Corpus profile (for example `synthetic-64` or `fixed-384`):
- Search profile (`flat` or `exact`):
- Transform (identity, or hadamard with seed):
- Hypothesis (one sentence):
- Negative-result or prior evidence links (existing issues or reports):

## Result JSON

Paste the file written by `experiments.lane_worker`, `mycelium lane bench`,
`mycelium lane verify`, or exported from the browser lab here. The schema is
`mycelium-lane-submission@1`
(`labs/data/lane_submission.schema.json`). Do not add code or a script to this
issue. An automated workflow validates this fenced JSON block as data only; it
never runs the command field or opens a URL.

```json
{ ... }
```

## Commands and check

- Command:
- Output of `mycelium lane verify <file>` or `python -m experiments.lane_submit --result <file>`:
- Metrics (bytes per code, MSE, recall, latency):

## Checklist

- [ ] The JSON is data only. No code, imports, module paths, or URLs appear in it. The `command` field is a metadata label and is never executed.
- [ ] I ran `experiments.lane_worker` and `experiments.lane_submit` on this checkout.
- [ ] The lane uses a registered codec. New codecs go through the codec proposal template.
- [ ] I read `docs/CODEC_PROPOSALS.md` and `docs/CODECS.md`.
- [ ] I understand a result is not a lane and does not change the default.
- [ ] This issue contains no private vectors, secrets, or personal data.
- [ ] The JSON block is fenced as `json`; automated validation labels this issue after the edit.
