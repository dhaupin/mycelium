---
name: Negative result
about: Record a documented negative, reverted, or deferred codec, search, or store result
title: "Negative result: <short-id>"
labels: enhancement
---

Use this template to add a negative, reverted, or deferred result to the public
record. Negative results are useful when they are easy to add and cite
committed evidence. Do not include private vectors, secrets, or personal data.

## Summary

- Short id (`lower-case-hyphenated`):
- Verdict (`rejected-measured`, `rejected-no-go`, `reverted`, or `deferred`):
- Hypothesis (one sentence):
- What changed in the decision:
- Evidence path (committed report or receipt in this repository):
- Related sources (committed repository paths only):
- Tags:
- Control lane re-run (for example `e8.v1.d64.b8.q6.r5`):
- Control profile (for example `fixed-128`):
- Control reproduced the reference (`true`; re-run the sweep if `false`):
- Control evidence path (optional committed report or receipt):
- Date (`YYYY-MM-DD`, optional):

## Negative result JSON

The schema is `schemas/negative_result.schema.json`. Paste one data-only JSON
object fenced as `json` with schema `mycelium-codec-negative-result@1`. Do not
include code, imports, module paths, commands, or URLs. The JSON must include a
`control` object with `lane_id`, `profile`, and `matched` (it must be `true`),
plus optional `evidence` as a committed repository path. An automated workflow
validates this block as data only; it never runs or fetches anything named in
the JSON and does not append the entry to the archive automatically.

```json
{ ... }
```

## Checklist

- [ ] The JSON is data only. No code, import, module path, command, or URL appears in it.
- [ ] The JSON includes a `control` block for the reference lane and profile that was re-run, and `matched` is `true`.
- [ ] Evidence and sources are committed repository-relative paths, not URLs.
- [ ] I understand a maintainer reviews the entry before it lands in `labs/data/codec_negative_results.json`.
- [ ] This issue contains no private vectors, secrets, or personal data.
- [ ] The JSON block is fenced as `json`; automated validation labels this issue after the edit.
