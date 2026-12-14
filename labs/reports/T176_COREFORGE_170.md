# T176 - Coreforge 1.7.0 site and docs update

Date: 2026-12-14
Branch: `db/wal-integrity`
Upstream: coreforge `v1.7.0` (tag object `225e2e5`, commit `61724e0`);
1.6.0 is tag object `c07aaa7`, commit `04c1d0c`

## Why

The 1.5.1 tree was one patch behind the shell. Coreforge 1.6.0 added the
migration pieces an adopted tree needs: `check-lock`, a lock refresh when
`update` moves a pin, `--write-needs`, and the freestruct 1.6.0 / poststruct
1.6.0 engine pins. Coreforge 1.7.0 moved the shell's own CLI reference from
`docs/cli.md` to `docs/shell-cli.md`, so it no longer competes with a site's
product CLI page at `cli/`.

## Change

- `package.json`, `package-lock.json`, and `.coreforge/stamp.json` carry
  coreforge `1.7.0`.
- `poststruct` moves from `1.5.0` to exact `1.6.0`.
- `.github/workflows/docs-deploy.yml` moves the docs lane to freestruct
  `1.6.0` (`b8abfbd`).
- `docs/shell-cli.md` and `docs/theme.md` are adopted. The product `/cli/`
  page is unchanged; a new Site rig nav section links the shell CLI at
  `/shell-cli/` and the theme reference at `/theme/`.
- `docs/theme.md` drops the shell's `version: 0.3.0` frontmatter line. The
  repo's docs gate treats a current release literal as drift.
- `.gitignore` ignores `.coreforge/updates/`, so a conflict marker cannot
  become a commit.
- Current-state docs name 1.7.0: `README.md`, `HUMANS.md`, `DEPLOY.md`,
  `AGENTS.md`, `labs/PRD_INDEX.md`, `labs/COREFORGE_MIGRATION.md`,
  `labs/DECISIONS.md`, and `labs/README.md`.

`site.config.js` stays site-owned. This tree is already ESM (`"type":
"module"`), so the 1.7.0 module-shape check needs no conversion.

## Update conflicts

`coreforge update` reported conflicts on `.github/workflows/docs-deploy.yml`
and `.github/workflows/test.yml`.

- `docs-deploy.yml` differed only by the freestruct pin, so the 1.6.0 SHA and
  version were merged.
- `test.yml` is this repo's product CI, not the generic stamped battery. The
  shell's only change was a poststruct pin in a step this tree does not carry,
  so the site file was kept.
- The conflict copies were removed and `.coreforge/updates/` is ignored.

After the two shell docs were adopted, `coreforge update --check` reports
`1.7.0 -> 1.7.0` and `up to date`.

CI caught one issue the first local docs check missed because the shell docs
were still untracked: `docs/theme.md` carried `version: 0.3.0`, and
`scripts/check_docs.py` rejects a current release literal. The line was
removed; the committed tree checks 173 Markdown files with 0 drift.

## Verification

```text
npm run update:check
coreforge update: 1.7.0 -> 1.7.0
up to date

npm run sync:check
sync:check: PASS (all derived surfaces current)

npm run check
LOCK: PASS (10 pin(s) agree with their lock)
FRONTMATTER: PASS (48 pages)
DOCS LINKS: PASS (48 files)
coreforge check: 27 gate(s) ran, 10 skipped (tier 3 behind --all)

npm run doctor
doctor: 0 fail(s) - PASS

npm run build
[prerender] Done. 27/27 pages rendered.
[prestruct] audit: 0 failures, 0 warning(s) - clean
HEAD: PASS (28 baked page(s))
SHIPPED: PASS (poststruct audited the baked tree)

python -m pytest -q
979 passed, 23 skipped

node --test tests/*.test.mjs
247 pass

python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py
27 tests OK
```

The Jekyll docs build was also run locally after installing Ruby 3.3.14 and
Bundler 2.6.7:

```text
BUNDLE_PATH=$HOME/.bundle/mycelium-docs npm run docs
Destination: /workspace/project/mycelium/docs/_site
done in 0.793 seconds
```

The built tree contains `docs/_site/shell-cli/index.html` and
`docs/_site/theme/index.html`, and the docs nav links both. The build prints
one existing Liquid warning in `docs/SOAK.md` line 188
(`{{ matrix.segment - 1 }}`); it renders as literal text and is unrelated to
this update.
