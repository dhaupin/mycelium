# PRD - repository layout and OSS readiness

**Version:** 0.1 draft
**Status:** active; R0 web cutover complete; R1/R2/R3 pending engine work
**Owner:** unassigned
**Updated:** 2026-12-10
**Related:** [PRD_INDEX.md](PRD_INDEX.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_RUNTIMES.md](PRD_RUNTIMES.md), [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_SQLITE.md](PRD_SQLITE.md), [../DEPLOY.md](../DEPLOY.md),
[../docs/DB.md](../docs/DB.md), [../docs/PACKAGE.md](../docs/PACKAGE.md)

## Agent brief

- **Build:** a monorepo with clear engine, binding, SQL, web, research, and
  docs boundaries, plus the minimum files an OSS project needs.
- **Start here:** engine Phase 0 (E1). R0 is complete; R1 starts after Phase 0.
- **Do not:** create a second storage engine; publish under bare `mycelium`;
  move the Python package just for symmetry; put `web/functions/` inside
  `web/dist/`; commit generated output by hand.
- **Done when:** the target tree exists, Pages serves `web/dist` with
  `web/functions`, CI uses path filters, and the OSS files and package names are
  in place.
- **Blocked by:** engine Phase 0 for R1; SQL C0/C1 for R3.
- **Read next:** `DEPLOY.md`, `PRD_ENGINE.md`, `PRD_RUNTIMES.md`.

## Problem

Before R0, the repo mixed product code, research code, generated site output,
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

- The codec crate (`mycelium-db` package, `mycelium_core` library) owns bytes
  and pure operations. It must not open files, take locks, call HTTP, or know
  about Cloudflare.
- `mycelium-py`, `mycelium-wasm`, and `mycelium-node` are bindings only.
- `mycelium-sql` owns SQL parsing, catalog, planning, and dialect semantics.
  It depends on the codec crate; it does not own `pgwire`.
- `mycelium-pgwire` owns the wire protocol. It depends on `mycelium-sql` and
  the codec crate.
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
│   ├── og.png
│   ├── robots.txt
│   ├── sitemap.xml
│   └── task-manifest.json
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

`web/functions/` must stay beside `web/dist/`, not inside it. The static output
is `web/dist`; the Pages project root is `web`.

### Cutover steps

Executed 2026-12-10. Kept as the repeatable runbook.

1. Create `web/dist/` and move the committed static files into it:
   `*.html`, `data/`, `js/`, `_headers`, `host-policy.json`,
   `task-manifest.json`, `og.png`, `robots.txt`, `sitemap.xml`.
2. Move the root `functions/` tree to `web/functions/`; keep its README.
3. Move `wrangler.jsonc` to `web/wrangler.jsonc` if it is only local preview.
4. Change `experiments/build_web.py`'s `WEB` path to `web/dist`.
5. Add `web/dist/_routes.json` with
   `{"version":1,"include":["/api/*"],"exclude":[]}` so static requests stay on
   the static path.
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
- `mycelium-db` was unclaimed on both registries at the last check; reserve it
  before the first publish.

Chosen distribution names:

| Ecosystem | Name | Import/require |
| --- | --- | --- |
| PyPI | `mycelium-db` | `mycelium` |
| PyPI | `mycelium-db-native` | `mycelium_core` (optional) |
| npm | `mycelium-db` | `mycelium-db` |
| crates.io | `mycelium-db`, `mycelium-sql`, `mycelium-pgwire` | crate names; `mycelium-core` is taken |

Do not publish under `mycelium` on PyPI or npm. Both are already taken. Reserve
`mycelium-db` on all three registries and `mycelium-db-native` on PyPI before the
first public release. The Cargo
package is `mycelium-db`, which is available on crates.io and matches npm and
PyPI. Keep the library crate name `mycelium_core`; the optional native PyPI
extension is `mycelium-db-native`.

### Required files

- `LICENSE` — MIT, present.
- `CONTRIBUTING.md` — setup, tests, PR rules, DCO, present.
- `CODE_OF_CONDUCT.md` — Contributor Covenant 2.1, present.
- `SECURITY.md` — private disclosure, supported versions, scope, present.
- Issue and PR templates, present.
- `GOVERNANCE.md` — maintainer model, ADR/RFC, release authority, present.
- `CHANGELOG.md` — already present; keep it truthful.
- `README.md` — install, quickstart, supported platforms, status.
- `docs/` — user docs; keep `labs/` for research and PRDs.

### CI and release

- Python matrix: 3.11, 3.12, 3.13; Linux/macOS/Windows.
- Node matrix: 20 and 22; WASM and native optional.
- Rust: `fmt`, `clippy`, `test`, `wasm32-unknown-unknown`.
- Web: build drift, link check, edge tests, preview smoke.
- Packages: `pip install`, `npm pack`, wheel/sdist smoke.
- Release: first PyPI and npm publish is manual. After that, use the
  version-gated OIDC Trusted Publishing workflow in
  `.github/workflows/release.yml`; no long-lived `NPM_TOKEN` or PyPI token. Use
  signed tags and a changelog.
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

Do not create empty crates or packages just to match the tree. Start with the
codec crate (`crates/mycelium-core`; Cargo package `mycelium-db`), `mycelium-py`,
and `mycelium-wasm`; add `mycelium-sql`,
`mycelium-pgwire`, and the npm packages when their lanes start. The target tree
is a map, not a checklist for one commit.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| R0 | Web cutover: `web/dist` + `web/functions`, Pages root `web` | done 2026-12-10 | preview + production smoke |
| R1 | Rust workspace `crates/` with core, py, wasm, sql, pgwire stubs | engine Phase 0 | `cargo test --workspace` |
| R2 | Node workspace `js/packages/*`; move `integrations/vant/lib` behind it | engine Phase 3/4 | npm pack + tests |
| R3 | `sql/` corpus and `mycelium-sql` crate | SQL C0/C1 | corpus pass |
| R4 | OSS files, package names, release automation | baseline done | `pip`/`npm` smoke |
| R5 | PyPI OIDC workflow and npm publish after first manual release | first manual publish | publish dry run + provenance |

## Acceptance evidence

- Pages root `web`, output `dist`; static site and `/api/lanes/*` both work.
- `web/functions` is not copied into `web/dist`.
- `web/dist` is generated by `experiments/build_web.py`; CI drift passes.
- `cargo test --workspace` passes.
- Python and Node tests still pass from their new locations.
- `pip install mycelium-db` and `npm pack mycelium-db` work without a Rust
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
| Package names collide | reserve `mycelium-db` on PyPI and npm before release |
| Monorepo CI cost | path filters and per-language jobs |
| Node extraction duplicates core | conformance corpus; `js/packages/core` is the only codec wrapper |

## Open questions

1. Keep Python at root, or move to `python/` now?
2. Does the site generator move to `web/build.py`, or stay in `experiments/`?
3. Extract Node packages now, or at engine Phase 4?
4. Does `sql/` hold corpora only, or also dialect docs?
5. npm workspaces or a single root package for now?
6. Is there a separate docs site, or does `docs/` stay Markdown in-repo?
7. Which packstruct packages (`crashtest`, `eyestruct`, `govstruct`,
   `poststruct`) become required release gates, and when?

## Handoff

- R0 is complete: Pages root is `web`, output is `dist`, Functions are
  `web/functions`.
- Do not move `mycelium/` as part of the web cutover.
- R1 waits for engine Phase 0; E1 is the next implementation task.
- Update `DEPLOY.md` and `AGENTS.md` path references in the same commit as the
  move.
