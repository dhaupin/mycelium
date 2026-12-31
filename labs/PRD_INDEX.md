# PRD index

**Status:** active
**Updated:** 2026-12-24
**Purpose:** entry point for agents and humans. Pick one PRD, respect its gates,
and leave the repo with evidence.

## How to use this index

1. Read this page.
2. Read the agent brief at the top of the chosen PRD.
3. Check the PRD is not blocked.
4. Add the task to `TASKS.md` before editing code.
5. Implement the smallest slice that satisfies the acceptance evidence.
6. Update `TASKS.md`, the PRD, and any ADR before stopping.
7. Stop at a gate. Do not cross a no-go to make a demo work.

If two PRDs disagree, the more specific PRD wins for its scope, and the conflict
goes into `DECISIONS.md`.

For a codec or lane idea, do not start from a PRD. Start with
[../docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md): it gives the two
tracks (lane result on a registered codec, or a codec proposal), the exact
commands, and the review path.

## Order

| Order | PRD | Builds | Status | Depends on | Start here |
| --- | --- | --- | --- | --- | --- |
| 0 | [PRD.md](PRD.md) | product contract and release bar | active | - | package quality bar |
| 0b | [PRD_REPO.md](PRD_REPO.md) | monorepo layout, `web/` root, OSS readiness | active; R0/R1/R4/R5 done; R2/R3 are structural and deferred, not feature gaps | - | no active R2/R3 feature gap; revisit when a second JS or SQL host exists |
| 1 | [PRD_ENGINE.md](PRD_ENGINE.md) | shared core contract, then Rust byte core | active; Phases 0-3 done, Phase 4 deferred | PRD.md | Phase 5 only after a measured need |
| 2 | [PRD_COMPATIBILITY.md](PRD_COMPATIBILITY.md) | PostgreSQL SQL + `pgwire`; MySQL grammar and wire; SQLite/D1; PostgREST-style HTTP stage 2 | active; C0-C9, T230-T233, T237-T239, T241, T246, T247-SQL, and T249-SQL passes done; T231 tunes the shared executor; C6 PostgREST-style read slice shipped; MySQL grammar, wire, prepared statements, metadata surface, and SQLite SQ0-SQ22 shipped | engine contract | no active SQL compatibility gate; conformance receipt `labs/data/sql_conformance.json` |
| 2b | [PRD_CONNECTORS.md](PRD_CONNECTORS.md) | engine-level adapters, connectors, connector x adapter matrix, `/srv` and typed EFI bridges | AC1-AC13 implemented; SQL adapter behavior extraction done | PRD_COMPATIBILITY + PRD_SQLITE | no active connector gate; keep schemas and the matrix receipt green |
| 2c | [PRD_SQL_LANES.md](PRD_SQL_LANES.md) | one dialect surface across execution engines: semantics as `Dialect` fields, corpus `semantics`/`execution` tags, a shared plan, shadow parity | proposed; SL1-SL3 unblocked and Python-only; SL4-SL5 need a second-engine decision | PRD_COMPATIBILITY + PRD_CONNECTORS | SL1 allowlist coverage sweep |
| 3 | [PRD_RUNTIMES.md](PRD_RUNTIMES.md) | packaging, local/server/serverless read/browser/site operations, sharding | active; packaging, local/server, shards with parallel fanout, and remote reads shipped | engine Phase 3 | R6 writable serverless research or R7 site/operations pilot |
| 3b | [PRD_SCALE.md](PRD_SCALE.md) | scale tiers, external benchmarks, p99/QPS, reliability gates | active; S0-S6 first slices measured, including true SIFT 10M, bounded parallel fanout (T233-T236), bounded product search (T240), and the T228 24-hour soak | S0-S6 | S7 site/operations pilot |
| 4 | [PRD_FEATURES.md](PRD_FEATURES.md) | differentiated features | active; lane visibility, MYCS4 range reads, query budgets, branches, community dogfood with an open roster/ballot/vote flow, and browser arena shipped; remaining candidates open | engine Phase 2/3 | next feature review |
| 5 | [PRD_SERVERLESS_WRITES.md](PRD_SERVERLESS_WRITES.md) | managed single-writer serverless writes | proposed; decisions needed | runtimes + engine | S0 decisions |
| 6 | [PRD_SQLITE.md](PRD_SQLITE.md) | SQLite dialect and D1-style HTTP, active pipeline lane | active; SQ0-SQ22 done; 70/70 corpus passes; D1 HTTP and in-process connectors live; functional PRAGMA/FK semantics and composite keys; 0 planned / 22 implemented / 10 unsupported | shared SQL core | no active SQLite gate; contract in [PRD_SQLITE_PRAGMAS.md](PRD_SQLITE_PRAGMAS.md) |
| 7 | [PRD_LIVE_DOCS.md](PRD_LIVE_DOCS.md) | live stats frames and docs freshness hooks across root docs, docs site, labs, and the web | active; F1-F5 and follow-up frames F7-F11 done (lanes, SQL, durability, scale, releases; docs index; SVG badge); F6 moved to PRD_CODEC_STATUS.md | PRD.md; PRD_CODEC_STATUS.md | no unblocked task; F6 moved to PRD_CODEC_STATUS.md |
| 8 | [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md) | declared codec lane status, multiple frontrunners, and public promotion records not tied to GitHub | proposed; status tree and receipt shape need dhaupin/tresridge review | PRD.md; PRD_LIVE_DOCS.md | C1 review with dhaupin and tresridge |
| 9 | [PRD_ENCRYPTION.md](PRD_ENCRYPTION.md) | opt-in `MYCE1` sealed artifacts: chunked AEAD, key wrapping, airgapped receipts, client-side search | proposed; T322-CRYPTO-HP1PV wrote the contract, no code yet; shares adopt the `dhaupin/vant` horcrux shard record | PRD.md + engine (native wheel) | E1, `crates/mycelium-core/src/crypto.rs` |
| 10 | [PRD_GAMES.md](PRD_GAMES.md) | world/tick/action contract for game engines and real-time apps, Godot slice, C ABI | proposed; T323-GAMES-8XSVV wrote the contract, no code yet; Synmergia is on Godot 4.7.2 and the C ABI is specified | PRD.md + branches/changefeed/transactions | G1, `mycelium/world.py` |
| 11 | [PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md) | codec discovery contribution loop: fixed profiles, CLI, verifier, scaffold, arena proposals, ideas archive, issue triage, browser builder | active; follow-ups 1-8 shipped; follow-up 9 intentionally not started | PRD.md; docs/CODEC_PROPOSALS.md | [CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md) and the PRD work breakdown; item 9 waits for four real confirmed seats |

Voice and audience guidance is cross-cutting: [USER_FLOWS.md](USER_FLOWS.md)
defines the hobbyist, developer, and agent lanes, the shared marketing starter,
and the language ladder. Page claim and stale-copy rules live in
`packs/public/mycelium-content/index.mjs`; prose rules come from the shipped
prose pack.

## Current next action

Two proposed lanes have a written contract and no code yet, both opened
2026-12-21: [PRD_ENCRYPTION.md](PRD_ENCRYPTION.md) (opt-in `MYCE1` sealed
artifacts; first task E1) and [PRD_GAMES.md](PRD_GAMES.md) (world/tick/action
contract for game engines and real-time apps; first task G1, with Synmergia as
the first consumer). Neither changes a default, and neither is blocked.

Codec discovery follow-ups 1-8 are shipped; the contract and evidence map are
in [PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md). A person or an agent who
wants to test a lane or propose a new codec starts with
[../docs/CODEC_PROPOSALS.md](../docs/CODEC_PROPOSALS.md). Follow-up 9
(community seat collection and ballots) is intentionally not started: it waits
for four real confirmed seats. Do not invent seats, aliases, ballots, voters,
or votes.

T217-T219 closed the release lane; T220-T223 closed the SQL compatibility lane,
and T230 completes the shared dialect surface (`INSERT ... SELECT`,
`UNION`/`INTERSECT`/`EXCEPT`, `WITH RECURSIVE`, and read-only views in
PostgreSQL, MySQL, and SQLite).
T224 opened T42/T52 roster collection, and T225 recorded a
single-maintainer decision to keep 6+5. T226 adds the optional graph lane,
batch search, and larger IVF lists. T229 measures graph efficiency profiles on
true SIFT 10M (M8, M12, and M16). T227 adds the chained GitHub-hosted 24-hour
soak workflow, and T228 completed the 24-hour soak gate run (`49800274737`).
T233-ROUTING rejects 32-shard vector routing on true SIFT 1M and adds
`index_nprobe`; T234 measures bounded parallel shard fanout; T235 ships
`search_workers` and read-only `load_vectors=False`; T236 measures the product
`ShardedDB` path; T240 adds bounded `ShardedSearch`. T237-T239 add the SQL
compatibility rounds, PostgreSQL table functions and LATERAL joins, and MySQL
`JSON_TABLE`; T241 adds dialect string aggregates; T246 pushes join-side
predicates into the payload index; T247-SQL adds bounded left-value join-key
pruning, and T249-SQL adds filtered-right-side join-key pruning. No SQL
compatibility gate is open; T228 completed the 24-hour soak
gate (`49800274737`), and the next product gate is the S7 site/operations
pilot.

**The current release is tagged (T163).** The tag is pushed at `a92c88e`;
release run `49229716769` is green; npm, PyPI, native PyPI (four wheels), and
crates.io publish it. T164/T165 close the direct 1M p99 and streaming
confirmations, T166 closes 1M service tuning, T210 closes the D1/HTTP
multi-table foreign-key gap, and T211 records a true SIFT 10M probe. The
bootstrap upload stays untagged.

The S5 24-hour soak gate is complete (T228, run `49800274737`; receipt
`labs/data/t228_soak_24h.json`). The next product gate is the S7 site/operations
pilot. S3's true SIFT 10M probe and bounded fanout are measured
(T211/T213/T216/T226/T229/T234/T236); only a durable-host repeat is open. The
S7 site runbook and pilot plan are in `docs/SITE.md`; the pilot still needs a
durable host. T42/T52 recorded a
single-maintainer decision on 2026-12-16: keep packed-residual-e8 6+5. Roster
collection is open at `/community` with 0 of 4 seats confirmed; no community
ballot is open, and `binding` is true for that maintainer decision, not for a
vote. The C1 store runs the record set on MyceliumDB and exports a read-only
`MYCS3` snapshot; the page collects nominations and ballots through prefilled
GitHub issues. The `lane_vote_nomination` template stays open for a future
four-seat vote.

T220-T223 are done: shared schema migration, MySQL corpus expansion, the
PostgREST-style read slice, and unsupported manifests with cross-dialect
conformance. T230 is done: `INSERT ... SELECT`, `UNION`/`INTERSECT`/`EXCEPT`,
`WITH RECURSIVE`, and read-only views work across PostgreSQL, MySQL, and
SQLite. T231 tunes the shared SQL executor without adding dialect syntax:
cached key order, payload-built scan rows, hash-bucket equi-joins and join
counts, faster aggregate paths, equality pushdown, and qualified-column
resolution across joins and CTEs; duplicate bare columns raise `42702`. C6 is
decided; Supabase platform parity is deferred.

C5 is done: pgwire connections now support `BEGIN`/`COMMIT`/`ROLLBACK`,
savepoints, staged reads, abort status, and exact transaction-local vector
search. The HTTP query endpoint stays stateless. The dialect corpus is shipped:
`sql/corpus/postgres/corpus.json` runs 127 cases with
`python -m experiments.sql_corpus`, and `pg8000` connects as a real client in
the dev test lane. C4 joins, derived tables, recursive CTEs, set operations,
`INSERT ... SELECT`, scalar/correlated/`IN`/`EXISTS` subqueries, and the
`pg_catalog` namespace/class/attribute/type/tables/index/constraint/indexes
views are live, including primary-key index rows in `pg_class`, and
`INSERT`/`UPDATE`/`DELETE` support `RETURNING`. The MySQL grammar adapter is
live with a 107-case corpus
at `sql/corpus/mysql/corpus.json`; it runs with
`python -m experiments.sql_corpus --dialect mysql`. The MySQL wire door is live
in `mycelium_ext/connectors/sql/mysql_wire_server.py`: handshake v10, trust auth, text and binary
results, prepared statements, `COM_FIELD_LIST`, `SHOW VARIABLES`/`COLUMNS`,
`@@variables`, and SQLSTATE-to-MySQL error numbers. PyMySQL and MySQL
Connector/Python connect in the dev test lane;
`python -m experiments.mysql_wire_receipt` passes 9/9 and
`python -m experiments.mysql_prepared_receipt` passes 6/6. TLS terminates at a
trusted proxy. SQLite/D1 SQ0-SQ22 are done:
`sql/corpus/sqlite/corpus.json` has 70 cases and 202 steps, and
`python -m experiments.sql_corpus --dialect sqlite` passes 70/70. The dialect
supports `?` parameters, `LIMIT offset, count`, `CASE`, `typeof`,
`INSERT OR REPLACE`, `ON CONFLICT`, `CREATE TABLE [IF NOT EXISTS]`,
`DROP TABLE [IF EXISTS]`, `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, `ALTER TABLE ... RENAME`,
`WITHOUT ROWID`, `AUTOINCREMENT`, JSON1 operators, window functions,
savepoints, `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`, and
the documented `PRAGMA` set. The D1-style `POST /query` and
`POST /execute` endpoints are live in `mycelium_ext/connectors/http_api_server.py`; their receipt is
`labs/data/sqlite_http_receipt.json` (16/16, including multi-table foreign
keys). SQ5 adds dynamic affinity, SQLite-shaped `EXPLAIN QUERY PLAN`, and
`RETURNING` coverage; SQ7 makes D1 batches atomic, views and triggers are supported,
`sql.embedded` provides the in-process connector, and `ATTACH DATABASE` reads
and writes another Mycelium snapshot. SQ12 adds durable documented `PRAGMA`
setters; SQ13-SQ16 make
`journal_mode`, `synchronous`, and `foreign_keys` functional and add
multi-table storage for foreign keys. The plan carries 0 planned features, 22
implemented features, and 10 unsupported items.

The site and docs cutover is complete: coreforge 1.11.3 builds 30 routes from
`site.config.js` + `web/src` + `web/public`, and docs deploy to
`https://docs.creadev.org/mycelium`. R0, R1, R4, and R5 are done. R2 (Node
workspace) and the `mycelium-sql` crate are structural items, not missing Node
or SQL features. The Node API/CLI/npm package and the Python SQL engine,
corpora, pgwire, MySQL wire, and SQLite/D1 lanes are shipped. Revisit R2 when a
second JS package starts and R3 when a second SQL host needs the shared parser
and planner.

The scale contract is in [PRD_SCALE.md](PRD_SCALE.md). S0-S6 are measured, with S4
complete, including FAISS, pgvector, and Qdrant baselines, 1M/10M receipts, and
a true SIFT 10M probe (T211/T213/T216/T226/T229), bounded product fanout
(T234-T236), bounded product search (T240), and the completed T228 24-hour soak
(`49800274737`). S7 still needs a
durable host and a real pilot. Do not turn a
named-corpus receipt into a universal million-scale, competitor-parity, or
safety-certification claim.

B1 is shipped: `/bench` runs fixed local workloads and offers an explicit
opt-in aggregate report that opens a GitHub issue form, never an automatic
upload or a substitute for S1/S2.

## Gates

| Gate | Status | Pass condition | If it fails |
| --- | --- | --- | --- |
| Engine Phase 2 | passed; browser WASM is a no-go | Rust core matches Python bytes and is not slower than the JS codec | keep Python/JS, record no-go |
| SQL native compatibility | L0/L2, `pgwire`, the 127-case Postgres corpus, the 107-case MySQL grammar corpus, the 70-case SQLite corpus, 15/15 shared cross-dialect cases, the 9-case MySQL text wire receipt, and the 6-case prepared/metadata receipt pass; DDL, upserts, JSON1, window functions, index/constraint catalogs, `RETURNING`, recursive CTEs, set operations, `INSERT ... SELECT`, LATERAL, table functions, JSON_TABLE, string aggregates, and prepared statements pass; TLS is proxy-only | `pgwire`, `pg_catalog`, `information_schema`, joins, subqueries, CTEs, and real MySQL clients pass | call it "Postgres-style and MySQL-wire SQL", not native |
| Serverless writes | proposed; decisions needed | durable commit, idempotency, lease fencing, crash tests | do not ship writable serverless |
| SQLite lane | active; SQ0-SQ22 done | documented subset passes corpus; D1 HTTP and in-process connectors; atomic batches; views, triggers, ATTACH, functional PRAGMA policy, foreign keys, multi-table storage, table/column rename, and recursive trigger control; no file-format claim | ship dialect only, or defer |
| Packaging | passed; Rust is optional | install works without a Rust/C compiler | fix packages before release |
| Scale claim | 1M/10M receipts exist, including true SIFT 10M; 24 h soak complete (T228) and S7 pilot open | S1 report + baseline table + reliability gates | do not publish a universal million-scale or competitor claim |
| Community layer | C1 done; roster collection open at `/community` (0/4 seats); T42/T52 maintainer decision recorded, no community vote | C1 stores the record set in MyceliumDB and exports a read-only snapshot; the page collects nominations and ballots through prefilled GitHub issues; ballots open after four real seats are confirmed | do not launch on a second database, ad hoc KV, aliases, or same-owner accounts |
| Codec discovery | follow-ups 1-8 shipped; follow-up 9 blocked on four real seats | data-only bench/verify/submit, fixed profiles, scaffold/parity gate, arena transform/fit, `/ideas`, issue triage, `/lab` custom lane with matching Python hashes | do not invent seats, ballots, votes, or results; do not execute submitted JSON |
| Browser field reports | B1 shipped | B1 is opt-in, aggregate-only, labeled `field`, and has no raw vectors, keys, IDs, IPs, or full UA | do not auto-upload or use field data as a scale claim |

## Definition of ready

A PRD is ready to start when:

- its agent brief is filled in;
- dependencies are satisfied or explicitly waived;
- the first task has a test or artifact;
- no open question blocks the first slice;
- the task is in `TASKS.md`.

## Definition of done

A PRD slice is done when:

- acceptance evidence is committed;
- tests pass in CI;
- docs and ADRs match the code;
- `TASKS.md` has the next unblocked task;
- no no-go was crossed silently.

## Lanes

- **Repo:** `PRD_REPO.md`. Monorepo layout, `web/` root, OSS files.
- **Engine:** `PRD_ENGINE.md`. Shared bytes, bindings, conformance.
- **Compatibility:** `PRD_COMPATIBILITY.md`. PostgreSQL `pgwire`, then MySQL
  grammar and wire; the read-only PostgREST-style HTTP stage 2 slice is shipped
  and Supabase platform parity is deferred.
- **SQLite:** `PRD_SQLITE.md`. Active pipeline lane alongside PostgreSQL and
  MySQL. SQ0-SQ22 are done, including functional `PRAGMA` semantics and
  foreign-key enforcement. The corpus passes 70/70, `ATTACH DATABASE` reads
  and writes another Mycelium snapshot, and D1 `/query`/`/execute` are live.
  The durable PRAGMA/FK contract is `PRD_SQLITE_PRAGMAS.md`.
- **Connectors/adapters:** `PRD_CONNECTORS.md`. Engine-level adapter and
  connector registries, with SQL as one family, the connector x adapter matrix,
  and optional `/srv` sidecar/EFI bridges. AC1-AC13 are implemented; the matrix
  receipt is `labs/data/connector_matrix.json`. The core `mycelium` package does
  not import the optional `mycelium_ext` package. The public specs, schemas, and
  guides are `docs/EXTENSIONS.md`, `docs/ADAPTERS.md`, `docs/CONNECTORS.md`,
  `docs/SRV.md`, and `schemas/`; the gate is
  `python scripts/check_extensions.py`.
- **Runtimes:** `PRD_RUNTIMES.md`. Packages, local/server/serverless read,
  browser, and site/operations.
- **Scale:** `PRD_SCALE.md`. Tiers, external benchmarks, p99/QPS, reliability.
- **Serverless writes:** `PRD_SERVERLESS_WRITES.md`. Decisions before code.
- **Live docs:** `PRD_LIVE_DOCS.md`. Generated stats frames rendered through islands and hooks on the web, docs site, root docs, and labs, so current stats come from receipts instead of typed prose. The frames are read-only from committed receipts with a `--check` freshness gate; the lanes, SQL, durability, scale, and releases frames are live.
- **Codec search and submission:** `CODEC_SEARCH.md` is the framing and idea list; the practical path is `../docs/CODEC_PROPOSALS.md`. Codec proposals are data-only and never change a default.
- **Codec discovery:** `PRD_CODEC_DISCOVERY.md`. Follow-ups 1-8 add fixed profiles, `mycelium lane bench/submit/verify`, the reproduction verifier, codec scaffold and parity gate, arena transform/fit proposals, the `/ideas` hypothesis and negative-results archive, safe issue JSON triage, and the `/lab` custom lane builder. Follow-up 9 stays blocked until four real community seats exist.
- **Codec status:** `PRD_CODEC_STATUS.md`. Proposed lane for declared `frontrunner` and `deprecated` status, multiple concurrent frontrunners with profiles, and public promotion records that do not depend on GitHub. Starts with review of the status tree and receipt shape by dhaupin and tresridge.
- **Features:** `PRD_FEATURES.md`. Differentiators after the core is stable.
- **Encryption:** `PRD_ENCRYPTION.md`. Opt-in sealed artifacts (`MYCE1`) for
  stolen media (T1) and untrusted hosts (T2). Chunked AEAD keeps `MYCS4` range
  reads; the host stays a dumb blob store and search is client-side. SSE,
  convergent encryption, plaintext routing, and any default change are
  non-goals. First task E1. Shares use Vant's horcrux shard record shape, so a
  Vant carrier (`svg`, `qr`, `stone`, `json`, `nsc9`) can carry a paper share of
  a sealed artifact; carriers stay Vant's layer.
- **Games:** `PRD_GAMES.md`. Six nouns (world, tick, action, heartbeat,
  checkpoint, replay) over `BranchStore`, `ChangeFeed`, `Transaction`, and
  `MYCS4` packs. Synmergia is the first consumer. Not an ECS and not netcode;
  the receipt measures the real-time boundary. First task G1. Synmergia is on
  Godot 4.7.2, so the demo pins 4.7 and the C ABI is the path for Unity and
  Unreal.

## No-go list

These are not allowed without a new ADR:

- a second storage engine for SQL or SQLite;
- claiming native Supabase/RDS before `pgwire` and catalogs pass;
- SQLite file-format compatibility;
- pure stateless writable serverless as a v1 promise;
- a Rust toolchain requirement for normal installs;
- arbitrary code execution in the grid;
- multi-writer consensus or cross-shard transactions;
- changing snapshot bytes without a succession plan;
- publishing under a package name the project does not own;
- claiming million-scale, competitor parity, or a safety/ISO certification
  without the harness, baselines, and evidence path;
- a community layer backed by a second database or ad hoc KV when MyceliumDB can
  serve it (ADR-53);
- automatic browser telemetry or a benchmark claim built from uncontrolled field
  reports.
