# PRD - repository layout and OSS readiness

**Version:** 0.1 draft
**Status:** proposed; web cutover needs a deployment window
**Owner:** unassigned
**Updated:** 2026-12-10
**Related:** [PRD_INDEX.md](PRD_INDEX.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_RUNTIMES.md](PRD_RUNTIMES.md), [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_SQLITE.md](PRD_SQLITE.md), [../DEPLOY.md](../DEPLOY.md),
[../docs/DB.md](../docs/DB.md), [../docs/PACKAGE.md](../docs/PACKAGE.md)

## Agent brief

- **Build:** a monorepo with clear engine, binding, SQL, web, research, and
  docs boundaries, plus the minimum files an OSS project needs.
- **Start here:** R0, the `web/` cutover. Do not move files until the Pages
  project root is ready to change to `web`.
- **Do not:** create a second storage engine; publish under a package name we do
  not own; move the Python package just for symmetry; put `functions/` inside
  the static output; add a license without a decision.
- **Done when:** the target tree exists, Pages serves `web/dist` with
  `web/functions`, CI uses path filters, and the OSS files and package names are
  decided.
- **Blocked by:** Pages dashboard access for the cutover; license and package
  name decisions.
- **Read next:** `DEPLOY.md`, `PRD_ENGINE.md`, `PRD_RUNTIMES.md`.

## Problem

The repo currently mixes product code, research code, generated site output,
edge functions, and deploy scripts at the top level:

```text
mycelium/        Python package
web/             committed static site
functions/       Cloudflare Pages Functions
integrations/    Vant adapter and Node snapshot code
experiments/     research and the site generator
labs/            PRDs, reports, data
tests/           mixed Python and Node tests
scripts/         edge smoke and drill scripts
```

That was fine for a research preview. It is not a good shape for an OSS database
with a Rust core, Python and Node bindings, SQL dialects, a website, and a
deployed edge surface.

The biggest concrete issue: Cloudflare Pages Functions must live at the root of
the Pages project, not inside the static output. If the Pages root is `web`,
then `web/functions` is correct and the static output must be a child such as
`web/dist`.

## Target tree

```text
.
├── crates/
│   ├── mycelium-core/        # codecs, formats, CRC, manifests, WAL frames
│   ├── mycelium-py/          # PyO3 extension; no host policy
│   ├── mycelium-wasm/        # wasm-bindgen core; Node and browser
│   ├── mycelium-node/        # optional N-API addon; only after a measured miss
│   ├── mycelium-sql/         # parser, catalog, planner, dialect adapters
│   └── mycelium-pgwire/      # PostgreSQL wire server; depends on sql + core
├── js/
│   ├── package.json          # npm workspaces
│   └── packages/
│       ├── core/             # WASM wrapper
│       ├── node/             # Node API, fs, locks, CLI
│       ├── browser/          # browser API, memory/IndexedDB
│       └── cli/              # shared CLI surface if needed
├── mycelium/                 # Python package (keep at root for now)
├── sql/
│   ├── corpus/postgres/      # golden queries and expected results
│   ├── corpus/sqlite/        # separate lane
│   └── conformance/          # cross-dialect and cross-language fixtures
├── web/                      # Cloudflare Pages project root
│   ├── dist/                 # committed generated static output
│   ├── functions/api/lanes/  # Pages Functions, not in dist
│   ├── README.md
│   └── wrangler.jsonc        # local preview only
├── integrations/vant/        # adapter; not the core
├── experiments/              # research and site generator
├── labs/                     # PRDs, reports, data
├── docs/                     # user and contributor docs
├── scripts/                  # repo and edge tooling
├── tests/                    # cross-language and integration tests
├── examples/
├── .github/workflows/
├── Cargo.toml                # Rust workspace
├── pyproject.toml
├── package.json
├── LICENSE
├── README.md
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── SECURITY.md
└── CHANGELOG.md
```

### Dialect layout

```text
crates/mycelium-sql/src/
├── parser/
├── catalog/
├── planner/
└── dialect/
    ├── postgres.rs
    └── sqlite.rs

sql/
├── corpus/postgres/
├── corpus/sqlite/
└── conformance/
```

`mycelium-sql` owns the shared parser and planner. Each dialect adapter owns
grammar and semantics quirks. `sql/` owns the golden queries and expected
results, not the engine.

### Why these boundaries

- `mycelium-core` owns bytes and pure operations. It must not open files, take
  locks, call HTTP, or know about Cloudflare.
- `mycelium-py`, `mycelium-wasm`, and `mycelium-node` are bindings only.
- `mycelium-sql` owns SQL parsing, catalog, planning, and dialect semantics.
  It depends on `mycelium-core`; it does not own `pgwire`.
- `mycelium-pgwire` owns the wire protocol. It depends on `mycelium-sql` and
  `mycelium-core`.
- Python and Node hosts own filesystem, locking, WAL replay, CLI, and platform
  policy.
- `integrations/vant` is an adapter. It must not become a second core.
- `experiments/` is research. It can import the package, but the package must
  never import `experiments/`, `web/`, or `web/functions/`.

### Python location

Keep `mycelium/` at the repo root for now. It is the import name and the
installed package, and moving it adds churn before the engine exists. If the
repo later needs a `python/` directory, do it as one mechanical commit with no
behavior change. Do not combine that move with the Rust workspace introduction.

## Web cutover

### Target

```text
web/
├── dist/                     # generated, committed
│   ├── index.html
│   ├── lanes.html
│   ├── data/
│   ├── js/
│   ├── _headers
│   ├── _routes.json
│   ├── host-policy.json
│   ├── robots.txt
│   └── sitemap.xml
├── functions/
│   ├── api/lanes/*.js
│   └── README.md
├── README.md
└── wrangler.jsonc
```

### Cloudflare Pages settings

| Setting | Value |
| --- | --- |
| Root directory | `web` |
| Build command | `exit 0` (or blank) |
| Build output directory | `dist` |
| Functions | `web/functions` auto-detected |
| Production branch | `main` |

`functions/` must stay beside `dist/`, not inside it. The static output is
`web/dist`; the Pages project root is `web`.

### Cutover steps

1. Create `web/dist/` and move the committed static files into it:
   `*.html`, `data/`, `js/`, `_headers`, `host-policy.json`,
   `task-manifest.json`, `og.png`, `robots.txt`, `sitemap.xml`.
2. Move `functions/` to `web/functions/`; move `functions/README.md` too.
3. Move `wrangler.jsonc` to `web/wrangler.jsonc` if it is only local preview.
4. Change `experiments/build_web.py`'s `WEB` path to `web/dist`.
5. Add `web/dist/_routes.json` with `{"version":1,"include":["/api/*"]}` so
   static requests stay on the static path.
6. Update `package.json` preview and smoke scripts to run from `web` against
   `dist`.
7. Update `scripts/edge_*` paths and the Node edge tests.
8. Update CI `web-drift` to diff `web/dist` and `labs/data`.
9. Update `README.md`, `DEPLOY.md`, `docs/HOSTS.md`, `docs/BROWSER_COMPUTE.md`,
   `AGENTS.md`, and `labs/README.md` path references.
10. Change the Pages dashboard root to `web`, output to `dist`; verify a preview
    deployment before production.
11. Run `npm run smoke:edge:prod` and `npm run drill:edge:kill` after the
    production cutover.

Do not do the file move and the dashboard change in different deploys. The
safe sequence is: prepare the branch, change the dashboard, deploy, verify.
If production must stay up, use a preview project first.

Alternative: keep the Pages root empty, build the site in CI, and deploy with
Wrangler. That avoids committing `web/dist`, but it replaces the current
Git-integration flow and adds a deploy credential. Not chosen now.

### Local preview

```bash
cd web
../node_modules/.bin/wrangler pages dev dist
```

Wrangler must run with `web` as the working directory so it sees
`web/functions`.

## OSS readiness

### Naming

The obvious names are already taken:

- PyPI `mycelium` is an existing workflow library;
- npm `mycelium` is an existing package;
- npm `@mycelium/core` appears unclaimed but must be reserved.

Recommended distribution names:

| Ecosystem | Name | Import/require |
| --- | --- | --- |
| PyPI | `mycelium-db` | `mycelium` |
| npm | `@mycelium/core`, `@mycelium/node`, `@mycelium/browser` | `@mycelium/core` |
| crates.io | `mycelium-core`, `mycelium-sql`, `mycelium-pgwire` | crate names |

Do not publish under `mycelium` on PyPI or npm. Reserve the npm scope and PyPI
name before the first public release.

### Required files

- `LICENSE` — decision needed; recommend Apache-2.0 or dual MIT/Apache-2.0 for
  code, with a separate docs license if desired.
- `CONTRIBUTING.md` — setup, tests, PR rules, DCO/CLA decision.
- `CODE_OF_CONDUCT.md` — Contributor Covenant or equivalent.
- `SECURITY.md` — private disclosure, supported versions, no secrets in issues.
- Issue and PR templates.
- `CHANGELOG.md` — already present; keep it truthful.
- `README.md` — install, quickstart, supported platforms, status.
- `docs/` — user docs; keep `labs/` for research and PRDs.

### CI and release

- Python matrix: 3.11, 3.12, 3.13; Linux/macOS/Windows.
- Node matrix: 20 and 22; WASM and native optional.
- Rust: `fmt`, `clippy`, `test`, `wasm32-unknown-unknown`.
- Web: build drift, link check, edge tests, preview smoke.
- Packages: `pip install`, `npm pack`, wheel/sdist smoke.
- Release: PyPI trusted publishing, npm provenance, crates.io; signed tags and
  changelog.
- Security: fuzz snapshot parsing, SQL parser, and delta replay; run
  `cargo audit`, `npm audit`, and `pip-audit` on a schedule.
- Path filters: docs-only changes should not run the full matrix.

### Governance

Start simple:

- a `ROADMAP.md` or the PRD index as public direction;
- an RFC/ADR process for format and API changes;
- a maintainer list and review expectations;
- a compatibility policy for snapshot format versions;
- no arbitrary code execution in the grid;
- a clear "research vs product" boundary.

## What not to build yet

Do not create empty crates or packages just to match the tree. Start with
`mycelium-core`, `mycelium-py`, and `mycelium-wasm`; add `mycelium-sql`,
`mycelium-pgwire`, and the npm packages when their lanes start. The target tree
is a map, not a checklist for one commit.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| R0 | Web cutover: `web/dist` + `web/functions`, Pages root `web` | dashboard window | preview + production smoke |
| R1 | Rust workspace `crates/` with core, py, wasm, sql, pgwire stubs | engine Phase 0 | `cargo test --workspace` |
| R2 | Node workspace `js/packages/*`; move `integrations/vant/lib` behind it | engine Phase 3/4 | npm pack + tests |
| R3 | `sql/` corpus and `mycelium-sql` crate | SQL C0/C1 | corpus pass |
| R4 | OSS files, package names, release automation | naming/license | `pip`/`npm` smoke |

## Acceptance evidence

- Pages root `web`, output `dist`; static site and `/api/lanes/*` both work.
- `web/functions` is not copied into `web/dist`.
- `web/dist` is generated by `experiments/build_web.py`; CI drift passes.
- `cargo test --workspace` passes.
- Python and Node tests still pass from their new locations.
- `pip install mycelium-db` and `npm pack @mycelium/core` work without a Rust
  toolchain.
- No stale path references in README, DEPLOY, docs, scripts, or CI.
- LICENSE, CONTRIBUTING, SECURITY, and CODE_OF_CONDUCT exist.

## Risks

| Risk | Mitigation |
| --- | --- |
| Pages root cutover breaks production | preview project first; change root/output in one window |
| Generated output committed under `dist` confuses contributors | README says "generated; do not hand-edit"; CI drift |
| Path churn breaks smoke scripts | update scripts in the same commit; run both smokes |
| Python package move adds noise | keep root for now; one mechanical move later |
| Package names collide | reserve `mycelium-db` and `@mycelium/*` before release |
| Monorepo CI cost | path filters and per-language jobs |
| Node extraction duplicates core | conformance corpus; `js/packages/core` is the only codec wrapper |

## Open questions

1. License: Apache-2.0, MIT, or dual MIT/Apache-2.0?
2. Is `mycelium-db` the PyPI name, and is `@mycelium` the npm scope?
3. Keep Python at root, or move to `python/` now?
4. `web/dist` or `web/public` for generated output?
5. Does the site generator move to `web/build.py`, or stay in `experiments/`?
6. Extract Node packages now, or at engine Phase 4?
7. Does `sql/` hold corpora only, or also dialect docs?
8. npm workspaces or a single root package for now?
9. DCO or CLA for contributions?
10. Is there a separate docs site, or does `docs/` stay Markdown in-repo?

## Handoff

- Do not move `web/` until the Pages root can change in the same window.
- Do not move `mycelium/` as part of the web cutover.
- R0 is the first unblocked task; R1 waits for engine Phase 0.
- Update `DEPLOY.md` and `AGENTS.md` path references in the same commit as the
  move.
