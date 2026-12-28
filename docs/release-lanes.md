---
permalink: release-lanes/
layout: default
title: Publish and release, two lanes
description: publish.yml publishes to the registries and mirrors what it shipped; the mirror can be re-run without touching the publish chain.
nav_order: 7
version: 0.5.1
---

# Publish and release, two lanes

Two roles and a verify job, no overlap, in one file. A tree that declares a publisher gets one `publish.yml`, and it chains them with `needs:`: `publish` is the only job that publishes to a registry, `release` runs after it and owns everything on the GitHub side - the release object, the assets, the notes, and any other linkage a tree wants after a cut - and `verify` proves both halves. The mirror never publishes.

The split exists because the two halves fail differently. A publish is irreversible - once a tarball is on the registry, it is there - so it gets the hard gates: OIDC only, the tag must equal the packaged version, the version must not already be served, and the contents are inspected before anything is minted. A mirror is repeatable: attach assets, rewrite notes, re-fire a downstream job. A failed mirror should never touch a registry, and a re-run mirror must never risk a second publish.

## `publish`: the cut

- Triggered by the tag. The gate refuses a tag that disagrees with the packaged version, and refuses `0.x` only when the tree declares `release.refuseZero` - off by default, because most projects start at `0.x` and the old refusal was a family policy rather than a safety property. Every publisher is idempotent: a version the registry already serves is skipped, not republished.
- Two properties a stamped site does not need and a real release lane cannot do without are declared, not hand-edited: `release.tagTrigger` arms the lane on `v*` tags and serializes cuts per ref (`concurrency`, never cancelled - a cut that dies halfway leaves a tag with no release object), and `release.environments` binds every publisher job to a GitHub environment (the dry-run leg rides the unprotected `dry-run` environment, so an approval rule cannot block a run that publishes nothing). The gate is named for the registry by default, and a tree whose trusted publisher is registered under another name says so with a map - `{ crates: 'crates-io' }` - because a mismatched name does not fail the render, it fails the OIDC exchange at the first cut. Both are off by default; a stamp with no publisher is `private: true` and should stay light. `coreforge publish declare --tag-trigger --environments` sets them, and a lane carrying either one is still fully rendered.
- `npm pack --dry-run` runs before anything is minted. The battery proves the tree and `prepublishOnly` rides the publish, but neither shows the file list that is about to become immutable.
- Every probe separates served, new, and refused. On PyPI and crates.io the HTTP status is the signal: `200` means this version is already served (skip), `404` means it is new (publish), and anything else - `403`, `429`, a `5xx` - stops the job with the code. The npm probe reads `npm view`'s `E404` rather than its exit status for the same reason. A refusal read as "not served" is how a re-cut publishes over a version that is already there, and it is the same class of bug in both directions: crates.io refuses a client it does not recognise, so the crates probe and `verify-release` both name their client in a `User-Agent` and both treat a refusal as a refusal.
- Every artifact is uploaded under a stable name, so the mirror needs no registry poll.
- Its verify half is registry truth: the bytes the registry serves, compared against the registry's own published digest, plus completeness of the version's file set.

### What the verify leg demands of the package

`verify-release` installs the served tarball and probes it, so a few things are contracts, not suggestions:

- a `bin` must answer `--version` with the packaged version (the served bytes are installed and run, not just listed). A CLI that has no version output says so in `site.config.js` - `release.binProbe: false` renders `--no-bin-probe` into the verify step, and the skip is named, never silent. The knob exists because the lane is generated: adding the flag by hand is exactly what `publish declare --check` refuses. mycelium's published 0.3 cut is the case that taught it: its bin learned `--version` after the cut, so the ladder refused the old tarball by name instead of passing it.
- `--name` must be the package's own name for the PyPI ladder (`--pypi <dist-dir> --name <project>`), because PyPI's project name is not always the npm name.
- every value-taking flag refuses a flag as its value: `--pypi --name x` stops with `--pypi expects a value, got --name` instead of treating `--name` as a dist directory and reporting that it does not exist.

## `release`: the mirror

- It runs after `publish` in the same workflow (`needs: [publish]`), and a `workflow_dispatch` run reaches it too - which is how the notes get corrected after a cut.
- Downloads the artifacts publish uploaded, mints or updates the one GitHub release, attaches every asset, and extracts the notes from the changelog - an empty extraction refuses the cut.
- Its verify half is release truth: the release targets the tag's commit, its source tarball diffs clean against `git archive` of that commit, and each attached asset's digest matches what the registry serves.
- It never publishes. A mirror that publishes is a second publisher wearing the wrong name.

Re-running the mirror is the point of the split: `workflow_dispatch` re-runs the lane, the publish job skips a version the registry already serves, and the mirror re-attaches assets and rewrites notes - nothing in that run can mint a version. `release-notes` refuses an empty changelog section, not a wrong one, so a re-run after a changelog fix is the only way to land corrected notes.

The lane on disk must be the lane the installed renderer produces. `coreforge publish declare --check` compares them and names the first differing line, so a hand-edited lane - or one rendered by an older version of the tool - cannot sit in a tree that claims to be at this version. Run it in CI after a pin bump; `publish declare` without `--check` rewrites the lane.

## What the gate refuses

`check-release-lane` holds both roles:

- no two workflows may publish to the same registry (npm, pypi, crates.io, docker.io);
- no two workflows may mint the GitHub release;
- a workflow named `release.yml` may not publish at all - it names each registry to move.

The gate reads the lane as it ships: `publish`, `release` and `verify` in one `publish.yml`, chained with `needs:`, and a second file that duplicates any of those roles is refused.

The registry setup runbook is [Publishing](/mycelium/publishing/). The registry this lane publishes to is described in [connectors](/mycelium/publish-connectors/).
