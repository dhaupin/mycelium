# PRD - adapters, connectors, and process bridges

**Version:** 0.5
**Status:** implemented for AC1-AC13 and the SQL adapter behavior extraction
**Owner:** unassigned
**Updated:** 2026-12-16
**Related:** [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md), [PRD_SQLITE.md](PRD_SQLITE.md), [PRD_ENGINE.md](PRD_ENGINE.md), [PRD_REPO.md](PRD_REPO.md), [docs/SQL.md](../docs/SQL.md), [docs/SUBAGENTS.md](../docs/SUBAGENTS.md), [DECISIONS.md](DECISIONS.md)

## Agent brief

- **Build:** engine-level `mycelium_ext/adapters/` and `mycelium_ext/connectors/`
  surfaces, with `mycelium_ext/srv/` as the process bridge. They are peers of the
  engine, not submodules of SQL.
- **Start here:** AC0 is this PRD and inventory. AC1-AC8 built the first SQL
  family. AC9 corrects the boundary: adapters and connectors move to the engine
  root and become family registries. AC11 retires the old `mycelium/sql/`
  package and absorbs it into those families. AC12 adds the public spec,
  JSON schemas, and guides that gate new adapter, connector, and `/srv`
  families. AC13 moves the three surfaces out of the core package into
  `mycelium_ext`, so `import mycelium` never loads extension code.
- **Do not:** fork `parser.py`, `planner.py`, or `executor.py` per dialect; add
  Julia to the base install or required CI; claim SQLite file-format
  compatibility; implement auth/TLS in the first slice; add a second storage
  engine; change host-side Vant adapters/connectors.
- **Done when:** SQL, SQLite, PostgreSQL, MySQL, and future surfaces are
  registered families under `mycelium_ext/adapters/` and `mycelium_ext/connectors/`;
  `mycelium/sql/` no longer exists; the connector-by-adapter matrix is
  committed; the D1, embedded, and SQLite affinity surfaces have named homes;
  a `/srv` contract test exists without a required Julia dependency; adapter,
  connector, and `/srv` manifests pass the committed schemas; and the core
  package has no import path to `mycelium_ext`.
- **Read next:** [docs/SQL.md](../docs/SQL.md) for the SQL family,
  [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md) for the SQL lane, and
  [PRD_SQLITE.md](PRD_SQLITE.md) for the SQLite/D1 boundary.

## Problem

SQL dialects will keep arriving, but SQL is not the only thing the engine will
speak. The first implementation put adapters and connectors under
`mycelium/sql/`. That was the wrong ownership boundary: it made SQL the parent
of every adapter and connector, so a future HTTP payload adapter, storage
adapter, or non-SQL protocol would either live under SQL or duplicate the
registry.

The engine needs two top-level extension surfaces, beside `mycelium_ext/srv/`:

- **adapters** for semantics and value handling;
- **connectors** for protocols, transports, principals, and sessions.

SQL, PostgreSQL, MySQL, SQLite, D1, and HTTP are then registered families
inside those surfaces. Adding another family must not edit the SQL family.

AC11 removes the old package. The SQL grammar, planner, catalog, executor,
types, and dialect table now live in `mycelium_ext/adapters/sql/`; the wire servers
and the SQL runner live in `mycelium_ext/connectors/sql/`. The old
`python -m mycelium.sql` command is now
`python -m mycelium_ext.connectors.sql`.

The current code still has honest mixed pieces:

- `mycelium_ext/adapters/sql/dialect.py` is a capability table, not a full adapter contract.
- `mycelium_ext/adapters/sql/parser.py`, `planner.py`, and `executor.py` call
  `SqlAdapter` behavior hooks. Direct `dialect.name` use remains only in error
  text.
- `mycelium_ext/adapters/sql/sqlite/affinity.py` holds SQLite affinity,
  storage-class comparison, and coercion used by `SQLiteAdapter`.
- `mycelium_ext/connectors/sql/pgwire_server.py` and `mycelium_ext/connectors/sql/mysql_wire_server.py` are protocol
  implementations that a connector wraps.
- D1 `/query` and `/execute` are SQL routes, but the HTTP server is a general
  connector surface.
- Sidecars live under `integrations/vant/srv/`, and `mycelium_ext/srv/` is the
  shared typed-function contract.

## Goals

1. Make `mycelium_ext/adapters/` a generic, extensible adapter registry. SQL is one
   family under `adapters/sql/`, not the owner of the package.
2. Make `mycelium_ext/connectors/` a generic, extensible connector registry.
   `pgwire`, MySQL, D1, embedded, and HTTP are registered surfaces; SQL is one
   family.
3. Keep `mycelium_ext/srv/` as the optional out-of-process runtime and typed EFI
   bridge.
4. Make the **connector x adapter matrix** explicit, tested, and receipted with
   namespaced ids.
5. Preserve every current SQL receipt and real-client test while the boundary
   moves.
6. Prove extension with a non-SQL registry test, not just documentation.

## Non-goals

- No second storage engine for SQL, SQLite, or a new connector.
- No SQLite `.sqlite`/`.sqlite3` file-format compatibility in this lane.
- No native `sqlite3` driver or file-format claim. `sql.embedded` is an
  in-process connector over MyceliumDB; D1 HTTP remains the remote surface.
- No authentication or TLS implementation in the first slice. Both wire doors
  stay trust-only and proxy-terminated until a separate auth lane.
- No arbitrary `eval` or public plugin execution in `/srv` or the registries.
- No Julia dependency in the base package, required CI, or normal install.
- No fork of `parser.py`, `planner.py`, or `executor.py` per dialect.
- No SQL Server, Oracle, DuckDB, BigQuery, or other dialect in this PRD.
- No multi-tenant principal store, row-level security, or multi-database
  sessions in the first slice.
- No changes to host-side `integrations/vant/lib/adapters/` or
  `integrations/vant/lib/connectors/`; those remain Vant's terminology.

## Scope

### Implementation status (2026-12-16)

AC1-AC13 are implemented:

- `mycelium_ext/adapters/` owns the generic `Adapter` contract, the registry, and
  family registration. `adapters/sql/` contains PostgreSQL, MySQL, and SQLite
  adapters plus the shared SQL family implementation: `dialect.py`, `types.py`,
  `parser.py`, `planner.py`, `catalog.py`, and `executor.py`. SQLite affinity
  lives at `adapters/sql/sqlite/affinity.py`.
- `mycelium_ext/connectors/` owns the generic `Connector`, `Principal`, `Binding`,
  `Session`, and `ConnectorSpec` contracts. `connectors/sql/` contains
  `pgwire`, `mysql_wire`, `d1_http`, `embedded`, the protocol servers
  `pgwire_server.py` and `mysql_wire_server.py`, the in-process connector
  `embedded.py`, and the SQL runner `__main__.py`. `connectors/http_api.py` is
  the adapter-agnostic HTTP API surface.
- `mycelium/sql/` is retired. Its engine internals moved to
  `mycelium_ext/adapters/sql/`; its wire implementations and CLI moved to
  `mycelium_ext/connectors/sql/`. The new command is
  `python -m mycelium_ext.connectors.sql`.
- AC13 separates the core and extension packages: adapters, connectors,
  `/srv`, validation, the HTTP API server, and the replica cluster live under
  `mycelium_ext/`; the core CLI loads extension commands lazily.
- `mycelium_ext/srv/` defines the typed `SrvRegistry`/EFI contract. The Python Vant
  sidecar serves `/call`, reports `srv_contract`, and exposes its function
  manifest.
- `python -m experiments.connector_matrix` writes
  `labs/data/connector_matrix.json`; `--check` guards it in tests.
- `srv/CONTRACT.md`, `srv/efi/`, `srv/python/`, and `srv/julia/` document and
  implement the process contract. The Julia sidecar is optional and mirrors
  `l2_topk`; it is not a base dependency or required CI path.
- AC12 adds `schemas/adapter.schema.json`, `schemas/connector.schema.json`, and
  `schemas/srv.schema.json`; runtime validation in the three base contracts;
  `scripts/check_extensions.py`; and the guides `docs/EXTENSIONS.md`,
  `docs/ADAPTERS.md`, `docs/CONNECTORS.md`, and `docs/SRV.md`.

The parser, planner, and executor call `SqlAdapter` methods for dialect
behavior. The adapter split does not make the engine dialect-free: the SQL
grammar still has one shared parser and one shared executor, and the adapter
selects the supported subset.

## Design

### Ownership

| Package | Owns | Does not own |
| --- | --- | --- |
| `mycelium_ext/adapters/` | Generic adapter contract, registry, families, and semantics | Sockets, auth, sessions, process lifecycle |
| `mycelium_ext/adapters/sql/` | SQL dialect table, parser, planner, catalog, executor, and SQL value types | Wire handshakes, principals, sessions |
| `mycelium_ext/connectors/` | Generic connector contract, registry, protocols, principals, bindings, sessions | SQL grammar, value coercion, storage |
| `mycelium_ext/connectors/sql/` | pgwire, MySQL wire, D1, embedded, protocol servers, and the SQL runner | SQL grammar or storage ownership |
| `mycelium_ext/srv/` | Typed sidecar functions and process bridge | SQL grammar, storage ownership, arbitrary code |
| `mycelium/store/` | Storage, WAL, snapshots, indexes | Protocol or dialect semantics |

### Terms

| Term | Meaning |
| --- | --- |
| **Adapter** | A named semantic surface in a family. It owns grammar/value behavior, coercion, comparison, error mapping, and capability flags. |
| **Adapter family** | A group of adapters with a shared contract. `sql` is the first family; `http`, `storage`, or `codec` can be added without editing SQL. |
| **Connector** | A protocol or transport surface: handshake, auth/principal, binding, session, transaction state, prepared statements, and wire metadata. |
| **Connector family** | A group of connectors with a shared contract. `sql` and `http` are the first families. |
| **Binding** | The generic mapping from a connector surface to an engine target. SQL uses `SchemaBinding`. |
| **Principal** | The authenticated identity and its roles/scopes. Both wire doors are trust-only today. |
| **Session** | Connector + adapter + principal + binding + transaction state + prepared statements. |
| **`/srv`** | Optional out-of-process runtime or sidecar. It owns process lifecycle, loopback transport, token checks, health, and a versioned function contract. |
| **EFI** | The external function interface exposed by `/srv`. EFI is a closed, typed function registry, never arbitrary code execution. |

### Canonical ids and aliases

Every adapter and connector has a namespaced id:

```text
adapter:   <family>.<name>      sql.postgres, sql.mysql, sql.sqlite
connector: <family>.<name>      sql.pgwire, sql.mysql_wire, sql.d1_http,
                                sql.embedded, http.api
```

Short aliases stay available for humans and existing commands:
`postgres`, `postgresql`, `pg`, `mysql`, `mariadb`, `sqlite`, `sqlite3`,
`pgwire`, `mysql_wire`, `d1`, `d1_http`, `embedded`, `local`,
`sqlite_embedded`, `http`, and `http_api`.

The registry is open for in-process extension:

```python
from mycelium_ext.adapters import Adapter, register_adapter
from mycelium_ext.connectors import Connector, ConnectorSpec, register_connector
```

Registration is explicit Python. There is no dynamic import from user data, no
`eval`, and no public plugin execution.

### Connector x adapter matrix

The matrix is the product contract. A pair is supported only when it has a
connector test and a corpus or real-client test.

| Connector | Adapter | Current status | Evidence |
| --- | --- | --- | --- |
| `sql.pgwire` | `sql.postgres` | live | `pg8000`; 87/87 corpus |
| `sql.mysql_wire` | `sql.mysql` | live | PyMySQL; Connector/Python; 85/85 corpus; 9/9 + 6/6 wire receipts |
| `sql.d1_http` | `sql.sqlite` | live | 55/55 corpus; 16/16 D1 receipt; atomic batches; multi-table foreign keys |
| `sql.embedded` | `sql.sqlite` | live | in-process connector; `tests/test_sql_embedded.py`; no network |
| `http.api` | `sql.postgres`, `sql.mysql`, `sql.sqlite` | partial | `/v1/query` dialect flag; read-only `/rest/v1/{table}`; `tests/test_postgrest.py`; no real-client matrix |
| `sqlite_file` | `sql.sqlite` | not built | explicit no-go; SQLite file format, not dialect/API |

A connector may serve more than one adapter. An adapter may run over more than
one connector. The registry must not encode a 1:1 assumption.

### Layout

```text
mycelium_ext/
  adapters/
    __init__.py           # ADAPTERS, register_adapter, get_adapter, families
    base.py               # generic Adapter
    sql/
      __init__.py         # SQL_ADAPTERS, aliases, get_sql_adapter
      base.py             # SqlAdapter(Adapter) + Dialect
      dialect.py          # SQL dialect capability table
      errors.py           # SQL error helpers
      types.py            # SQL value and PostgreSQL OID types
      parser.py           # shared SQL grammar
      planner.py          # shared SQL planner
      catalog.py          # SQL catalog over the store
      executor.py         # shared SQL engine
      postgres.py
      mysql.py
      sqlite/
        __init__.py
        affinity.py
  connectors/
    __init__.py           # CONNECTORS, register_connector, get_connector
    base.py               # Connector, Principal, Binding, Session, ConnectorSpec
    values.py             # JSON-safe helpers shared by HTTP connectors
    http_api.py           # adapter-agnostic HTTP API connector
    http_api_server.py    # stage-2 JSON HTTP server
    http_replicas.py      # read-only HTTP replica cluster
    sql/
      __init__.py         # SQL_CONNECTORS, aliases
      base.py             # SchemaBinding
      pgwire.py           # PgWireConnector + PgServer export
      pgwire_server.py    # PostgreSQL packet implementation
      mysql_wire.py       # MySqlWireConnector + MySqlServer export
      mysql_wire_server.py # MySQL packet implementation
      d1_http.py          # D1-style HTTP connector
      embedded.py         # in-process SQLite-dialect connector
      __main__.py         # python -m mycelium_ext.connectors.sql
  srv/
    __init__.py
    contract.py           # closed typed registry
    efi.py                # built-in functions
srv/                      # process contract and language implementations
  CONTRACT.md
  efi/
  python/
  julia/
```

The core `mycelium/` package holds the DB, store, codecs, and engine; it has no
`adapters`, `connectors`, or `srv` submodules. `parser.py`, `planner.py`, and
`executor.py` live in `mycelium_ext/adapters/sql/`. The SQL family owns grammar
and execution; the connector family wraps it and does not fork the parser.

### Generic adapter shape

```python
@dataclass(frozen=True)
class Adapter:
    id: str                 # sql.postgres
    version: int
    family: str             # sql
    capabilities: Mapping[str, bool]
    metadata: Mapping[str, Any]

    def supports(self, capability: str) -> bool: ...
    def describe(self) -> dict: ...
```

A family adds its own runtime object. SQL adds `SqlAdapter` with a `Dialect`:

```python
@dataclass(frozen=True)
class SqlAdapter(Adapter):
    dialect: Dialect
```

The generic adapter does not open sockets, read credentials, or decide which
database file to open.

### Generic connector shape

```python
class Connector:
    spec: ConnectorSpec

    def create_server(self, engine, host, port, **options): ...
    def session(self, principal, binding, adapter=None) -> Session: ...
```

`Principal` and `Binding` are generic data objects:

```text
Principal(id, roles, auth)
Binding(kind, target, options)
Session(connector, adapter, principal, binding, transaction, prepared)
```

SQL adds `SchemaBinding(database, table, collection, key, vector, payload)` in
`mycelium_ext/connectors/sql/base.py`. Other families add their own binding types.
A binding must expose `describe()` so session metadata stays JSON-safe.

The first slice uses a trust principal and one database per connector. That is
a placeholder, not a security claim.

### `/srv` and EFI

`/srv` is the process boundary for runtimes that should not be linked into the
main Python process. It is not a second engine.

The contract has:

- `GET /health` returning `{ok, lang, contract, functions}`;
- `POST /call` with `{function, args}` and the token header for typed functions;
- `POST /stop` with the same token header for lifecycle;
- loopback-only binding;
- one token per process;
- bounded body, timeout, and output;
- a versioned function list;
- no arbitrary `eval` in a production surface.

The Python Vant sidecar is the first implementation to conform. The Vant
connector adds `callAsync(functionName, args)`. A Julia sidecar is the first
optional second runtime. A typed EFI registry is the preferred surface; a
development-only `eval` may exist behind an explicit local flag, never as a
public endpoint.

### Julia sidecar

Julia is a plausible `/srv` runtime because this repository already carries
numerical kernels, codec experiments, and benchmark harnesses that benefit from
a second implementation for parity. It is not a reason to add a Julia
dependency to the package, and it does not own SQL or storage.

The first Julia spike:

1. speaks the `/srv` contract;
2. exposes one typed function, not arbitrary code;
3. compares against a Python golden vector;
4. runs only when Julia is installed;
5. reports a measured result or a clean skip.

The current spike exposes `l2_topk` over a fixed vector set. It is a no-go if it
needs a Julia toolchain in the base install or cannot match the Python result.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| AC0 | Write this PRD, inventory the current files, and link it from the index | - | this file; `PRD_INDEX.md`; `labs/README.md` |
| AC1 | Add the first adapter and connector packages with no behavior change | AC0 | existing tests pass; import graph check |
| AC2 | Extract the D1 `/query` and `/execute` handler from `http_api.py` | AC1 | `python -m experiments.sqlite_http_receipt` 16/16 |
| AC3 | Move SQLite affinity under the SQL adapter | AC1 | `tests/test_sqlite_affinity.py`; 55/55 SQLite corpus |
| AC4 | Wrap `pgwire.py` and `mysql_wire.py` as connectors without rewriting packet code | AC1 | `pg8000`; PyMySQL; Connector/Python; 9/9 + 6/6 receipts |
| AC5 | Add `experiments/connector_matrix.py` and a committed receipt | AC2-AC4 | matrix receipt; CI check |
| AC6 | Write `srv/CONTRACT.md` and make the Python sidecar conform | AC1 | sidecar contract test |
| AC7 | Add an optional Julia sidecar spike with one typed function | AC6 | golden-vector test or clean skip |
| AC8 | Define the typed EFI registry and reject arbitrary eval | AC6 | negative test for `eval`; registry test |
| AC9 | Correct the ownership boundary: move adapters and connectors to the engine root, namespace ids, and make SQL a family | AC1-AC8 | `tests/test_connectors.py`; `tests/test_connector_matrix.py`; matrix receipt |
| AC10 | Update `AGENTS.md`, `docs/SQL.md`, `TASKS.md`, and the PRD with the final boundaries | AC2-AC9 | docs check; task handoff |
| AC11 | Retire `mycelium/sql/`: move grammar, planner, catalog, executor, types, and dialect into `adapters/sql/`; move wire servers and the runner into `connectors/sql/`; remove the old package | AC9-AC10 | `python -m pytest -q`; all SQL corpora and receipts; `python -m mycelium_ext.connectors.sql --help`; no `mycelium/sql/` imports |
| AC12 | Publish the adapter, connector, and `/srv` specs, JSON schemas, and guides; validate manifests at registration and in CI | AC9-AC11 | `python scripts/check_extensions.py`; `tests/test_extension_contracts.py`; docs check |
| AC13 | Separate the core and extension packages: move adapters, connectors, `/srv`, validation, the HTTP API server, and the replica cluster into `mycelium_ext`; make the core CLI import extension commands lazily | AC11-AC12 | `tests/test_sql_layout.py` boundary test; full Python, Node, and sidecar suites; `python -m mycelium_ext.connectors.sql --help` |

## Acceptance evidence

The slice is done when all of these pass:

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
python -m experiments.connector_matrix --check
python -m mycelium_ext.connectors.sql --help
python scripts/check_extensions.py
python scripts/check_docs.py
python scripts/check_release.py
git diff --check
```

And these remain true:

- PostgreSQL 87/87, MySQL 85/85, SQLite 55/55.
- D1 receipt 16/16; MySQL wire 9/9; prepared 6/6.
- `import mycelium` pulls no new optional runtime and does not import
  `mycelium_ext`.
- The existing sidecar command still works.
- No `.sqlite` file is written or read.
- No Julia install is required for the base test suite.
- A non-SQL adapter and connector can be registered without editing SQL.
- `mycelium/sql/` does not exist, and `python -m mycelium_ext.connectors.sql` is the
  SQL runner.
- Every built-in adapter, connector, and `/srv` manifest passes its committed
  schema, and an invalid manifest fails at construction or registration.
- `mycelium/` has no `adapters`, `connectors`, `srv`, `http_api`, or
  `http_replicas` submodules; those live under `mycelium_ext/`.

## Risks

| Risk | Mitigation |
| --- | --- |
| Refactor churn breaks SQL behavior | Move one boundary at a time; keep all receipts |
| Over-abstraction creates a second parser | Adapter interface stays thin; `parser.py`/`executor.py` remain shared until a measured need |
| Connector and adapter responsibilities blur | Enforce the ownership table in review |
| SQL leaks back into the generic packages | SQL lives only in `adapters/sql/` and `connectors/sql/`; `mycelium/sql/` is removed, and generic modules must not import either family |
| Schema/principal work becomes a security claim | Keep trust-only documented; principal model is a seam, not auth |
| Julia adds packaging and CI weight | Optional extra; skip when absent; no base dependency |
| EFI becomes arbitrary code execution | Typed function registry; no public eval; loopback + token + bounds |
| Connector x adapter matrix explodes | Capability flags; fail closed; every pair needs a receipt |
| Host-side Vant terms collide with engine terms | Keep engine packages under `mycelium_ext/adapters` and `mycelium_ext/connectors`; leave `integrations/vant` unchanged |
| Schemas drift from the runtime manifests | Generate the manifests from the runtime objects and gate them in CI with `scripts/check_extensions.py` |

## Open questions

1. **EFI ABI:** keep JSON typed functions, or add a binary ABI for high-volume
   kernels? JSON remains the only committed public surface.
2. **Session scope:** is one database per connector enough for the first slice,
   or do we need multi-database sessions before the next connector family?
3. **Principal timing:** do we add a real principal store now, or defer it until
   the auth lane? The current model is trust-only.
4. **SQL branch extraction:** resolved. Parser, planner, and executor call
   `SqlAdapter` hooks; `dialect.name` remains only in error text.
5. **Additional families:** should the next adapter family be HTTP payloads,
   storage backends, or codec formats? The registry is ready for any of them.

## Handoff

- What changed: AC1-AC13 and the SQL adapter behavior extraction are
  implemented. The core `mycelium` package owns the DB, store, codecs, and
  engine. The optional `mycelium_ext` package owns
  adapters, connectors, `/srv`, validation, the JSON HTTP server, and the
  replica cluster. `import mycelium` never imports `mycelium_ext`; the core CLI
  loads `serve-http` lazily. SQL is a family under `adapters/sql/` and
  `connectors/sql/`. The three extension surfaces have specs, JSON schemas,
  runtime validation, guides, and a CI gate.
- Next unblocked task: none in this PRD. The compatibility lane has no active
  gate; keep the extension boundary, schemas, and matrix receipt green.
- Do not touch: `parser.py`/`executor.py` internals beyond adapter extraction,
  host-side Vant adapters and connectors, or the SQLite file-format no-go.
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
- [x] AC11 records the retirement of `mycelium/sql/`.
- [x] AC12 records the extension schemas, guides, and gate.
- [x] Added to `TASKS.md` when work starts.
