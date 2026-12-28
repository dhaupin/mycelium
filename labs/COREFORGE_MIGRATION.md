# Coreforge migration plan

**Status:** complete 2026-12-13; the production Pages cutover is live. The
tree is now on coreforge 1.11.0 and builds 29 routes (see [DEPLOY.md](../DEPLOY.md)).
**Owner:** main thread
**Branch:** `staging` / `main`
**Upstream at migration:** coreforge `v1.9.0`

ADR-36 kept the Python static site because coreforge had no safe adopter build.
The migration replaced `web/dist/` generation with the coreforge React shell
and Jekyll docs rig; ADR-56 records the change. The current handoff is
[labs/TASKS.md](TASKS.md); the full original checklist and evidence are kept
verbatim in [TASKS_ARCHIVE.txt](TASKS_ARCHIVE.txt).

## Target shape

```text
site.config.js            one identity file
web/src/                  React pages, shell components, theme
web/public/               source assets, data, headers, routes, redirects
web/functions/            Cloudflare Pages Functions, unchanged
web/dist/                 build output only; not committed
docs/                     Jekyll source for docs.creadev.org/mycelium
experiments/              generators, benchmarks, legacy builder only
```

## Invariants

- The package is the product. `import mycelium` must not pull site code.
- `web/functions/` keeps its `/api/lanes/*` contract and KV binding.
- One canonical host: `https://mycelium.creadev.org`; direct Pages origin
  `https://mycelium-pub.pages.dev` stays a fallback with no host redirect.
- `web/dist/` is never hand-edited and is not committed after cutover.
- Cloudflare Pages builds with Node only from `web`. The local and CI root
  `npm run build` also runs a Python 3 release-ledger prebuild. No numpy or Rust
  is required at deploy time.
- Docs live at `https://docs.creadev.org/mycelium`.
- Every route keeps a 70-165 character description, one h1, canonical, OG,
  Twitter, and JSON-LD.
- A migration step is done only when its evidence is committed and its gate
  passes.

## What shipped

- **Scaffold:** adopted coreforge `v1.4.1` in `/workspace/project/coreforge-adopt`
  (do not run `create` in the repo root); nested `type: commonjs` manifests keep
  `integrations/vant`, `shared`, and `experiments/conformance` CJS-safe;
  Node 246/246 and `npm pack` stayed green; the multi-registry `publish.yml`
  stayed Mycelium-owned and `release.yml` remains the manual artifact lane.
- **Assets and data:** browser code moved to `web/public/js`; site data to
  `web/public/data`; geometry payloads to `web/public/data/geometry`;
  `host-policy.json`, `og-image.png`, `_routes.json`, `_headers`, `_redirects`,
  and `task-manifest.json` added. `experiments/build_web.py` stays a legacy
  builder, not a release path.
- **Build and deploy:** Pages root `web`, build `npm run build`, output `dist`,
  Node 22; `coreforge sync --check`, `coreforge doctor`, docs deploy workflow,
  `web/functions` `/api/lanes/*`, and `_routes.json` keep Functions on `/api/*`.
- **Shell and routes:** theme pack with light half and four schemes, icon and
  favicon ladder, web manifest, and OG image; base content styles stay in
  `web/src/content.css`, site rules in `web/src/pages.css` (loaded after the
  shell; PR #134 moved geometry viewer and field-row rules there), and shell
  rules in `web/src/styles.css`; use shell form classes, icons, and tooltip
  rules, not native `title=` on interactive elements; one h1 per page. Stay
  under the performance budget (200 KB JS gzip / 30 KB CSS gzip), and lazy-load
  large data and geometry. At cutover the site built 27 routes (`0f12f8d`); the
  current site builds 29, including `/pools`.
- **Technical pages:** `d4-store` report data generated as JSON (keep tables in
  data, not copied into JSX); `lanes`, `succession`, `scale`, `findings`,
  `research`, `community`, `lab`, and `bench` ported; browser jobs stay opt-in
  and local-only with no upload path and workers tied to unmount and tab hide;
  the community reader fails closed. Geometry payloads are authored by
  `experiments/build_web.py` and guarded by `tests/test_public_geometry.py`;
  fetch large payloads on demand and keep Penrose out of the initial bundle.
- **Docs:** all 42 pages at migration gained `permalink`, `layout`, `title`, and
  `description` (keep frontmatter on new pages); links stay
  `/mycelium/<permalink>` or GitHub URLs; `docs/_data/nav.yml` uses seven groups
  and `docs/index.md` is the landing index; DOCS STYLE clean; Pagefind and HTTPS
  verified at `docs.creadev.org/mycelium`.
- **Compatibility and security:** legacy `.html` 301s plus `/index.html` and
  `/og.png` redirects; canonical and trailing-slash checks; CSP/HSTS/nosniff/
  referrer/permissions kept with `worker-src 'self'` and the Cloudflare
  Insights/data `connect-src` origins, plus `Cross-Origin-Resource-Policy:
  cross-origin` for `/data/*` and `/api/*`; edge preview smoke covers KV and
  kill-switch; keep the previous release tag and Cloudflare deployment for
  rollback.
- **Tests and docs:** built `tests/test_web_contract.py`; bench, community, and
  page tests read source or the built tree; `npm pack` stayed at 16 files (site
  files must not enter the npm package); root docs and `docs/HOSTS.md`,
  `BROWSER_COMPUTE.md`, `COMMUNITY.md`,
  `PROMOTION.md`, `SUBAGENTS.md` updated; ADR-56 added; `CHANGELOG.md` and
  `labs/TASKS.md` entries added.
- **Cutover:** PR #70 merged as `0f12f8d` on `staging` and fast-forwarded to
  `main`; docs deploy green; production Pages build green (root `web`, command
  `npm run build`, output `dist`, Node 22) with 27/27 routes, 25 legacy
  redirects, 27 canonical sitemap URLs, robots.txt, headers present, and the
  production receipt smoke passing; `web/dist` removed from git and ignored.

## Decisions recorded during migration

1. Suite launcher: the full 20-app Creadev suite launcher (T158).
2. Theme: the default pack, light mode, and the `bestiary` scheme.
3. Generated public assets are committed and guarded by drift checks.
4. `experiments/build_web.py` stays as the legacy builder; it is not a release
   path.
5. `/og.png` redirects to `/og-image.png` with a 301.
6. Docs navigation uses the seven groups in `docs/_data/nav.yml`; historical
   `labs/reports` stay out of the public docs.
7. Terms and privacy use the real site copy from T155.

## Evidence

- Cutover build: `npm run build` rendered 27/27 routes; `npm run doctor`
  reported 26 gates, 0 fails; `npm run sync:check` clean.
- Baked contract: `tests/test_web_contract.py` passed 38 checks against
  `web/dist` (head, canonical, JSON-LD, sitemap, robots, headers, redirects,
  task manifest, host policy, OG card, internal links).
- Full suites at cutover: Python 890 passed, 23 skipped; Node 247 passed.
  Current suite counts live in [TASKS.md](TASKS.md).
- Local Pages runtime: `npm run smoke:edge` passed static `/`, `/lanes`,
  validate GET/POST, cooldown, 415, 413, receipts without KV, and kill-switch
  paths.
- Docs lane: all 46 pages at cutover passed frontmatter, links, and style gates;
  `scripts/check_docs.py` reported 0 missing local links. Jekyll is not in the
  sandbox, so the first real docs build is the `docs-deploy` workflow.
- Geometry preview: D4 and a duoprism variant rendered through `Geometry4D`;
  Penrose rendered 4,293 rhombi; geometry JSON is fetched on demand.
- Production cutover (2026-12-13): `mycelium-pub` green; 27/27 routes, 25
  legacy redirects, 27 canonical URLs; docs deploy green and `/format`,
  `/filters`, `/db` return 200.
