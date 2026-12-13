# Coreforge migration plan

**Status:** route parity complete; cutover pending
**Owner:** main thread
**Branch:** `migration/coreforge`
**Upstream:** coreforge `v1.4.1` (the install lane); [PR #173](https://github.com/dhaupin/coreforge/pull/173) remains open, but its adopter-build fixes shipped in 1.4.1

This is the working checklist for replacing the Python-generated
`web/dist/` site with the coreforge React shell and Jekyll docs rig. It records
the steps that are easy to lose across sessions; `labs/TASKS.md` carries the
current handoff and `labs/DECISIONS.md` will carry the superseding ADR.

## Why

ADR-36 kept the Python static site because coreforge had no safe adopter build.
That changed: coreforge 1.4.x has the shell, prerender, docs lane, and gates,
and #173 fixes the two adopter blockers found while stamping a fresh site.

Target shape:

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
- Cloudflare Pages must build with Node only. No Python or numpy at deploy time.
- Docs live at `https://docs.creadev.org/mycelium`.
- Every route keeps a 70-165 character description, one h1, canonical, OG,
  Twitter, and JSON-LD.
- A migration step is done only when its evidence is committed and its gate
  passes.

## Workstreams

### 0. Upstream and scaffold

- [x] coreforge `v1.4.1` is published; the adopter-build fixes are in the
  release even though PR #173 is still open.
- [x] Pin `coreforge@1.4.1` in the root `package.json` and lockfile.
- [x] Scaffold in `/workspace/project/coreforge-adopt` with
  `npx coreforge@1.4.1 create`; `npm run build` and `npm run doctor` both
  pass (26 gates, 0 fails). Do not run `create` in the repo root.
- [x] Copy the shell (`site.config.js`, `web/src`, `web/index.html`,
  `web/head.html`, `web/ssr.config.js`, `web/vite.config.js`, `web/package*`),
  the docs layout/include/assets, and adopt `.coreforge/stamp.json` with
  `coreforge update --adopt`. The Mycelium root package,
  `web/functions`, and `docs/*.md` are preserved.
- [ ] Copy the selected workflows (`test.yml`/`docs-deploy.yml`/staging sync)
  and replace the site-owned header/redirects contract after route parity.
- [x] Keep the root package CJS-safe while `site.config.js` is ESM: nested
  `type: commonjs` manifests cover `integrations/vant`, `shared`, and
  `experiments/conformance`; Node 246/246 and `npm pack` stay green.
- [ ] Do not copy coreforge's `publish.yml`; Mycelium keeps `release.yml`.

### 1. Source assets and test decoupling

- [x] Move source browser code out of `web/dist/js`:
  `lane-codec.mjs`, `lane-lab-worker.mjs`, `bench-core.mjs`,
  `bench-worker.mjs`, `community-reader.mjs`, and the generated
  `codec-core.js`.
- [x] Update Node tests, Python tests, `experiments/browser_verify.mjs`,
  `experiments/conformance/browser_probe.mjs`, and
  `experiments/bench_example.mjs`.
- [x] Keep the legacy Python builder working until cutover, or mark it legacy
  and remove it with the old output. `experiments/build_web.py` now copies
  `web/public/js` into `web/dist/js`; `tests/test_public_js.py` guards the
  transitional copy.
- [x] Move site data to `web/public/data` (community snapshot, lane reports,
  bench example, s2 baselines).
- [x] Add `web/public/host-policy.json`, `og-image.png`, and `_routes.json`.
- [x] Add `web/public/_headers` and `web/public/_redirects`; the legacy
  builder now copies the public contract files into `web/dist`.
- [x] Add `web/public/task-manifest.json` and transitional tests for generated
  public assets.
- [x] Extract the geometry payloads to `web/public/data/geometry`
  (`penrose`, `d4`, `600cell`, `24cell`, `compare120`, and three duoprisms).
  The standalone viewers and the JSON share `penrose_data`/`viewer_data`.

### 2. Build and deploy

- [x] Add `web/package.json`, `web/package-lock.json`, Vite config, and the
  Node-only build; `npm run build` renders the 4 scaffold routes.
- [ ] Cloudflare Pages: root `web`, build `npm run build`, output `dist`,
  Node 22, Functions auto-detected.
- [ ] Confirm `web/functions` still serves `/api/lanes/*` and `_routes.json`
  limits Functions to `/api/*`.
- [ ] Remove `web-drift`; add a site workflow that runs `coreforge sync --check`,
  builds `web/dist`, runs poststruct, and runs `coreforge check`.
- [ ] Keep `python`, `node`, `npm-pack`, `rust`, native, and release jobs.
- [ ] Add docs deploy workflow; GitHub Pages source is GitHub Actions.

### 3. Shell, theme, and routes

- [x] `site.config.js`: name, tagline, description, canonical URL, repo,
  package links, docs host/baseurl/url, dark default, custom theme pack.
- [x] Add a `mycelium` theme pack and light half; keep four schemes so
  `check-theme-parity` passes.
- [x] Add icon, favicon ladder, web manifest, and `og-image.png`.
- [x] Port the home route with the shell primitives, the measured lane table,
  and the Python/Node promise copy.
- [x] Port the install, hobbyist, developer, and agent routes.
- [x] Port the succession, scale, releases, lanes, findings, d4-store, community, lab, and bench routes.
- [x] Port the remaining 10 routes: research and the nine geometry pages.
  The full set is home, install, hobbyist, developer, agent, findings,
  d4-store, lanes, succession, community, lab, bench, scale, releases,
  penrose, duoprism, three duoprism variants, 600cell, 24cell, d4,
  compare120, terms, privacy, kit, plus 404.
- [x] Move global page CSS into tokenized `pages.css`/`content.css`; no raw
  spacing, font-size, radius, line-height, or transition values in those files.
- [x] Use shell form classes, icons, and tooltip rules. Remove native `title=`
  from interactive elements.
- [x] Keep one h1 per page and preserve the current descriptions where possible.

### 4. Technical pages and data

- [x] Port `d4-store` (680-line builder) by extracting its report data into a
  generated JSON module, not by copying tables into JSX.
- [x] Port `lanes`, `succession`, `scale`, `findings`, and `research` copy.
- [x] Port `community` with the same fail-closed reader and stale/tamper tests.
- [x] Port `lab` and `bench` workers; terminate workers on unmount and tab hide.
- [x] Keep browser jobs opt-in and local-only; no upload path.
- [x] Stay under the coreforge performance budget (200 KB JS gzip, 30 KB CSS
  gzip); lazy-load large data and geometry.

### 5. Geometry

- [x] Extract Penrose, duoprism, D4, 600-cell, 24-cell, and compare120 data
  into committed JSON.
- [x] Build one React canvas viewer for polytopes and one for Penrose.
- [x] Fetch large geometry JSON on demand; do not put Penrose in the initial
  bundle.
- [x] Keep the Python geometry generators as the authoring tool and drift-check
  their JSON output.

### 6. Docs

- [x] Add frontmatter to all 42 docs pages: `permalink`, `layout`, `title`,
  `description`; descriptions 70-165 characters.
- [x] Convert all 80 relative docs links to `/mycelium/<permalink>`; convert
  links outside `docs/` to GitHub URLs.
- [x] Add `docs/_data/nav.yml`, `docs/index.md`, and a five-group structure.
- [x] Fix the 15 em/en dashes; `DOCS STYLE` passes with no fence, heading, or
  whitespace findings.
- [ ] Add `docs/CNAME` with `docs.creadev.org`.
- [x] Update `scripts/check_docs.py` for the docs baseurl.
- [ ] Verify Pagefind search under `/mycelium`.
- [ ] Configure DNS `docs` -> `dhaupin.github.io`, Pages custom domain, HTTPS.

### 7. Compatibility and security

- [ ] Add legacy `.html` 301s for every old route.
- [ ] Redirect `/index.html` and `/og.png` to the new paths.
- [ ] Confirm canonical and trailing-slash behavior for every route.
- [ ] `_headers`: keep CSP/HSTS/nosniff/referrer/permissions; add
  `Cross-Origin-Resource-Policy: cross-origin` for `/data/*` and `/api/*`
  so coreforge's global same-origin CORP cannot break CORS.
- [ ] Keep `worker-src 'self'` and the `connect-src` origins the data and
  Cloudflare Insights need.
- [ ] Run the edge preview smoke after building, including KV and kill-switch
  paths.

### 8. Tests and docs

- [ ] Rewrite `tests/test_web_contract.py` for built coreforge output and
  subdirectory routes.
- [ ] Rewrite bench/community/page tests against `web/public` source or a
  built `web/dist` in the site job.
- [ ] Update `tests/test_codec_shared.py` and `tests/test_conformance.py` paths.
- [ ] Keep `npm pack` at 11 files; site files must not enter the package.
- [ ] Update `AGENTS.md`, `DEPLOY.md`, `README.md`, `HUMANS.md`,
  `labs/PRD_REPO.md`, `labs/EXPERIMENTS.md`, `docs/HOSTS.md`,
  `docs/BROWSER_COMPUTE.md`, `docs/COMMUNITY.md`, `docs/PROMOTION.md`,
  `docs/FINDINGS.md`, `docs/SUBAGENTS.md`, and `web/README.md`.
- [ ] Add an ADR superseding ADR-36.
- [ ] Add `CHANGELOG.md` and `labs/TASKS.md` entries.

### 9. Cutover and rollback

- [ ] Build a preview deployment and compare every route, canonical, sitemap,
  robots, headers, Functions response, and 404.
- [ ] Verify docs at `docs.creadev.org/mycelium`, including search and CNAME.
- [ ] Remove `web/dist` from git; update `.gitignore`.
- [ ] Keep the previous release tag and Cloudflare deployment for rollback.
- [ ] Cut over `main`; smoke production; record the result.

## Open decisions

1. Suite launcher: empty `apps` list, or a small Creadev set.
2. Custom theme pack name and whether dark is the default (recommended: dark).
3. Commit generated public assets or generate them in CI (recommended: commit
   plus drift check).
4. Keep `experiments/build_web.py` as legacy, or delete after cutover.
5. `og.png` compatibility redirect versus renaming all social metadata.
6. Docs nav grouping and whether historical `labs/reports` become public docs.
7. Terms and privacy copy for the coreforge profile.

## Evidence

- coreforge 1.4.1 scaffold: `/workspace/project/coreforge-adopt` stamps 79
  files, `npm run build` renders 4/4 routes, and `npm run doctor` reports
  26 gates, 0 fails. The install lane fixes are in the release; PR #173 is
  still open upstream.
- All 27 routes build: `npm run build` renders 27/27; `npm run check` reports
  26 gates, 0 fails. The community reader was exercised in a local preview (25
  records, verified public snapshot). The lab worker ran one sweep (56 lanes,
  19 frontier, 349 ms) and the bench worker ran a 1k build (27 ms, 49 B/code,
  65 MiB estimate). The shared 4D viewer rendered D4 and a duoprism variant in
  the preview; Penrose rendered 4,293 rhombi. Geometry JSON is fetched on
  demand, so Penrose stays out of the initial bundle.
- Docs lane: `site.config.js` enables docs. All 43 pages (42 guides plus the
  index) pass `FRONTMATTER`, `DOCS LINKS`, and `DOCS STYLE`; `scripts/check_docs.py`
  reports 0 missing local links. Jekyll is not installed in this sandbox, so the
  first real docs build is the `docs-deploy` workflow.
- Shell integration: `npm run build` passes (4/4 scaffold routes);
  `npm run doctor` reports 21 gates run, 15 skipped, 0 fails. The docs lane
  is disabled in `site.config.js` until its frontmatter migration; the old
  `web/dist` is restored for the legacy contract tests.
- Current site audit: `check-head` passes; `check-shipped` has 5 prose warnings.
- Docs audit before migration: 42 pages without frontmatter, 80 relative links,
  15 em/en dashes. After migration: 43 pages, 0 broken links, 0 style findings.
- Source-asset audit: 6 Node tests and 4 Python tests reference `web/dist`.
