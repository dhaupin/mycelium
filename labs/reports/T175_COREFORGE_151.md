# T175 - Coreforge 1.5.1 site and docs update

Date: 2026-12-14
Branch: `db/wal-integrity`
Upstream: coreforge `v1.5.1` (tag object `a467ef0`, commit `71e2b32`)

## Why

Coreforge 1.5.0 shipped a parity gate that read `web/src/themes/default.css`.
That file is the shell's own pack source; an adopter carries the generated
scheme blocks in `web/src/themes/active.css`. Every 1.5.0 adopter therefore
failed `coreforge doctor` with a missing light half, without touching a
stylesheet. Coreforge 1.5.1 reads `active.css`, then `default.css`, then the
pre-R8 `styles.css`.

## Change

- `package.json`, `package-lock.json`, and `.coreforge/stamp.json` carry
  coreforge `1.5.1`.
- Current-state docs name 1.5.1: `README.md`, `HUMANS.md`, `DEPLOY.md`,
  `AGENTS.md`, `labs/PRD_INDEX.md`, `labs/COREFORGE_MIGRATION.md`,
  `labs/DECISIONS.md`, and `labs/README.md`.
- `docs/cli.md` and `docs/theme.md` remain omitted. They document coreforge,
  and `docs/cli.md` collides with the product `docs/CLI.md` at permalink `cli`.
- No shell-owned template file changed between 1.5.0 and 1.5.1. `coreforge
  update` reported only the two omitted docs as `added` and site-owned files as
  `siteChanged`; neither was taken. `coreforge update --check` will keep
  naming those two docs until the upstream shell namespaces its own CLI page.

## Verification

```text
npm run sync:check
sync:check: PASS (all derived surfaces current)

npm run doctor
THEME-PARITY: PASS (4 schemes, both halves, accent trio set)
coreforge check: 26 gate(s) ran, 10 skipped
doctor: 0 fail(s) - PASS

npm run build
[prerender] Done. 27/27 pages rendered.
[prestruct] audit: 0 failures, 0 warning(s) - clean
HEAD: PASS (28 baked page(s))
SHIPPED: PASS (poststruct audited the baked tree)
```

The Jekyll docs build (`npm run docs`) was not run in this sandbox because
`bundle` is not installed. The docs frontmatter, links, style, theme, and URL
gates all pass through `coreforge doctor`; the deploy lane owns the Jekyll
build.
