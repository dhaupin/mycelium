# PRD - connectors, adapters, and process bridges

**Version:** 0.1
**Status:** implemented for AC1-AC8
**Owner:** unassigned
**Updated:** 2026-12-15
**Related:** [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md), [PRD_SQLITE.md](PRD_SQLITE.md), [PRD_ENGINE.md](PRD_ENGINE.md), [PRD_REPO.md](PRD_REPO.md), [docs/SQL.md](../docs/SQL.md), [docs/SUBAGENTS.md](../docs/SUBAGENTS.md), [DECISIONS.md](DECISIONS.md)

## Agent brief

- **Build:** engine-side `/adapters`, `/connectors`, and `/srv` boundaries so a
  new SQL dialect or a new connection surface is added by composition, not by
  branching inside one parser, executor, and HTTP handler.
- **Start here:** AC0 is this PRD and inventory. The first code slice is AC1:
  package scaffolds, thin protocols, registries, and no behavior change.
- **Do not:** move `parser.py` or `executor.py` wholesale; add Julia to the base
  install or required CI; claim SQLite file-format compatibility; implement
  auth/TLS in the first slice; add a second storage engine; change host-side
  Vant adapters/connectors.
- **Done when:** the existing SQL receipts are unchanged, a connector-by-adapter
  matrix is committed, the D1 handler and SQLite affinity have named homes, and
  a `/srv` contract test exists without a required Julia dependency.
- **Blocked by:** none for AC1-AC5. AC7/AC8 need the `/srv` contract and a
  measured Julia use case.
- **Read next:** [docs/SQL.md](../docs/SQL.md) for the current surfaces,
  [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md) for the SQL lane, and
  [PRD_SQLITE.md](PRD_SQLITE.md) for the SQLite/D1 boundary.

## Problem

SQL dialects will keep arriving. MySQL, SQLite, and PostgreSQL are already
shipped or planned, and each new request tends to add another branch to the
same parser, executor, and HTTP path. The current code is honest but mixed:

- `mycelium/sql/dialect.py` is a capability table, not a full adapter contract.
- `mycelium/sql/parser.py` and `mycelium/sql/executor.py` branch on
  `dialect.name` in several places.
- `mycelium/sql/affinity.py` is SQLite semantics living beside the shared
  engine.
- `mycelium/sql/pgwire.py` and `mycelium/sql/mysql_wire.py` are wire doors with
  no common connector contract.
- D1 `/query` and `/execute` live inside `mycelium/http_api.py` beside generic
  HTTP and replication endpoints.
- The Vant integration already uses `adapters/` and `connectors/`, but those
  are host-side format and service adapters, not engine-side SQL boundaries.
- Sidecars live under `integrations/vant/srv/`, and there is no shared `/srv`
  contract for a second runtime such as Julia or a typed external function
  interface.

Without a boundary, the next dialect request invites copy-paste: a new parser
fork, a new wire fork, or SQLite-specific behavior leaking into PostgreSQL and
MySQL. Without a `/srv` contract, a Julia bridge becomes another bespoke
sidecar rather than a measured, optional process bridge.

## Goals

1. Define a thin **adapter** contract for SQL grammar, parameters, types,
   coercion, comparison, functions, error mapping, and capability flags.
2. Define a thin **connector** contract for protocol, authentication,
   principal, schema binding, session, transactions, prepared statements, and
   metadata presentation.
3. Define a **`/srv`** contract for optional out-of-process runtimes and
   sidecars, including a typed external-function surface.
4. Make the **connector x adapter matrix** explicit, tested, and receipted.
5. Prove one **Julia** sidecar use case without adding Julia to the base
   install or the required CI path.
6. Preserve every current SQL receipt and real-client test while the boundaries
   are introduced.

## Non-goals

- No second storage engine for SQL, SQLite, or a new connector.
- No SQLite `.sqlite`/`.sqlite3` file-format compatibility in this lane.
- No native `sqlite3` driver claim. The current SQLite surface is D1 HTTP.
- No authentication or TLS implementation in the first slice. Both wire doors
  stay trust-only and proxy-terminated until a separate auth lane.
- No arbitrary `eval` or public plugin execution in `/srv`.
- No Julia dependency in the base package, required CI, or normal install.
- No wholesale move of `parser.py` and `executor.py` in the first PR.
- No SQL Server, Oracle, DuckDB, BigQuery, or other dialect in this PRD.
- No multi-tenant principal store, row-level security, or multi-database
  sessions in the first slice.
- No changes to host-side `integrations/vant/lib/adapters/` or
  `integrations/vant/lib/connectors/`; those remain Vant's terminology.

## Scope

### Implementation status (2026-12-15)

AC1-AC8 are implemented:

- `mycelium/sql/adapters/` contains the adapter contract and the PostgreSQL,
  MySQL, and SQLite adapters. SQLite affinity moved to
  `adapters/sqlite/affinity.py`; the old import path is a compatibility shim.
- `mycelium/sql/connectors/` contains the connector contract, registries, and
  the `pgwire`, `mysql_wire`, `http_api`, and `d1_http` connectors. The D1
  handlers moved out of `http_api.py` into `connectors/d1_http.py`.
- `python -m experiments.connector_matrix` writes
  `labs/data/connector_matrix.json`; `--check` guards it in tests.
- `mycelium/srv/` defines the typed `SrvRegistry`/EFI contract. The Python Vant
  sidecar serves `/call`, reports `srv_contract`, and exposes its function
  manifest.
- `srv/CONTRACT.md`, `srv/efi/`, `srv/python/`, and `srv/julia/` document and
  implement the process contract. The Julia sidecar is optional and mirrors
  `l2_topk`; it is not a base dependency or required CI path.

The parser and executor still branch on `dialect.name` in places. Moving those
branches behind adapter methods is follow-on work, not a claim that the engine
is dialect-free today.

## Design

### Terms

| Term | Meaning |
| --- | --- |
| **Adapter** | SQL semantics for one dialect: grammar, parameters, types, affinity, coercion, comparison, functions, error codes, capability flags. |
| **Connector** | A connection surface: protocol, auth/principal, schema binding, session, transaction state, prepared statements, and wire metadata. |
| **Engine** | Shared parser/planner/executor/storage path. It does not know which wire door called it. |
| **Principal** | The authenticated identity and its roles/scopes. Today both wire doors are trust-only. |
| **Schema binding** | The mapping from logical database/schema/table names to a Mycelium path, collection, key column, and vector column. |
| **Session** | Connector + adapter + principal + schema binding + transaction state + prepared statements. |
| **`/srv`** | Optional out-of-process runtime or sidecar. It owns process lifecycle, loopback transport, token checks, health, and a versioned function contract. |
| **EFI** | The external function interface exposed by `/srv`. EFI is a sidecar surface: a closed, typed function registry, never arbitrary code execution. |

### Layer rules

| Layer | Owns | Must not own |
| --- | --- | --- |
| **Adapter** | Grammar, parameter markers, type affinity, coercion, comparison, functions, error mapping, capability flags | Sockets, handshakes, auth, sessions, schema binding |
| **Connector** | Handshake, auth/principal, schema binding, session, transaction state, prepared statements, catalog/metadata wire shape | SQL grammar, SQLite affinity, dialect-specific coercion |
| **Engine** | Planning, execution, storage, WAL, vector search | Client protocol details |
| **`/srv`** | Process lifecycle, loopback transport, token, health, typed function dispatch, timeouts, payload bounds | SQL grammar, storage ownership, arbitrary remote code |

### Connector x adapter matrix

The matrix is the product contract. A pair is supported only when it has a
connector test and a corpus or real-client test.

| Connector | Adapter | Current status | Evidence |
| --- | --- | --- | --- |
| `pgwire` | `postgres` | live | `pg8000`; 75/75 corpus |
| `mysql_wire` | `mysql` | live | PyMySQL; Connector/Python; 15/15 corpus; 9/9 + 6/6 wire receipts |
| `d1_http` | `sqlite` | live | 36/36 corpus; 8/8 D1 receipt |
| `http_api` | `postgres`, `mysql`, `sqlite` | partial | `/v1/query` dialect flag; no real-client matrix |
| `sqlite_file` / embedded | `sqlite` | not built | explicit no-go until a separate PRD |

A connector may serve more than one adapter. An adapter may run over more than
one connector. Do not encode a 1:1 assumption in the registry.

### Proposed layout

```text
mycelium/sql/
  adapters/
    __init__.py
    base.py
    postgres.py
    mysql.py
    sqlite/
      __init__.py
      affinity.py
  connectors/
    __init__.py
    base.py
    pgwire.py
    mysql_wire.py
    d1_http.py
    http_api.py
  engine.py
  planner.py
  catalog.py
  parser.py          # shared grammar core for now
  executor.py        # shared engine for now
```

`parser.py` and `executor.py` stay in place for AC1-AC5. The first scaffold
re-exports existing implementations through the registries so imports and
behavior do not change.

### Current inventory and target

| Current file | Today | Target | Notes |
| --- | --- | --- | --- |
| `mycelium/sql/dialect.py` | capability table | `adapters/base.py` + one module per adapter | Keep the existing `Dialect` data shape until a replacement is proven. |
| `mycelium/sql/affinity.py` | SQLite rules | `adapters/sqlite/affinity.py` | Planner and executor imports stay stable during the move. |
| `mycelium/sql/pgwire.py` | PostgreSQL wire | `connectors/pgwire.py` | Wrap first; do not rewrite the packet code. |
| `mycelium/sql/mysql_wire.py` | MySQL wire | `connectors/mysql_wire.py` | Wrap first; keep prepared-statement behavior. |
| `mycelium/http_api.py` D1 handlers | mixed into generic HTTP | `connectors/d1_http.py` | Behavior and receipts must stay identical. |
| `integrations/vant/srv/mycelium-sidecar` | Vant-specific sidecar | `srv/` canonical contract, compatibility path retained | Do not break the existing sidecar command. |
| `integrations/vant/lib/adapters/` | host-side Vant adapter | unchanged | Vant's adapter term is host-side format conversion. |
| `integrations/vant/lib/connectors/` | host-side Vant connector | unchanged | Vant's connector term is host-side service integration. |

### Adapter shape

The exact names can change in AC1, but the boundary should be small:

```python
class Adapter:
    id: str
    version: int
    capabilities: dict[str, bool]

    def parse(self, sql: str, params): ...
    def coerce(self, value, column): ...
    def compare(self, left, right, column=None): ...
    def render_type(self, column) -> str: ...
    def error(self, sqlstate: str) -> Exception: ...
```

The adapter does not open sockets, read credentials, or decide which database
file to open.

### Connector shape

```python
class Connector:
    id: str
    version: int
    default_adapter: str

    def serve(self, db, adapter, principals, bindings, **options): ...
    def authenticate(self, handshake) -> Principal: ...
    def bind_schema(self, principal, database: str) -> SchemaBinding: ...
    def session(self, principal, binding, adapter) -> Session: ...
```

`Principal` and `SchemaBinding` are data objects owned by the connector:

```text
Principal(id, roles, scopes, auth_method)
SchemaBinding(database, schema, table, collection, key, vector, payload_map)
Session(connector, adapter, principal, binding, transaction, prepared)
```

The first slice may use a trust principal and one database per connector. That
is a placeholder, not a security claim.

### `/srv` and EFI

`/srv` is the process boundary for runtimes that should not be linked into the
main Python process. It is not a second engine.

The contract should have:

- `GET /health` returning `{ok, lang, contract, functions}`;
- `POST /call` with `{function, args}` and the token header for typed functions;
- `POST /stop` with the same token header for lifecycle;
- loopback-only binding;
- one token per process;
- bounded body, timeout, and output;
- a versioned function list;
- no arbitrary `eval` in a production surface.

The existing Python Vant sidecar is the first implementation to conform. A
Julia sidecar is the first optional second runtime. A typed EFI registry is the
preferred surface; a development-only `eval` may exist behind an explicit
local flag, never as a public endpoint.

Proposed layout:

```text
mycelium/srv/
  contract.py             # closed typed registry
  efi.py                  # built-in functions
srv/
  CONTRACT.md
  python/README.md        # points at the Vant sidecar compatibility path
  efi/
    README.md
    registry.py           # import shim for mycelium.srv
  julia/
    Project.toml
    src/MyceliumSidecar.jl
    bin/main.jl
    test/runtests.jl
```

`integrations/vant/srv/mycelium-sidecar` remains the compatibility path until
AC6 proves the canonical contract. A host may keep a thin wrapper; the process
contract lives in `srv/`.

### Julia sidecar

Julia is a plausible `/srv` runtime because this repository already carries
numerical kernels, codec experiments, and benchmark harnesses that benefit from
a second implementation for parity. It is not a reason to add a Julia
dependency to the package, and it does not own SQL or storage.

The first Julia spike should:

1. speak the `/srv` contract;
2. expose one typed function, not arbitrary code;
3. compare against a Python golden vector;
4. run only when Julia is installed;
5. report a measured result or a clean skip.

Candidate first functions, in order of preference:

- a top-k L2 kernel over a fixed vector set;
- a D4 or E8 encode/decode parity function;
- a lane-transform benchmark helper.

The spike is a no-go if it needs a Julia toolchain in the base install or if it
cannot match the Python/Rust result exactly.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| AC0 | Write this PRD, inventory the current files, and link it from the index | - | this file; `PRD_INDEX.md`; `labs/README.md` |
| AC1 | Add `adapters/` and `connectors/` packages, protocols, registries, and re-exports with no behavior change | AC0 | existing tests pass; import graph check |
| AC2 | Extract the D1 `/query` and `/execute` handler from `http_api.py` into `connectors/d1_http.py` | AC1 | `python -m experiments.sqlite_http_receipt` 8/8 |
| AC3 | Move SQLite affinity under `adapters/sqlite/` and keep planner/executor imports stable | AC1 | `tests/test_sqlite_affinity.py`; 36/36 SQLite corpus |
| AC4 | Wrap `pgwire.py` and `mysql_wire.py` as connectors without rewriting packet code | AC1 | `pg8000`; PyMySQL; Connector/Python; 9/9 + 6/6 receipts |
| AC5 | Add `experiments/connector_matrix.py` and a committed `labs/data/connector_matrix.json` | AC2-AC4 | matrix receipt; CI check |
| AC6 | Write `srv/CONTRACT.md` and make the existing Python sidecar conform | AC1 | sidecar contract test; existing 27 tests pass |
| AC7 | Add an optional Julia sidecar spike with one typed function | AC6 | golden-vector test or clean skip |
| AC8 | Define the typed EFI registry and reject arbitrary eval on the public surface | AC6 | negative test for `eval`; function registry test |
| AC9 | Update `AGENTS.md`, `docs/SQL.md`, and `TASKS.md` with the final boundaries | AC2-AC8 | docs check; task handoff |

## Acceptance evidence

The first slice is done when all of these pass:

```bash
python -m pytest -q
node --test tests/*.test.mjs
python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
python -m experiments.sqlite_http_receipt
python -m experiments.mysql_wire_receipt
python -m experiments.mysql_prepared_receipt
python -m experiments.connector_matrix
python scripts/check_docs.py
python scripts/check_release.py
git diff --check
```

And these remain true:

- PostgreSQL 75/75, MySQL 15/15, SQLite 36/36.
- D1 receipt 8/8; MySQL wire 9/9; prepared 6/6.
- `import mycelium` pulls no new optional runtime.
- The existing sidecar command still works.
- No `.sqlite` file is written or read.
- No Julia install is required for the base test suite.

## Risks

| Risk | Mitigation |
| --- | --- |
| Refactor churn breaks SQL behavior | AC1 is wrappers only; move one boundary at a time; keep all receipts |
| Over-abstraction creates a second parser | Adapter interface stays thin; `parser.py`/`executor.py` remain shared until a measured need |
| Connector and adapter responsibilities blur | Enforce the "must not own" table in review |
| Schema/principal work becomes a security claim | Keep trust-only documented; principal model is a seam, not auth |
| Julia adds packaging and CI weight | Optional extra; skip when absent; no base dependency |
| EFI becomes arbitrary code execution | Typed function registry; no public eval; loopback + token + bounds |
| Connector x adapter matrix explodes | Capability flags; fail closed; every pair needs a receipt |
| Host-side Vant terms collide with engine terms | Keep engine packages under `mycelium/sql/`; leave `integrations/vant` unchanged |

## Open questions

1. **EFI:** confirm the expansion and whether it is a typed function registry, a
   binary ABI, or something else. Until confirmed, AC8 is a spike, not a
   committed public API.
2. **`/srv` location:** should the canonical contract live at root `srv/` with
   the existing `integrations/vant/srv/` path retained as a compatibility
   wrapper, or should every host keep its own `srv/`?
3. **Julia first function:** is the first target a benchmark kernel, a codec
   parity check, or a lane transform? The PRD prefers a typed top-k or
   encode/decode function with a golden vector.
4. **Session scope:** is one database per connector enough for the first slice,
   or do we need multi-database sessions before AC5?
5. **HTTP connector shape:** is `http_api` one connector with multiple dialects,
   or two connectors (`http_api` and `d1_http`) with separate contracts?
6. **Principal timing:** do we add a principal object now with a trust-only
   implementation, or defer it until the auth lane?

## Handoff

- What changed: this PRD and the index links. No code has moved yet.
- Next unblocked task: AC1, the no-behavior-change scaffold.
- Do not touch: `parser.py`/`executor.py` internals, host-side Vant adapters and
  connectors, or the SQLite file-format no-go.
- Before stopping: update `TASKS.md`, `PRD_INDEX.md`, and `labs/README.md` if
  the boundary or order changes.

## Author checklist

- [x] Agent brief is filled in.
- [x] Goals are observable.
- [x] Non-goals include the likely wrong turns.
- [x] Work breakdown has dependencies and evidence.
- [x] Acceptance has a command or artifact.
- [x] Open questions are real decisions, not todos.
- [x] Linked from `PRD_INDEX.md` and `labs/README.md`.
- [ ] Added to `TASKS.md` when work starts.
