# T215 - Coreforge 1.8.1 and publish-lane readiness

Date: 2026-12-16
Branch: `freebuff/coreforge-181-publish-lane`
Upstream: coreforge `v1.8.1`

> **Update 2026-12-16:** the lane changed again after this report. PR #124 makes
> `release` wait for all four publisher jobs and flattens the npm tarball name
> in `verify`; PR #126 reads the crates.io index with a User-Agent and makes the
> version census compare all five version surfaces. The details below describe
> the T215 revision; see `docs/PUBLISHING.md`.

## Why

Coreforge 1.8.1 fixes the first real release cut: release assets are found
without a fixed glob, an orphaned draft release is promoted and a new release
is asserted published, the GitHub release ladder polls for its object, and
`mode: verify-only` derives the version from the tree.

The site also still had four publish-lane blockers: `release.yml` was armed on
`v*` tags and verified artifacts it no longer built; `publish.yml` still used
the old `ship/*.tgz` lookup, left drafts unpublished, and attached only the npm
tarball; the PyPI and crates proof steps called `npx --no-install coreforge`
without installing Coreforge; and the native wheel job uploaded no artifact.

## Change

- `package.json`, `package-lock.json`, and `.coreforge/stamp.json` carry
  coreforge `1.8.1`. `npm ci` installs the same version; `package-lock.json`
  is refreshed by the update too.
- `coreforge update` moved the stamp from 1.7.0 to 1.8.1, added five shell docs
  pages, reported conflicts in `publish.yml`, `docs/_layouts/default.html`,
  `docs/assets/docs-theme.css`, and `docs/theme.md`, and reported site-owned
  changes in `site.config.js`, `web/src/pages/routes.jsx`, and
  `web/src/themes/default.css`.
- Resolved the conflicts without overwriting site shape:
  - `docs/_layouts/default.html` receives the 1.8.1 active-nav guard (the root
    row no longer lights on every page) and keeps the site's "Back to" sidebar
    section.
  - `docs/theme.md` keeps the site's four-scheme content; the template's
    five-scheme wording does not match this pack.
  - `docs/assets/docs-theme.css` stays the sync-generated four-scheme asset.
  - The five added shell docs (`connectors.md`, `how.md`, `release-lanes.md`,
    `what.md`, `why.md`) are omitted. `connectors.md` collides with the
    product `/connectors` permalink, and the pages describe the shell CLI as
    `mycelium` rather than this repo's site-rig contract.
  - `.coreforge/updates/` conflict copies are removed; `coreforge doctor` has
    no update warning.
- `.github/workflows/release.yml` loses its `push: tags: ["v*"]` trigger. It is
  now a manual workflow only.
- `.github/workflows/publish.yml` ports the 1.8.1 release-job fixes:
  - `gh release view` promotes a draft with `gh release edit --draft=false`,
    and a newly created release must report `isDraft=false`.
  - the attach step uses `find` over `$RUNNER_TEMP/ship` and attaches every
    published artifact instead of one hard-coded `*.tgz`.
  - `release` waits for the npm publisher at this revision; PR #124 later makes
    it wait for all four publisher jobs.
  - `publish-pypi-native` now needs `publish` and uploads each built wheel as an
    artifact.
- `publish-pypi` and `publish-crates` set up Node 22 and run
  `npm ci --ignore-scripts` before `npx --no-install coreforge verify-release`,
  so the served-bytes proof has the pinned verifier installed.
- `verify` uses `npm ci` for the same lockfile.
- Current-state docs name coreforge 1.8.1 and the updated release behavior:
  `README.md`, `DEPLOY.md`, `HUMANS.md`, `AGENTS.md`, `docs/PUBLISHING.md`,
  `labs/README.md`, `labs/PRD_INDEX.md`, `labs/COREFORGE_MIGRATION.md`,
  `labs/DECISIONS.md`, and `labs/TASKS.md`.

No tag was created and no registry or GitHub release was published.

## Verification

```text
coreforge sync --check
sync:check: PASS (all derived surfaces current)

node node_modules/coreforge/lib/gates/check-release-lane.cjs --root "$PWD"
RELEASE LANE: PASS (1 lanes: publish packs, release attaches, verify judges both ladders)

coreforge doctor
coreforge check: 31 gate(s) ran, 9 skipped (tier 3 behind --all)
doctor: 0 fail(s) - PASS

coreforge check --all
BIRTH-GATE: PASS (6 workflow(s) parsed, 4 checks clean)
coreforge check: 38 gate(s) ran, 2 skipped

python scripts/check_docs.py
checked 227 markdown files; local links: 0 missing; release-version drift: 0

python scripts/check_release.py
release versions agree: 0.3.0

python -m pytest -q tests/test_release.py tests/test_verify_release.py \
  tests/test_web_contract.py tests/test_web_marketing.py
38 passed

PATH="$PWD/.venv/bin:$PATH" npm run build
[prerender] Done. 27/27 pages rendered.
[prestruct] audit: 0 failures, 0 warning(s) - clean

git diff --check
clean
```

`coreforge update --check` still lists the five omitted shell docs as `added`
(same omission policy as T175/T176); it no longer reports conflicts or site
file drift as work the tree must take.
