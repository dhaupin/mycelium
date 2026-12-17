# DEPLOY.md - deploy, Pages, and release runbook

The setup: a coreforge React and Jekyll static site built into `web/dist/`,
served by Cloudflare Pages from the `web` project root. Python and Node provide
the library and benchmarks; there is no production backend service.

Related: [HUMANS.md](./HUMANS.md) (human on-ramp and T36 bind-up),
[README.md](./README.md) (product), [AGENTS.md](./AGENTS.md) (agent
conventions), [labs/PRD.md](./labs/PRD.md) (intent), and
[CHANGELOG.md](./CHANGELOG.md) (release history).

## Vant runtime decision

A Vant install that needs WAL replay, process locking, payload filters, or a
live ANN index uses the Python sidecar. Node alone is not a full engine: it can
read and write single-file `MYCS3` snapshots and append `MYCD3` deltas, but it
has no WAL, process lock, or live ANN index, and portable shards stay read-only.

Requirements: Python 3.11+, `numpy`, the `mycelium` package, and a writable
path for the snapshot, `.wal`, and `.lock`.

```bash
python3 integrations/vant/srv/mycelium-sidecar/main.py \
  --path data/index.npz --dim 384 --index flat --port 8765
node integrations/vant/bin/mycelium-db.js doctor --url http://127.0.0.1:8765
```

`mycelium-db doctor` checks `/health` and exits non-zero with the start command
when the sidecar is missing, unreachable, or unhealthy. A Vant health check
should call it (or the connector's `connect()`) before serving a query, so a
missing sidecar fails closed instead of returning an empty result.

For guest access, `MYCELIUM_SIDECAR_TOKENS` accepts `{token, role}` records for
`read`, `write`, and `admin`. Mutating routes enforce the role; `/health`
reports `auth` and `role` but never the token.

Measured HTTP `POST /search`, 32 dimensions, `top_k=10`, 30 self-queries, flat
index, one local sidecar:

| rows | p50 ms | p95 ms |
| ---: | ---: | ---: |
| 1,000 | 0.803 | 0.919 |
| 10,000 | 1.814 | 1.948 |

The timing includes the HTTP round trip but not query embedding. Raw data:
`labs/reports/T71_NODE_PATH.json`; the decision record is
`labs/reports/T71_NODE_PATH.md`. The npm package does not start Python for you;
the installer or service manager runs the sidecar command.

## 1. Site build and deploy

The landing is a coreforge 1.8.1 React app. The source is `site.config.js`,
`web/src`, `web/public`, and `web/index.html`; `web/dist` is generated and is
not committed.

Build it locally:

```bash
npm ci
npm ci --prefix web
npm run lint:packs
npm run build
npm run content
npm run doctor
python -m http.server -d web/dist 8000
```

`npm run build` is the coreforge wrapper around `prestruct build`; it renders
all 27 routes plus the 404 page into `web/dist`. `npm run doctor` runs the site
doctor gates, including
the head, route-table, theme, token, contrast, a11y, form, performance, docs,
and language checks. `npm run content` adds the packstruct lint over
`/packs/public` and the poststruct audit over the baked tree with the site pack
and the prose pack armed. The Python contract test reads the built tree:

```bash
python -m pytest -q tests/test_web_contract.py
```

### Cloudflare Pages settings

| Setting | Value |
| --- | --- |
| Pages project | `mycelium-pub` (`mycelium-pub.pages.dev`) |
| Custom domain | `mycelium.creadev.org` (canonical) |
| Production branch | `main` |
| Preview branch | `staging` |
| Root directory | `web` |
| Build command | `npm run build` |
| Build output directory | `dist` |
| Framework preset | None |

Cloudflare Pages installs `web/package-lock.json` and runs the web package's
`prestruct build`. The build does not need Python, numpy, or the repository
root. `web/functions/` stays beside `web/dist/` so Pages keeps detecting the
`/api/lanes/*` Functions; Functions must not be copied into the static output.

Do not put `pages_build_output_dir` in `web/wrangler.jsonc`. The committed file
is for local preview only; leaving the output directory to the dashboard keeps
the production and preview settings editable.

### The static contract

The static contract files live in `web/public` (headers, redirects, routes,
and host policy) or are generated into `web/dist` by the build (`404.html`,
`robots.txt`, `sitemap.xml`):

| file | why it ships |
| --- | --- |
| `404.html` | Pages serves it for unknown paths instead of a soft 404 |
| `robots.txt` | points at the canonical sitemap |
| `sitemap.xml` | one `<loc>` per route, generated from the route table |
| `_headers` | CSP, HSTS, frame denial, nosniff, referrer, permissions, and CORS |
| `_routes.json` | limits Functions to `/api/*`, so static requests stay static |
| `_redirects` | maps every legacy `.html` route, `/index.html`, and `/og.png` |

Every route also carries the same document contract: `lang`, viewport, a skip
link to `id="main"`, one `h1`, an absolute canonical, a 70-165 character
description, Open Graph and Twitter tags, and JSON-LD. The social card is
`web/public/og-image.png`; `/og.png` redirects to it. The CI `web` job builds
the tree and runs `tests/test_web_contract.py` against the bytes that ship.

### Hosts and fallback

Both names serve the same built tree:

| Role | URL |
| --- | --- |
| Canonical | `https://mycelium.creadev.org` |
| Direct Cloudflare Pages origin | `https://mycelium-pub.pages.dev` |

The canonical name is what `rel="canonical"`, Open Graph, `robots.txt`, and
`sitemap.xml` publish. It is metadata, not a forced redirect. The direct origin
stays reachable and is documented for security-centric users who want a direct
Cloudflare path, and as a fallback if the custom domain is unavailable.

`web/public/host-policy.json` is the machine-readable policy; `docs/HOSTS.md`
explains it. `/data/*` is public and CORS-enabled for `GET`/`HEAD`/`OPTIONS`;
the CSP `connect-src` allows HTTPS origins. Portable shard manifests keep
relative filenames so a manifest works from either host. Do not add a host
redirect that would break the direct-origin fallback.

### Docs

The Jekyll docs build from `docs/` and deploy through
`.github/workflows/docs-deploy.yml`, a thin caller of the pinned
`dhaupin/freestruct` docs lane. The public path is
`https://docs.creadev.org/mycelium`.

The domain is the user-site custom domain; the mycelium docs are a project path
under it. Do not add a per-repository `docs/CNAME` unless the docs move to a
dedicated hostname, because a CNAME file would claim the domain for this project
instead of inheriting the user-site path. The DNS record is:

| Name | Type | Value | Proxy |
| --- | --- | --- | --- |
| `docs` | CNAME | `dhaupin.github.io` | optional; GitHub Pages must see the request |

GitHub Pages settings: Source **GitHub Actions**, custom domain
`docs.creadev.org`, enforce HTTPS after verification. The docs lane runs on
`docs/**`, `site.config.js`, and its own workflow, builds on `main`, `staging`,
and pull requests, and publishes only from `main`.

### Branch flow

- Work lands on `staging`.
- `main` is fast-forwarded to `staging`.
- Both are pushed; Pages serves `main`.
- `staging-ff-sync.yml` keeps `staging` a fast-forward mirror after a merge.
- No PR unless the user explicitly asks.
- `staging` is an integration mirror, not a second history.

## 2. Cloudflare Pages Functions (T35 edge lane)

Pages Functions run on the Workers runtime. They are useful for small,
stateless validation and API routes; they are not a Python/numpy batch runtime.

The split implemented in T35:

| lane | where | job |
| --- | --- | --- |
| edge API | Cloudflare Pages Function (`web/functions/api/lanes/validate.js`, JS) | validate a bounded data-only submission, cooldown, denylist, return a receipt |
| batch worker | `experiments/lane_worker.py` (CI/local) | run the fixed-corpus sweep and emit submission JSON |

Do not try to run the full E8/D4 sweep in a Pages Function. The edge lane should:

- accept bounded JSON only
- recompute the canonical `LaneSpec` hash in JS
- reject unknown schema fields or non-finite metrics
- never execute a submitted command
- return a deterministic receipt
- avoid secrets in the browser

The T35 route is `/api/lanes/validate` (GET readiness, POST bounded JSON). It is
picked up from `web/functions/` when Pages builds the project.
Local checks:

```bash
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5
python -m experiments.lane_submit --result labs/data/lane_worker_submission.json
node --test tests/lane_edge.test.mjs
npm run preview
```

The edge receipt is `measured`; reproduction stays in the Python batch validator.
T36 production deploy is live. The production receipt store returns
`status: "ready"` and `kv_bound: true`. The staging preview returns `degraded`
because this Pages project's UI does not expose a Preview binding; that is
accepted for a preview. The function is intentionally stateless except for the
abuse-control KV binding below.

### Free-tier abuse controls

The edge is deliberately cheap and bounded. The code does not run Python, does
not execute submitted commands, and does not read or write the database.

- **Body cap:** 64 KiB, checked before parse.
- **Content type:** JSON only.
- **Cooldown:** one POST per hashed client per 60 seconds.
- **Denylisting:** three failed validations in the window deny the client for
  10 minutes.
- **Privacy:** the IP is hashed; raw IPs are not stored.
- **No body storage:** only a receipt is returned.
- **Retry-After** is returned on 429/403.

Production is bound: `GET https://mycelium.creadev.org/api/lanes/receipts`
returns `status: "ready"` and `kv_bound: true`. The 60-second/10-minute TTLs
respect KV's minimum expiration. Without the binding, the limiter is
isolate-local and must not be treated as a production control.

Production bindings are managed in the Pages dashboard. The committed
`web/wrangler.jsonc` is kept for local preview only and deliberately omits
`pages_build_output_dir`, so Cloudflare does not treat it as deployment
configuration.

In the Pages project:

```text
Settings -> Bindings -> Add -> KV namespace
  environment:     production
  variable name:   MYCELIUM_LANE_EDGE_KV
  KV namespace:    MYCELIUM_LANE_EDGE_KV
```

The namespace label and the binding variable are both
`MYCELIUM_LANE_EDGE_KV`; the function reads
`env.MYCELIUM_LANE_EDGE_KV`. The old `LANE_EDGE_KV` binding name is still
accepted as a fallback, but new deployments should use the canonical name.

Preview is optional. If the Pages UI exposes a Preview environment, bind the
same namespace there; otherwise `staging.mycelium-pub.pages.dev` reports
`degraded` and uses the isolate-local limiter. Production must not wait on a
preview binding.

Redeploy after adding the binding. If a binding field is read-only, check that
`pages_build_output_dir` was not added back to `web/wrangler.jsonc`; that key makes
the file the deployment source of truth and disables dashboard editing.

Also configure, at the Cloudflare dashboard level:

- a rate-limiting rule for `/api/lanes/validate` (for example, 10 requests/min/IP)
- Bot Fight Mode if the free plan exposes it
- optional Turnstile for a browser submission form

KV is on the free-tier budget: monitor reads/writes, keep accepted submissions
rare, and keep all heavy work in the batch worker. If traffic exceeds the free
budget, disable the edge route rather than letting it exhaust the project.

Do not add a backend just to make the edge stateful. If persistence is needed,
add an explicit KV/R2/D1 binding and document the migration.

## 3. T36 preflight and deploy

T36 production deploy is **done** (2026-12-10). The edge function and guards
are live; this is the repeatable bind-up for a rebuild.

### Required access

- Cloudflare account with the Pages project that serves this repo.
- Cloudflare Pages project name and account ID.
- A Pages/Workers API token for CLI deploy, or dashboard access for Git-integrated
  deploy. Never commit the token.
- Permission to create/bind a KV namespace.
- Dashboard access for the optional rate-limiting rule / Bot Fight Mode.

### Required configuration

1. Confirm the Pages project:
   - root directory: `web`
   - production branch: `main`
   - preview branch: `staging`
   - build output directory: `dist` (relative to `web`)
   - build command: `npm run build`
   - framework preset: None

   `web` is the Pages project root. `web/functions/` must stay beside
   `web/dist/` so Pages detects the API routes; Functions must not be copied
   into the static output.
2. Create the KV namespace in the same Cloudflare account as the Pages project:
   ```bash
   npx wrangler kv namespace create MYCELIUM_LANE_EDGE_KV
   npx wrangler kv namespace list
   ```
   The create output and the list both show the namespace `id`. If the
   namespace does not appear in the Pages binding picker, check the account
   selector first; a namespace created in a different account is not visible.
3. Bind it in the Pages dashboard under **Production**:
   - Pages project -> Settings -> Bindings -> Add -> KV namespace
   - variable name: `MYCELIUM_LANE_EDGE_KV`
   - KV namespace: `MYCELIUM_LANE_EDGE_KV`
   - optional kill switch: add `LANE_GRID_ENABLED=false` as an environment
     variable when receipt writes must stop; unset means enabled
   - preview is optional. If the project exposes a Preview environment, bind
     the same namespace there. If it does not, staging reports `degraded` and
     uses the isolate-local limiter. Preview bindings do not inherit production
     bindings.
4. Redeploy the Pages project. The binding only takes effect on a new
   deployment.
5. Confirm the function is detected. The route should be:
   ```text
   /api/lanes/validate
   ```
6. Add a dashboard rate-limiting rule for that path (for example 10
   requests/minute/IP), and Bot Fight Mode if the free plan exposes it.
   Turnstile is optional and not required for the API-only route.

### Preview

From the repo root, one command boots the local Pages runtime and asserts the
documented paths (no Cloudflare account or token needed):

```bash
npm ci
npm run smoke:edge        # GET/POST/429/415/413 against http://127.0.0.1:8788
npm run smoke:edge:full   # adds the 403 denylist path (~2 min)
npm run smoke:edge:prod   # live production receipt store readiness/write/readback
npm run drill:edge:kill   # after setting LANE_GRID_ENABLED=false and redeploying
```

For a manual session use `npm run preview` (or
`npm run build && npm run preview`); `web/wrangler.jsonc`
supplies local compatibility settings only. Recorded transcript:
`labs/reports/T36_LOCAL_PREVIEW.md`.

Then:

```bash
curl -i http://127.0.0.1:8788/api/lanes/validate
curl -i -X POST http://127.0.0.1:8788/api/lanes/validate \
  -H 'content-type: application/json' \
  --data @labs/data/lane_worker_submission.json
```

Expected:

- GET: `200`, `{ "status": "ready", ... }`
- POST: `200`, receipt status `measured`
- a second POST inside 60 seconds: `429` with `Retry-After`
- a body over 64 KiB: `413`
- non-JSON content type: `415`
- three failed validations over time: `403` denylist

Local preview may not have the real `CF-Connecting-IP`; it falls back to a local
client key. Use separate preview sessions or clear the local limit state when
testing cooldowns.

### Production

If the Pages project is Git-integrated, push `main` and confirm the deployment.
For a direct upload, run Wrangler from `web` so the `web/functions/` tree is
included and deploy `dist`:

```bash
cd web
../node_modules/.bin/wrangler pages deploy dist --project-name mycelium-pub
```

Then verify:

```bash
curl -i https://<host>/api/lanes/validate
curl -i https://<host>/lanes
curl -i -X POST https://<host>/api/lanes/validate \
  -H 'content-type: application/json' \
  --data @labs/data/lane_worker_submission.json
```

The static page must still return `200`. The edge receipt is `measured`; the
Python batch validator remains the only reproduction authority.

### Free-tier budget

- Keep validation tiny; no Python, numpy, or sweep on the edge.
- KV reads/writes count against the free plan; the 60s cooldown limits writes,
  but monitor the namespace.
- If the budget or abuse threshold is hit, disable the edge route or remove the
  dashboard rule; do not let the edge exhaust the project.
- The heavy worker stays in `experiments/lane_worker.py` or CI.

### T36 acceptance

- [x] Pages project settings confirmed
- [x] `MYCELIUM_LANE_EDGE_KV` created and bound to production
- [ ] preview GET/POST bound (staging returns `degraded`; preview is optional)
- [x] production GET/POST works
- [x] static `/lanes` still 200
- [x] 64 KiB / 415 / 429 paths observed
- [x] production receipt store smoke (T44g)
- [x] production disabled/enabled kill-switch drill (T44h)
- [ ] dashboard rate limit configured or explicitly deferred

## 4. Coreforge rigging

[dhaupin/coreforge](https://github.com/dhaupin/coreforge) 1.8.1 is the site
rig: the landing shell, prestruct prerender, Jekyll/freestruct docs lane, and
the CI gates. 1.8.1 fixes the first release cut: it finds release assets
without a fixed glob, promotes and asserts a published GitHub release, polls
for the release object in the gh ladder, and derives the version from the tree
in verify-only mode. It keeps 1.8.0's `release.publishers` declaration,
qualified distributions, workspace crate selection, and `check-release-lane`
(one publish lane per registry), plus the 1.7.0 freestruct 1.6.0 docs lane,
the poststruct 1.6.0 audit pin, `check-lock`, and the shell's own CLI
reference at `shell-cli/`. The adoption is recorded in ADR-56.

What we use:

- `site.config.js` as the one identity file
- `web/src` React pages and the shell primitives
- `web/public` for static inputs, data, headers, redirects, and routes
- `docs/` Jekyll source with the generated `_config.yml` and
  `freestruct.config.yml`
- `npm run build`, `npm run doctor`, `npm run sync:check`
- the docs and staging fast-forward workflows

What stays ours:

- `web/functions/` Pages Functions and the `/api/lanes/*` contract
- `web/src/pages.css`, the site-owned page styles imported after the shell;
  `web/src/styles.css` belongs to the coreforge shell and must not carry site rules
- the Python package, benchmarks, and release lane
- the canonical/direct-origin policy and the edge KV binding

Do not edit `web/dist`. The publish lane is `.github/workflows/publish.yml`,
rendered from the `release` block in `site.config.js`; `release.yml` is the
manual artifact-build lane and no longer triggers on version tags. Registry
verification lives in `publish.yml`. Do not fork the shell casually: a shell
change needs a separate task and a diff that shows only brand or content
changes.

## 5. Release

Current version: canonical in `pyproject.toml`; `scripts/check_release.py`
verifies every version surface. All four public projects are live at the
current release, and npm plus both PyPI projects carry provenance attestations.
Release evidence: `labs/TASKS.md` (T163) and release run `49229716769`. Normal
releases use the tag lane in `.github/workflows/publish.yml`; the manual
commands below are the bootstrap path for a new registry project.

### Release surfaces

- `pyproject.toml`
- `mycelium/__init__.py` (`__version__`)
- `Cargo.toml` (`[workspace.package]`)
- `crates/mycelium-core/Cargo.toml` (inherits `version.workspace = true`)
- `crates/mycelium-core/pyproject.toml`
- `package.json`
- `package-lock.json`
- `Cargo.lock`
- `CHANGELOG.md`
- `labs/PRD.md` if the default lane or product direction changes

`python scripts/check_release.py` is the gate. It checks every version surface
above and, on a tag run, the tag name. It also rejects a product version in
`web/package.json` or `web/package-lock.json`. The rendered release lane's own
five-surface census checks `pyproject.toml`, `package.json`, workspace
`Cargo.toml`, the inheriting `crates/mycelium-core/Cargo.toml`, and
`crates/mycelium-core/pyproject.toml`. The npm tarball ships 16 files,
including `integrations/vant/README.md`; keep that README in the `files`
allowlist so `coreforge verify-release` sees the same served and packed set.

### First-publish status

| Registry | Project | Bootstrap | First auth | Later auth |
| --- | --- | --- | --- | --- |
| npm | `mycelium-db` | live | manual npm token | OIDC + provenance, environment `npm` |
| PyPI | `mycelium-db` | live | OIDC | OIDC, environment `pypi` |
| PyPI | `mycelium-db-native` | live; 3 wheels at bootstrap, 4 now | manual PyPI token | OIDC, environment `pypi` |
| crates.io | `mycelium-db` | live | manual `publish-new` token | OIDC via `rust-lang/crates-io-auth-action`, environment `crates-io` |

The first npm upload could not carry provenance. The first crates.io upload could
not use Trusted Publishing because the crate did not exist yet. After the first
upload, both use OIDC and no long-lived registry token is stored in GitHub.

### Bootstrap commands

These are already done for the bootstrap. Keep them for a new registry project
or a replacement account. Token scopes, the npm phone lane, and the native-wheel
download steps are in [docs/PUBLISHING.md](./docs/PUBLISHING.md).

```bash
# npm, from the repository checkout
NPM_TOKEN=<npm-token> node scripts/npm-bootstrap.cjs

# npm, from a Termux download
NPM_TOKEN=<npm-token> node scripts/ship-from-download.cjs

# PyPI, pure-Python project
python -m build --sdist --wheel --outdir python-dist
python -m twine check python-dist/*
TWINE_USERNAME=__token__ TWINE_PASSWORD=<pypi-token> \
  python -m twine upload python-dist/*

# PyPI, native project (all native wheels from the latest green dry-run dispatch)
python -m twine check native-wheels-*/*.whl
TWINE_USERNAME=__token__ TWINE_PASSWORD=<pypi-token> \
  python -m twine upload native-wheels-*/*.whl

# crates.io
cargo publish --dry-run -p mycelium-db
cargo publish -p mycelium-db
```

### Automated flow after the first publish

Trigger the lane with a version tag (`v*`), or use `workflow_dispatch` with
`mode: publish` (the default), `mode: dry-run`, or `mode: verify-only`.
`mode: dry-run` builds and checks every publish lane and uploads workflow
artifacts without publishing. It uses the unprotected `dry-run` environment,
so publish environment approval rules do not block it. `mode: verify-only`
skips the publish jobs and judges what is already served.

| Job | What it does | Auth |
| --- | --- | --- |
| `publish` | checks the version and tag, publishes `mycelium-db` to npm with provenance unless `npm view` already has the version, and packs the tarball for the Release | npm OIDC, environment `npm` |
| `publish-pypi` | builds and publishes the `mycelium-db` sdist/wheel to PyPI with `skip-existing`, then proves the served bytes | PyPI OIDC, environment `pypi` |
| `publish-pypi-native` | builds and publishes `mycelium-db-native` wheels on Linux x86_64, Linux aarch64, macOS arm64, and Windows x86_64, proves the version is served, and uploads the wheels for the Release | PyPI OIDC, environment `pypi` |
| `publish-crates` | packages `mycelium-db` and publishes it unless the crates.io API already has the version, then proves the served bytes | crates.io OIDC, environment `crates-io` |
| `release` | runs on a tag push or a non-dry-run dispatch after all four publisher jobs finish; creates or updates the GitHub Release with the dated CHANGELOG body (a rerun edits the notes from the current CHANGELOG section), promotes an orphaned draft, and attaches every published artifact (npm tarball, Python dist, native wheels, crate); its `gh release create --verify-tag` needs the tag | GitHub token, `contents: write` |
| `verify` | runs the `coreforge verify-release` trust ladder for npm and the GitHub Release; also runs alone in `verify-only` mode | none |

`publish-pypi` and `publish-crates` probe the registries with a named
User-Agent and read the HTTP status code rather than curl's exit status: HTTP
200 skips the upload as already served, HTTP 404 proceeds, and any other status
fails the job instead of treating a refusal as a missing version.

The lane is idempotent: a tag for a version that is already live skips the npm
and crates.io uploads and uses `skip-existing` on PyPI. A tag for the bootstrap
version would therefore be only a lane check, not a release. The bootstrap upload stays
untagged. The first tagged release established full npm/crates.io OIDC; the
current release was the first to exercise the GitHub Release and post-publish
verification jobs end to end.

A `mode: dry-run` dispatch runs all four build lanes: the npm package gate and
pack, the PyPI build and `twine check`, the four-OS native wheel build and
install smoke, and `cargo package`. It uploads workflow artifacts only. Registry
uploads, OIDC exchanges, the GitHub Release, and live verification are skipped.

A non-tag `workflow_dispatch` in `mode: publish` is a re-run path, not a cut:
it reaches the publishers for the version in `package.json` and each registry
skips a version it already serves. The native PyPI job uses `skip-existing`, so
it exercises the PyPI OIDC exchange; the release job still needs the tag
(`gh release create --verify-tag`), so a dispatch for an untagged version
publishes and then fails at the release. Tag first, or push the tag instead.
A `mode: verify-only` dispatch runs no publish job and runs the verify leg for
the version in `package.json` on the dispatched ref: the npm tarball and the
GitHub Release. That version must be the current latest npm version and have a
matching GitHub Release, so verify-only cannot check an older version or an
unreleased branch version. The PyPI, native PyPI, and crates proofs belong to
their publisher jobs, so verify-only does not re-check them. If PyPI
attestation fails with a transient `sigstore ... RekorClientError: 500`, rerun
the failed jobs;
that is an upstream transparency-log error, not a publisher configuration error.

Confirm these Trusted Publishers point at `publish.yml`:

| Registry | Project | Repository | Workflow | Environment |
| --- | --- | --- | --- | --- |
| npm | `mycelium-db` | `dhaupin/mycelium` | `publish.yml` | `npm` |
| PyPI | `mycelium-db` | `dhaupin/mycelium` | `publish.yml` | `pypi` |
| PyPI | `mycelium-db-native` | `dhaupin/mycelium` | `publish.yml` | `pypi` |
| crates.io | `mycelium-db` | `dhaupin/mycelium` | `publish.yml` | `crates-io` |

The GitHub environments `npm`, `pypi`, and `crates-io` exist. They hold no
registry secret; they are the OIDC claim boundary. Do not add a long-lived
`NPM_TOKEN`, `TWINE_PASSWORD`, or `CARGO_REGISTRY_TOKEN` to repository secrets.

### Release procedure

1. Run the local gates:

   ```bash
   python -m pytest -q
   python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py
   npm run build
   npm run doctor
   python -m pytest -q tests/test_web_contract.py
   python scripts/check_release.py
   python scripts/check_published.py
   npm run releases:sync
   npm run releases:check
   ```

   `check_published.py` reads npm, both PyPI projects, and crates.io and exits
   non-zero on a missing, mismatched, or unreachable registry. `releases:sync`
   refreshes the generated `/releases` data; `releases:check` proves the
   committed JSON still matches `CHANGELOG.md` and the local version.

2. Move the release notes out of `[Unreleased]` and bump every version surface
   in one commit.
3. Commit `staging`; fast-forward `main`; push both.
4. Confirm Pages serves the commit.
5. Push the version tag only after the checks are green. The bootstrap upload
   stays untagged. Read the version from the canonical manifest, then tag it:

   ```bash
   VERSION=$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
   git tag -a "v$VERSION" -m "mycelium-db $VERSION"
   git push origin "v$VERSION"
   ```

6. Watch the release run and verify the registries:

   ```bash
   gh run list --workflow publish.yml --limit 1
   python scripts/check_published.py
   ```

   The `release` job waits for all four publisher jobs, then creates or updates
   the GitHub Release and attaches every published artifact: the npm tarball,
   the Python dist, the native wheels, and the crate. The `verify` job re-reads
   npm and the GitHub Release; the PyPI, native PyPI, and crates jobs prove
   their own served bytes at publish time. `scripts/verify_release.py` remains
   available as a manual cross-registry check. `check_published.py` remains the
   fast version-only check.

The tag lane uses no long-lived registry token. A `workflow_dispatch` with
`mode: verify-only` skips every publish job and runs the verify leg for the
version in `package.json` against npm and the GitHub Release. The `release`
job requires the tag; a non-dry-run `mode: publish` dispatch runs it, so a
dispatch for an untagged version publishes and then fails at the release.
PyPI, native PyPI, and crates are proved in their own publisher jobs, not by
verify-only. No verify-only run can create a Release.

## 6. Deploy checklist

- [ ] tests pass (Python + Node + web)
- [ ] `npm run build` is clean
- [ ] `npm run doctor` is clean
- [ ] `python -m pytest -q tests/test_web_contract.py` passes
- [ ] `web/dist` is generated and ignored, not staged
- [x] `/api/lanes/validate` GET/POST works in production (T36)
- [x] `MYCELIUM_LANE_EDGE_KV` binding live in production; preview is optional
- [x] production receipt store smoke (T44g)
- [x] production disabled/enabled kill-switch drill (T44h)
- [ ] dashboard rate limit configured or explicitly deferred
- [ ] `labs/data` reports are committed
- [ ] `python scripts/check_release.py` is clean
- [ ] `python scripts/check_published.py` is clean
- [ ] version surfaces and changelog agree
- [ ] `main` and `staging` point at the same commit
- [ ] Cloudflare Pages production deploy is for `main`
- [ ] Pages Functions, if any, are preview-tested and bounded
- [ ] `npm`, `pypi`, and `crates-io` environments exist
- [ ] npm, PyPI, and crates.io Trusted Publishers point at `dhaupin/mycelium`, `publish.yml`, and the matching environment
- [ ] `mode: dry-run` dispatch is green before the tag

## 7. Links

- [Creadev.org](https://creadev.org) - the workshop behind coreforge
- [dhaupin/coreforge](https://github.com/dhaupin/coreforge)
- [README.md](./README.md)
- [AGENTS.md](./AGENTS.md)
- [labs/PRD.md](./labs/PRD.md)
- [CHANGELOG.md](./CHANGELOG.md)
