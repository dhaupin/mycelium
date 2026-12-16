---
permalink: releases
layout: default
title: "Releases and registry status"
description: "How the public release ledger is generated from CHANGELOG.md and the npm, PyPI, native PyPI, and crates.io APIs."
---

# Releases and registry status

The public release ledger is at
[mycelium.creadev.org/releases](https://mycelium.creadev.org/releases). It is a
rendering of one generated data file, not a second hand-written release page.

## Sources

- `CHANGELOG.md` is the release history: version, date, summary, sections, and
  entries.
- The npm registry, PyPI, native PyPI, and crates.io APIs supply the current
  published version and publish time for each project.
- `pyproject.toml` supplies the canonical local version.

The generator writes `web/src/data/releases.json`. The `/releases` page imports
that file, and `tests/test_releases.py` checks that the JSON still matches the
changelog and the local version.

## Refresh

```bash
npm run releases:sync     # fetch registries and rewrite the JSON
npm run releases:check    # fail if the JSON is stale
```

`npm run build` also runs the generator in offline mode first. That re-reads
`CHANGELOG.md` and the local version, but keeps the last registry snapshot, so a
normal build cannot leave the page behind a version bump. Run
`releases:sync` when you want fresh registry versions.

## Status meanings

| Status | Meaning |
| --- | --- |
| `current` | The registry version matches the local version. |
| `ahead` | The registry has a newer version than this checkout. |
| `behind` | The registry has an older version than this checkout. |
| `unknown` | The registry did not answer and no cached version exists. |

The page labels a cached registry snapshot as cached instead of claiming a live
check. Run `python scripts/check_published.py` before bumping the next version:
it compares the live version with the checkout and exits non-zero when a
registry is missing, mismatched, or unreachable. After a version bump, it fails
until every registry serves the new version.

## Release flow

The tag lane is [`.github/workflows/publish.yml`](https://github.com/dhaupin/mycelium/blob/main/.github/workflows/publish.yml).
The version surfaces, Trusted Publishers, and dry-run steps are in
[Publishing](/mycelium/publishing).
