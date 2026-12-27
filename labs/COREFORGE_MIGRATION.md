# Coreforge migration plan

**Status:** complete 2026-12-13; the production Pages cutover is live. The
tree is now on coreforge 1.10.4 and builds 28 routes (see [DEPLOY.md](../DEPLOY.md)).
**Owner:** main thread
**Branch:** `staging` / `main`
**Upstream at migration:** coreforge `v1.9.0`

This is the working checklist for replacing the Python-generated
`web/dist/` site with the coreforge React shell and Jekyll docs rig. It records
the steps that are easy to lose across sessions; `labs/TASKS.md` carries the
current handoff and `labs/DECISIONS.md` records the superseding ADR (ADR-56).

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
- Cloudflare Pages builds with Node only from `web`. The local and CI root
  `npm run build` also runs a Python 3 release-ledger prebuild. No numpy or Rust
  is required at deploy time.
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
- [x] Copy the selected workflows (`test.yml`/`docs-deploy.yml`/staging sync)
  and replace the site-owned header/redirects contract after route parity.
- [x] Keep the root package CJS-safe while `site.config.js` is ESM: nested
  `type: commonjs` manifests cover `integrations/vant`, `shared`, and
  `experiments/conformance`; Node 246/246 and `npm pack` stay green.
- [x] Mycelium keeps its own multi-registry `publish.yml`; `release.yml` remains the manual artifact-build lane.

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
  `web/public/js` into `web/dist/js`; the transitional `tests/test_public_js.py`
  guard was removed when the coreforge cutover landed.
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
- [x] Cloudflare Pages dashboard: root `web`, build `npm run build`, output
  `dist`, Node 22. The production cutover is recorded below.
- [x] Confirm `web/functions` still serves `/api/lanes/*` and `_routes.json`
  limits Functions to `/api/*`; the local Pages smoke covers the edge paths.
- [x] Remove `web-drift`; add a site workflow that runs `coreforge sync --check`,
  builds `web/dist`, runs `coreforge doctor`, and runs the built contract test.
- [x] Keep `python`, `node`, `npm-pack`, `rust`, native, and release jobs.
- [x] Add docs deploy workflow; GitHub Pages source is GitHub Actions.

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
  research, penrose, duoprism, three duoprism variants, 600cell, 24cell, d4,
  compare120, terms, privacy, kit, plus 404.
- [x] Keep base content styles in `web/src/content.css` and site page rules in
  the site-owned `web/src/pages.css`; `web/src/styles.css` is shell-owned.
  PR #134 moved the geometry viewer and field-row rules out of the shell
  stylesheet into `pages.css`, which loads after the shell.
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
- [x] Add `docs/_data/nav.yml`, `docs/index.md`, and a seven-group structure.
- [x] Fix the 15 em/en dashes; `DOCS STYLE` passes with no fence, heading, or
  whitespace findings.
- [x] Verified the docs path is inherited from the user-site custom domain;
  no per-repo `docs/CNAME` is needed for `/mycelium`. DNS is documented in
  `DEPLOY.md`.
- [x] Update `scripts/check_docs.py` for the docs baseurl.
- [x] Verify Pagefind search under `/mycelium` (cutover evidence).
- [x] Verify the docs custom domain and HTTPS at `docs.creadev.org/mycelium`;
  `DEPLOY.md` records the GitHub Pages settings.

### 7. Compatibility and security

- [x] Add legacy `.html` 301s for every old route.
- [x] Redirect `/index.html` and `/og.png` to the new paths.
- [x] Confirm canonical and trailing-slash behavior for every route in the
  built contract test.
- [x] `_headers`: keep CSP/HSTS/nosniff/referrer/permissions; add
  `Cross-Origin-Resource-Policy: cross-origin` for `/data/*` and `/api/*`
  so coreforge's global same-origin CORP cannot break CORS.
- [x] Keep `worker-src 'self'` and the `connect-src` origins the data and
  Cloudflare Insights need.
- [x] Run the edge preview smoke after building, including KV and kill-switch
  paths.

### 8. Tests and docs

- [x] Rewrite `tests/test_web_contract.py` for built coreforge output and
  subdirectory routes.
- [x] Rewrite bench/community/page tests against `web/public` source or a
  built `web/dist` in the site job.
- [x] Update `tests/test_codec_shared.py` and `tests/test_conformance.py` paths
  (already source-based).
- [x] Keep `npm pack` at 16 files; site files must not enter the package.
- [x] Update `AGENTS.md`, `DEPLOY.md`, `README.md`, `HUMANS.md`,
  `docs/HOSTS.md`, `docs/BROWSER_COMPUTE.md`, `docs/COMMUNITY.md`,
  `docs/PROMOTION.md`, and `docs/SUBAGENTS.md`. Historical findings keep
  their original `web/dist` references.
- [x] Add an ADR superseding ADR-36 (ADR-56).
- [x] Add `CHANGELOG.md` and `labs/TASKS.md` entries.

### 9. Cutover and rollback

- [x] Build a local preview and compare every route, canonical, sitemap,
  robots, headers, Functions response, and 404.
- [x] Verify docs at `docs.creadev.org/mycelium`, including search, after the
  first docs deployment.
- [x] Remove `web/dist` from git; update `.gitignore`.
- [x] Keep the previous release tag and Cloudflare deployment for rollback.
- [x] Cut over `main` through the PR; smoke production; record the result.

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

- Cutover build: `npm run build` renders 27/27 routes; `npm run doctor`
  reports 26 gates, 0 fails. `npm run sync:check` is clean.
- Baked contract: `tests/test_web_contract.py` passes 38 checks against
  `web/dist` (head, canonical, JSON-LD, sitemap, robots, headers, redirects,
  task manifest, host policy, OG card, internal links).
- Full suites at cutover: Python 890 passed, 23 skipped; Node 247 passed. The
  Python-only CI lane skips the built contract test; the `web` CI job builds
  first. Current suite counts live in `labs/TASKS.md`.
- Local Pages runtime: `npm run smoke:edge` passes static `/`, `/lanes`,
  validate GET/POST, cooldown, 415, 413, receipts without KV, and 413.
- Docs lane: `site.config.js` enables docs; all 46 pages at cutover passed
  frontmatter, links, and style gates; `scripts/check_docs.py` reports 0
  missing local links. Jekyll is not installed in this sandbox, so the first real docs build
  is the `docs-deploy` workflow.
- Geometry preview: D4 and a duoprism variant rendered through `Geometry4D`;
  Penrose rendered 4,293 rhombi. Geometry JSON is fetched on demand, so
  Penrose stays out of the initial bundle.
- Cutover status (2026-12-13): PR #70 is merged as `0f12f8d` on `staging` and
  fast-forwarded to `main`. The docs deploy is green; `https://docs.creadev.org/mycelium/`
  and the `/format`, `/filters`, and `/db` pages return 200.
- Production cutover (2026-12-13): the `mycelium-pub` Pages build is green with
  root `web`, command `npm run build`, output `dist`, and Node 22. The deployed
  site renders 27/27 routes; all extensionless routes return 200 after the
  trailing-slash redirect; 25 legacy redirects resolve; the sitemap has 27
  canonical URLs; robots.txt points at it; CSP/HSTS/X-Frame/Referrer headers
  are present; and the production receipt smoke passes.
