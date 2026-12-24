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

The generator writes two files: `web/src/data/releases.json` holds the full
release history, and `web/src/data/releases_ui.json` holds the page-facing
subset (local version, registry snapshot, and the first six notes per release).
The site pages import the UI file so the full changelog does not ship in the
JavaScript bundle. `tests/test_releases.py` checks that both files still match
the changelog and the local version.

## Refresh

```bash
npm run releases:sync     # fetch registries and rewrite the JSON
npm run releases:check    # fail if the changelog or local version drifted
```

`npm run build` also runs the generator in offline mode first. That re-reads
`CHANGELOG.md` and the local version, but keeps the last registry snapshot, so a
normal build cannot leave the page behind a version bump. Run
`releases:sync` when you want fresh registry versions.

An offline build keeps the previous `registry_checked_at` stamp. A live sync
keeps it when the registry facts are unchanged, so regenerating an unchanged
tree produces no diff; there is no run-time `generated_at` field.
`releases:check` compares the changelog and local-version fields offline and
does not perform a live registry check.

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
