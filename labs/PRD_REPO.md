# PRD - repository layout and OSS readiness

**Version:** 0.1 draft
**Status:** active; R0/R1/R4/R5 done and the R3 SQL corpora are done. R2 (Node
workspace) and the `mycelium-sql` crate are structural items, not missing Node
or SQL features; see "R2 and R3 are layout, not missing features".
**Owner:** unassigned
**Updated:** 2026-12-17
**Related:** [PRD_INDEX.md](PRD_INDEX.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[PRD_RUNTIMES.md](PRD_RUNTIMES.md), [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md),
[PRD_SQLITE.md](PRD_SQLITE.md), [../DEPLOY.md](../DEPLOY.md),
[../docs/DB.md](../docs/DB.md), [../docs/PACKAGE.md](../docs/PACKAGE.md)

## Agent brief

- **Build:** a monorepo with clear engine, binding, SQL, web, research, and
  docs boundaries, plus the minimum files an OSS project needs.
- **Start here:** no active R2/R3 feature gap. The Node API, CLI, and npm
  package are shipped under `integrations/vant`; the SQL engine, corpora,
  pgwire, MySQL wire, and SQLite/D1 lanes are shipped in Python. Do R2 only
  when a second JS package or browser/WASM lane starts; do the Rust
  `mycelium-sql` crate only when a second SQL host needs the shared parser and
  planner.
- **Do not:** create a second storage engine; publish under bare `mycelium`;
  move the Python package just for symmetry; put `web/functions/` inside
  `web/dist/`; commit generated output by hand.
- **Done when:** the target tree exists, Pages serves the built `web/dist` with
  `web/functions`, CI uses path filters, and the OSS files and package names are
  in place.
- **Blocked by:** nothing for R2/R3; both need a bounded design and tests.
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
├── mycelium/                 # core Python package: DB, store, codecs, engine
├── mycelium_ext/             # optional adapters, connectors, and /srv package
├── sql/
│   ├── corpus/postgres/      # golden queries and expected results
│   ├── corpus/mysql/         # MySQL grammar corpus
│   ├── corpus/sqlite/        # active SQLite/D1 lane
│   └── conformance/          # cross-dialect and cross-language fixtures
├── web/                      # Cloudflare Pages project root
│   ├── src/                  # React pages and shell
│   ├── public/               # source assets, data, headers, routes
│   ├── functions/api/lanes/  # Pages Functions, not in dist
│   ├── dist/                 # generated output; ignored, never committed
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

Of the target additions, only `crates/mycelium-core` exists today; `js/` and the
extra crates (`mycelium-py`, `mycelium-wasm`, `mycelium-node`, `mycelium-sql`,
`mycelium-pgwire`) are deferred to R2/R3.

### Dialect layout

```text
crates/mycelium-sql/src/
├── parser/
├── catalog/
├── planner/
└── dialect/
    ├── postgres.rs
    ├── mysql.rs
    └── sqlite.rs

sql/
├── corpus/postgres/
├── corpus/mysql/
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
├── src/                      # React pages, shell, site config, site-owned pages.css
├── public/                   # source assets, data, _headers, _routes.json
├── functions/                # Pages Functions
│   ├── api/lanes/*.js
│   └── README.md
├── dist/                     # generated by `npm run build`; ignored
├── README.md
└── wrangler.jsonc            # local preview only
```

### Cloudflare Pages settings

| Setting | Value |
| --- | --- |
| Root directory | `web` |
| Build command | `npm run build` |
| Build output directory | `dist` |
| Functions | `web/functions` auto-detected |
| Production branch | `main` |

`web/functions/` must stay beside `web/dist/`, not inside it. The static output
is `web/dist`; the Pages project root is `web`.

### Cutover steps

The original `web/dist` cutover ran 2026-12-10. The coreforge cutover on
2026-12-13 superseded it: `web/dist` is now generated and ignored, and the
Pages build command is `npm run build`. The full checklist and evidence are in
[COREFORGE_MIGRATION.md](COREFORGE_MIGRATION.md) and ADR-56.

The important invariants remain:

1. `web/functions/` stays beside `web/dist/`, not inside it.
2. `_routes.json` limits Functions to `/api/*`; static routes stay static.
3. The Pages dashboard uses root `web`, command `npm run build`, output `dist`.
4. `npm run smoke:edge:prod` and `npm run drill:edge:kill` run after a
   production cutover.
5. `web/dist` is never hand-edited or committed.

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
- `mycelium-db` is live on npm, PyPI, and crates.io at the current release. The
  name was reserved by the bootstrap uploads.

Chosen distribution names:

| Ecosystem | Name | Import/require |
| --- | --- | --- |
| PyPI | `mycelium-db` | `mycelium` |
| PyPI | `mycelium-db-native` | `mycelium_core` (optional) |
| npm | `mycelium-db` | `mycelium-db` |
| crates.io | `mycelium-db` live; `mycelium-sql`, `mycelium-pgwire` planned | crate names; `mycelium-core` is taken |

Do not publish under `mycelium` on PyPI or npm. Both are already taken.
`mycelium-db` is live on npm, PyPI, and crates.io, and `mycelium-db-native` is
live on PyPI. Keep the library crate name `mycelium_core`; the optional native
PyPI extension is `mycelium-db-native`.

### Required files

- `LICENSE`: MIT, present.
- `CONTRIBUTING.md`: setup, tests, PR rules, DCO, present.
- `CODE_OF_CONDUCT.md`: Contributor Covenant 2.1, present.
- `SECURITY.md`: private disclosure, supported versions, scope, present.
- Issue and PR templates, present.
- `GOVERNANCE.md`: maintainer model, ADR/RFC, release authority, present.
- `CHANGELOG.md`: already present; keep it truthful.
- `README.md`: install, quickstart, supported platforms, status.
- `docs/`: user docs; keep `labs/` for research and PRDs.

### CI and release

- Python: 3.11 and 3.12 on Ubuntu, 3.12 on Windows; native wheels on Linux
  x86_64/aarch64, macOS, and Windows.
- Node: 20 for the Node and npm lanes, 22 for the web build; WASM and native
  optional.
- Rust: `fmt`, `clippy`, `test`, `wasm32-unknown-unknown`.
- Web: sync and release-data checks, build, content/prose audit, visual gate,
  doctor, edge tests, and built contract test.
- Packages: `pip install`, `npm pack`, wheel/sdist smoke.
- Release: the first PyPI, npm, and crates.io publish was a manual bootstrap.
  Later releases use the version-gated OIDC Trusted Publishing workflow in
  `.github/workflows/publish.yml`; no long-lived registry token. Use signed
  tags and a changelog.
- Security: fuzz snapshot parsing, SQL parser, and delta replay in CI. Scheduled
  `cargo audit`, `npm audit`, and `pip-audit` runs are a checklist item, not
  wired in this tree yet.
- Path filters: `docs-deploy.yml` filters on `docs/**`, `site.config.js`, and
  its own workflow. `test.yml` still runs the full matrix for docs-only changes;
  adding path filters there is a future CI optimization.

### Governance

Start simple:

- a `ROADMAP.md` or the PRD index as public direction;
- an RFC/ADR process for format and API changes;
- a maintainer list and review expectations;
- a compatibility policy for snapshot format versions;
- no arbitrary code execution in the grid;
- a clear "research vs product" boundary.

## R2 and R3 are layout, not missing features

The same letters mean different things in two PRDs. `PRD_RUNTIMES.md` R2 is
read-only server mode (`serve-http`, `serve-snapshots`) and R3 is the serverless
range reader (`HttpRangeSource`, `RemoteSnapshot`); both are shipped. This PRD's
R2 and R3 are repository-shape items.

### R2: the Node product exists; the workspace does not

The Node snapshot reader/writer, range reader, sharded fanout, payload index,
connectors, adapters, and CLI already ship. The root `package.json` is the
`mycelium-db` npm package, with `integrations/vant/lib` as the main surface and
`integrations/vant/bin/mycelium-db.js` as the CLI. The tests exercise that
surface directly.

R2 is the move to `js/packages/{core,node,browser,cli}` with npm workspaces. It
does not add a Node capability. It buys separate publishable packages and a
place for a WASM core wrapper. Browser WASM is currently a no-go, and the CLI can
stay inside the Node package, so a full four-package split would create empty
packages. The PRD's own rule says not to do that. Do R2 when a second JS package
or the browser/WASM lane actually starts; until then the single `mycelium-db`
package is the product.

### R3: the SQL product exists; the Rust crate does not

The SQL parser, catalog, planner, executor, PostgreSQL wire, MySQL wire and
prepared statements, SQLite/D1 HTTP, and the committed corpora are shipped in
Python under `mycelium_ext/adapters/sql` and `mycelium_ext/connectors/sql`. The
corpora already pass 121/121 PostgreSQL, 107/107 MySQL, and 69/69 SQLite cases.

The `mycelium-sql` crate is not a wrapper around that code. It would be a second
implementation of parsing, catalog, planning, and dialect semantics in Rust,
plus a migration path for the Python host. That only pays off when a second SQL
host needs the same engine (for example a Rust pgwire server, a Node SQL
surface, or a WASM build), or when the Python engine is a measured bottleneck.
Creating the crate now would duplicate working code and put the conformance
corpora at risk without a consumer. Do it with a bounded parser/planner slice
and the existing corpora as the pass/fail gate.

## What not to build yet

Do not create empty crates or packages just to match the tree. The current
workspace keeps the PyO3 and WASM bindings as features of
`crates/mycelium-core` (Cargo package `mycelium-db`); split binding crates remain
optional future work. Add `mycelium-sql` and `mycelium-pgwire` only when a second
SQL host needs them, and the npm workspace only when a second JS package starts.
The target tree is a map, not a checklist for one commit.

## Work breakdown

| ID | Task | Status | Evidence |
| --- | --- | --- | --- |
| R0 | Web cutover: coreforge `web/src` + `web/public` + `web/functions`; `web/dist` generated | done 2026-12-13 | preview + production smoke |
| R1 | Rust workspace `crates/mycelium-core`; PyO3 and WASM bindings | done | `cargo test --workspace` |
| R2 | Node workspace `js/packages/*`; move `integrations/vant/lib` behind it | deferred; Node API/CLI/npm package shipped, workspace split waits for a second JS package | npm pack + tests |
| R3 | `sql/` corpus and `mycelium-sql` crate | corpora and Python SQL engine done; Rust crate deferred until a second SQL host needs it | `python -m experiments.sql_corpus` passes 121/121; `--dialect mysql` passes 107/107; `--dialect sqlite` passes 69/69; `python -m experiments.mysql_wire_receipt` passes 9/9; `python -m experiments.mysql_prepared_receipt` passes 6/6; `python -m experiments.sqlite_corpus` validates 68 cases; `python -m experiments.sqlite_http_receipt` passes 16/16; `python -m experiments.sql_conformance` passes 15/15 on all three dialects |
| R4 | OSS files, package names, release automation | baseline done | `pip`/`npm` smoke |
| R5 | PyPI, npm, and crates.io OIDC lane after the first manual uploads | done | bootstrap dry run `48777250618`; historical non-tag lane `48777615314`; release-lane dry run `49776685188`; `scripts/check_published.py` |

## Acceptance evidence

- Pages root `web`, output `dist`; static site and `/api/lanes/*` both work.
- `web/functions` is not copied into `web/dist`.
- `web/dist` is generated by `npm run build` (coreforge); CI runs the build,
  content/prose audit, visual gate, doctor, and baked contract test.
- `cargo test --workspace` passes.
- `python -m experiments.sql_corpus` passes the committed PostgreSQL corpus;
  `--dialect mysql` passes the MySQL grammar corpus;
  `python -m experiments.mysql_wire_receipt` passes the MySQL text wire
  receipt; `python -m experiments.mysql_prepared_receipt` passes the prepared
  and metadata receipt; `--dialect sqlite` passes the 68-case SQLite corpus;
  `python -m experiments.sqlite_corpus` validates 69 cases and 202 steps; and
  `python -m experiments.sqlite_http_receipt` passes 16/16.
- Python and Node tests still pass from their new locations.
- `pip install mycelium-db` and `npm pack mycelium-db` work without a Rust
  toolchain.
- No stale path references in README, DEPLOY, docs, scripts, or CI.
- LICENSE, CONTRIBUTING, SECURITY, and CODE_OF_CONDUCT exist.

## Risks

| Risk | Mitigation |
| --- | --- |
| Pages root cutover breaks production | preview project first; change root/output in one window |
| Generated output under `dist` confuses contributors | README says "generated; do not hand-edit"; `npm run build` and CI gates |
| Path churn breaks smoke scripts | update scripts in the same commit; run both smokes |
| Python package move adds noise | keep root for now; one mechanical move later |
| Package names collide | `mycelium-db` is reserved on PyPI, npm, and crates.io |
| Monorepo CI cost | path filters and per-language jobs |
| Node extraction duplicates core | conformance corpus; `js/packages/core` is the only codec wrapper |

## Open questions

1. ~~Keep Python at root, or move to `python/` now?~~ Resolved for now: keep
   `mycelium/` at the repo root; revisit after the Node workspace.
2. Does the site generator move to `web/build.py`, or stay in `experiments/`?
3. ~~Extract Node packages now, or at engine Phase 4?~~ Deferred: R2 waits for a second JS package or browser/WASM lane.
4. Does `sql/` hold corpora only, or also dialect docs?
5. ~~npm workspaces or a single root package for now?~~ Resolved: keep the single
   root `mycelium-db` package until R2 starts.
6. ~~Is there a separate docs site, or does `docs/` stay Markdown in-repo?~~
   Resolved: `docs/` Markdown deploys to `https://docs.creadev.org/mycelium`.
7. Which additional suite gates (`crashtest`, `govstruct`) become required
   release gates, and when? `packstruct`, `poststruct`, and `eyestruct` are
   pinned for the site and content checks today.

## Handoff

- R0 is complete: Pages root is `web`, output is `dist`, Functions are
  `web/functions`.
- Do not move `mycelium/` as part of the web cutover.
- R1 is complete: the workspace and `crates/mycelium-core` carry the PyO3 and
  WASM feature bindings. The full multi-crate split remains future work.
- R2 (Node workspace) and the `mycelium-sql` crate part of R3 stay deferred
  until a second JS package or SQL host needs them. The R3 corpora are committed
  under `sql/corpus/`.
- Update `DEPLOY.md` and `AGENTS.md` path references in the same commit as the
  move.
