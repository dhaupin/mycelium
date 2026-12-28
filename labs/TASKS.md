# TASKS

Last updated: 2026-12-28
New task keys use `T<id>-<LANE>-<nonce>`; the lane and five-character nonce are
part of the key. Legacy T1-T254 keys without a nonce stay valid. New keys are
allocated by the main thread with `python scripts/task_ids.py next --lane <LANE>`
and checked with `python scripts/task_ids.py check`. Do not choose your own ID.
Next key: run the allocator; do not write a future key into this file.

Session 2026-12-28 (T441-SQL-HB1TX .. T446-SQL-VM51H, branch `staging`): PR
#292 closed six SQL grammar gaps on `staging` (`a1d5e3b`), then the ledger rows
closed here. Named `WINDOW` clauses; `GROUPING SETS`/`ROLLUP`/`CUBE` with
`GROUPING()` (PostgreSQL only); `SELECT` locking clauses, accepted and locking
nothing because there are no row locks; `CREATE TEMPORARY TABLE` with a purge on
every session-end path; `DEFAULT` inside `INSERT ... VALUES`, which already
worked and is now pinned; and `VALUES` as an expression (scalar subquery and
row `IN (VALUES ...)`), which closes the two gaps T440 recorded. Every dialect
difference is an adapter hook, so the parser dialect-site census stays at 48.
Corpora PostgreSQL 116/116, MySQL 102/102, SQLite 64/64; conformance 15/15;
full Python suite 4450 passed, 82 skipped; Node 343 tests, 342 passed. One CI
red was real and is fixed: `docs/SQL.md` had `|` inside a bullet, which the
coreforge docs-style gate read as a broken table. The `contract` job showed
`cancelled` on the merge commit because the force-push superseded it; the rerun
on the same SHA passed. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`.
Session 2026-12-24 (T350-SQL-CZR5J, branch `staging`): PR #232 (T341-CORE-VAE5V,
the codec discovery follow-ups) was rebased on `staging`, its eyes baselines were
re-aligned with the CI renderer, and it merged as `9831ec0` + `3ae1a21`; `main`
fast-forwards to the same tip. T350 then added the pre-planned full-width INSERT
row: 20,000 rows go from 56,074 to 83,719 rows/s in one process (1.49x; a first
run measured 1.57x), and the SQLite gap narrows from about 13x to about 8.7x.
Full suite 3797 passed, 79 skipped; PostgreSQL 90/90, MySQL 90/90, SQLite 56/56,
conformance 15/15, D1 16/16, MySQL wire 9/9. Two CI reds were looked at and
neither is the tree: `scale-gate` at `3ae1a21` failed on the search-perf
candidate choosing a different plan than the baseline (rerun green; filed as
issue #235), and `native-wheel-matrix (macos-latest)` was cancelled for runner
capacity. The competitive scorecard is
`labs/reports/T350_COMPETITIVE_SCORECARD.md`.
Session 2026-12-22 (T331-SITE-SPYB4, PR #227, branch
`core/t364-mycelium-coreforge-1.10.4`): the tree moves from coreforge 1.9.0 to
1.10.4 with the published package. `npm ci` 0; `coreforge update --check` up to
date; `coreforge check` 40 gates 0 fail; `coreforge doctor` 47 gates 0 fail;
`npm run build` 27/27 pages with HEAD and SHIPPED PASS; `eyes:gate` 24
artifacts over 13 rows. The lockfile was left at 1.9.0 because the manifest was
bumped before the tag existed (`notarget`), so `npm ci` refused the tree until
the lock resolved 1.10.4. Four reds the move introduced, all closed: the docs
lane's link check refused `release-lanes -> /mycelium/connectors/` because
1.10.x renamed that permalink to `publish-connectors/`; `scripts/check_docs.py`
read the landing's `web/src/shared/` bodies as docs sources, so `/what/` looked
like a missing file (the docs half reads the `sync`-written `docs/<name>.md`
copy, which is in the sweep); two tests pinned the pre-1.10 lane
(`ALLOW="web/,docs/,.github/"` became `--allow auto` off the packaged `files`,
coreforge#355) and the old "Back to <host>" sidebar label; and
`docs/CONNECTORS.md` collided with the shell's `docs/connectors.md` on Windows'
case-insensitive filesystem, which dropped one page and left four links dead
there only - renamed to `docs/connector-contract.md` with `permalink:
connectors` kept. Eyes were re-baselined from the CI runner's candidates
(row-0013) rather than a local render, and reviewed before adopting. `test` is
green on every leg; `scale-gate` failed once on `bytes_per_query` 38400 vs
12800 and passed on re-run (environmental).
Session 2026-12-20: PR #153 squash-merged at `916e2e7` (T259-SQL-QYCFV,
T274-SQL-X48YA, T275-SQL-60JF7, T276-SQL-XVY73, T277-SQL-BNCFT) and PR #154 at
`db48f19` (T278-SQL-4VB1D); `staging` and `main` are aligned at `db48f19`. Full
Python suite on the merged tree: 1861 passed, 28 skipped; corpora PostgreSQL
88/88, MySQL 88/88, SQLite 56/56; shared conformance 15/15 per dialect; docs
check 280 files, 0 missing; task keys ok (155 rows, max T280); release check
0.3.1. SQL join and lookup costs are now dominated by probe cost, not scan cost:
a vector `ORDER BY` join answers through the vector index, join sides are probed
by key or payload index in chunks, a primary-key `IN` list reads named keys
instead of scanning, and the tokenizer no longer scans character by character.
T279-SITE-M6YYP fixed the one red CI job: the four `eyes:check` slots were the
user-agent `<button>` font (Arial substituted per host), not the baselines, so
`web/src/pages.css` inherits the page font on `.btn` and no baseline moved. The
`web` job is green with that rule; `npm run eyes:update` would have papered over a
real host-dependent render. coreforge 1.9.0 is the pin and `publish declare
--check` PASSes, so the lane can be re-rendered safely.
T280-SQL-M6YYP closes the composite-key gap in the key probe: a fully
constrained composite key reads named storage keys, and a list that covers a
large part of the table keeps the scan because that is cheaper.
T281-SQL-XCHXK closes the partial-key gap: a constrained leading prefix of a
composite key is a contiguous range of the encoded key array, so
`WHERE sku = ?` on `(sku, region)` seeks it and leaves the trailing columns to
the exact predicate. MySQL text keys keep the scan because the range compares
bytes.
T282-SQL-AC9VH closes the `LIKE` gap: a case-sensitive `LIKE 'literal%'` on a
text key column is the same range, and a wildcard-free pattern is an exact key.
Folding dialects (SQLite, MySQL), `'%literal'`, `'literal%d'`, `_`, and
`ESCAPE` keep the scan, and a pattern covering more than half the table keeps
it too because the probe's paging costs more at that width.
T283-SQL-G7FD3 closes the SQLite half: `GLOB` is case-sensitive, so the primary
dialect now gets the same range from `GLOB 'literal*'` and an exact key from a
wildcard-free `GLOB`. PostgreSQL and MySQL reject the operator. Next SQL work:
`NOT IN` over a key still scans; a leading *range* must not become a key bound
because the encoded array does not preserve value order; the MySQL text-key
prefix path is still open behind collation folding.
Next SQL work: the tokenizer is now the largest parse cost; composite
primary-key `IN` lists, `NOT IN`, and lists over `MAX_IN_KEY_VALUES` still scan.
Session 2026-12-18: PR #147 merged at `c4b1453`; `main` and `staging` are
aligned after the later SQL commits.
Vant `axolotl` `8da71552` is installed at `/workspace/project/vant` with the
Hypha brain restored 22/22 and re-anchored. Full Python suite: 1713 passed, 22
skipped; Node 255 passed; docs check 275 files; release check 0.3.1;
`coreforge doctor` 40 gates, 1 skipped, 0 failures.
Session 2026-12-19 (0.4.0 overhaul, branch `hypha/0.4.0-overhaul` from staging
`1903014`): safety, performance, collection, extension, bridge, and release
passes landed as T259-T265. Full Python suite: **1746 passed, 38 skipped**;
Node 263 passed; sidecar 36 passed; docs check 279 files clean; task keys,
extensions, release versions, release notes, and npm package checks clean.
Receipt `labs/data/filtered_search_t261_mbwjj.json`; report
`labs/reports/T259_CORE_0_4_OVERHAUL.md`. Rust was not available on the final
runner; the bridge agent reported `cargo test --workspace` 20/20 on its runner.

Engine focus: T248-REL adds the durability failure matrix; T247-SITE adds the
local site/operations pre-pilot. T251-PERF adds batched vector-shard search and
faster routing; T250-PERF adds filtered-search prefiltering; T252-PERF adds
bulk delete with a loaded payload index; T253-PERF skips redundant predicate
checks on exact payload-index plans; T245 adds batched all-resident `ShardedDB`
search; T242 adds batched bounded product search.
Current SQL focus: T259-SQL is done; a vector `ORDER BY` over an `INNER` or
`LEFT` join now answers the driving table through the vector index and joins
only the top `OFFSET + LIMIT` rows. T249-SQL is done; a filtered right side now prunes the
left side for inner and right joins, and the fast count uses the same prefilter.
T247-SQL added left-value join-key pruning. T246-SQL pushes join-side predicates
into the payload index and restores the simple-equality fast join count;
T244-SQL adds MySQL multi-expression `GROUP_CONCAT`; T243-SQL added
aggregate-local `ORDER BY` to PostgreSQL `string_agg`, MySQL `GROUP_CONCAT`,
and SQLite `group_concat`. T241-SQL added the string aggregates themselves.
T233-SQL closes the PostgreSQL/MySQL/SQLite edge, stability, and scan-cost gaps
found by the live differential probe. T232-SQL closes the shared scalar-function
gaps and the MySQL collation/null-ordering differences; T231-SQL tunes the
shared SQL executor without changing the dialect surface. Key order is cached
until the next write; scan rows are built from payloads, join sides skip vector
copies, hash-bucket join counts replace per-pair counting, and
count/group/join aggregates plus simple equality pushdown avoid generic row
evaluation. Qualified columns resolve across joins,
duplicate bare columns raise `42702`, and CTE joins share the same resolution.
All three corpora stay green (PostgreSQL 88/88, MySQL 88/88, SQLite 56/56),
and 15/15 shared cases pass on live PostgreSQL 17.12, MariaDB 11.8.9, and
SQLite. On 50k rows at d8, a 25M-match join is ~182 ms and its count ~194 ms;
aggregate is ~60 ms and ordered top-10 ~43 ms. T233 aligns MySQL PAD SPACE and
accent-insensitive comparison, `LIKE`, `CAST(... AS SIGNED|UNSIGNED)`, MySQL
string truncation, PostgreSQL strict string casts and boolean predicates,
`substr` zero/negative rules, `round`/`power`/non-finite edges, and JSON depth.
It also adds a `LIKE` string-search fast path and skips vector reads when no
expression references the vector column; on the 50k d8 probe prefix `LIKE`
falls to ~255 ms and ordered top-10 to ~181 ms. PR #135 is merged into
`staging` at 088e913; the full suite is 1453 passed, 1 skipped, and all three
corpora stay green.
Receipt: `labs/data/sql_bench_t233.json`; report:
`labs/reports/T233_SQL_EDGE_PERF.md`. T237 extends the SQL compatibility rounds
R5-R10 and bounds hostile input; T238 adds PostgreSQL table functions and
LATERAL joins; T239 adds MySQL `JSON_TABLE`; T241 adds dialect string
aggregates. T240 adds bounded `ShardedSearch` for 10M full-vector shard sets.
T230 closes the shared SQL
dialect gaps: `INSERT ... SELECT`,
`UNION`/`INTERSECT`/`EXCEPT`, `WITH RECURSIVE`, and read-only views in all
three dialects. SQLite SQ0-SQ22 are complete; T216 persists the IVF int8
scan matrix, T217 adds a verify-only dispatch whose rendered verify leg checks
npm and the GitHub Release (PyPI, native PyPI, and crates prove themselves in
their publisher jobs), T218 adds the dry-run lane, T219 cleans the release
workflow and guards manual publish, T220 adds
shared SQL schema migration, T221 expands the MySQL corpus, T222 starts the
PostgREST-style stage-2 read slice, and T223 adds SQL unsupported manifests and
cross-dialect conformance. T224 opened T42/T52 roster collection; T225 records a
single-maintainer decision to keep 6+5 because no four distinct real people
exist. T226 adds the optional graph lane, batch search, and larger IVF
profile. T227 adds the chained GitHub-hosted 24-hour soak workflow; T228
completed the real 24-hour gate run (`49800274737`). S3 now includes the true SIFT 10M probe
(T211/T213/T216/T226); only a durable-host repeat is open. T229 measures
M8/M12/M16 graph profiles on true SIFT 10M and documents the
throughput/balanced/quality tradeoffs. T233-ROUTING rejects 32-shard vector routing on
true SIFT 1M and separates routing probes from per-shard IVF probes. T234 adds
bounded parallel shard fanout and cuts true SIFT 1M graph p50 from 3.67 ms to
1.80 ms with four workers; true SIFT 10M runs at 0.996 recall, 2.86 ms p50, and
345.1 QPS with four resident shards; graph-index-only load fits all eight at
8.76 GB and reaches 388.4 QPS. T215 lands coreforge 1.8.1, resolves the update
conflicts, drops the `release.yml` tag trigger, ports the 1.8.1 release-job
fixes, and fixes the PyPI/crates verifier setup; PR #116 merges T215 and fixes
the Windows parallel-shard metadata race. PR #107 merged at `16cedd8`, PR #112
at `6e4e330`, PR #113 at `628de61`, PR #116 at `29c0bdc`, PR #117 at `542830e`,
PR #118 at `818d45b`, PR #120 at `f0099a0`, PR #121 at `6d86106`, PR #122 at
`0a350b2`, PR #123 at `a0ae3bf`, PR #124 at `ca35b80`, PR #125 at `5ef9397`,
PR #126 at `da340d9`, and PR #127 at `969b8b6`. The post-merge SQL
audit closes SQLite bare columns in aggregate selects, PostgreSQL
trailing-`LIKE`-escape SQLSTATE `22025`, and `CAST(... AS BLOB|BYTEA)`. The
release lane lives in `.github/workflows/publish.yml`; confirm all four Trusted
Publishers point at `publish.yml` and run `mode: verify-only` before the next
tag (it checks npm and the GitHub Release only).
Composite primary/foreign keys are implemented with schema v3.
Engine lane: T204 vectorizes packed-codec batch encode/decode, compact WAL
replay, and D4-PQ/E8-PQ index build (merged at `118b7b7`, #104); T205
batches WAL `put_many`/`put_many_code` frame encoding (merged at `c01a060`,
#105); T206 records a 10M synthetic native-wheel sandbox probe (merged at
`1f2977f`, #106); T207 keeps float32 rows in the exact flat index and cuts the
2M flat scan p50 from 100.36 ms to 39.23 ms and the 10M flat p50 from 506.03 ms
to 192.77 ms; T208 fixes the streaming harness probe forwarding and records a
10M Gaussian e8ivf Pareto; none touches SQL or dialect files.
PostgreSQL 88/88, MySQL 88/88, and SQLite 56/56 corpus cases pass; the SQLite
plan carries 0 planned features, 21 implemented, and 5 non-goals. D1 batches
are atomic, views and triggers are supported, `sql.embedded` is the in-process
connector, `ATTACH DATABASE` reads and writes another snapshot, durable
`PRAGMA` setters persist in `<database>.pragma.json`, and
`journal_mode`/`synchronous`/`foreign_keys` now control real storage and
enforcement behavior. Multi-table schema v3 supplies the storage for
cross-table and composite foreign keys. SQ17-SQ19 add `ON UPDATE` actions, literal defaults,
deferred FK checks at `COMMIT`, and attached DML/DDL. SQ20 adds composite
primary/foreign keys with a typed structured storage key and schema v3
`key_columns`; v1/v2 schemas still load. T210 adds the D1/HTTP multi-table FK
test and keeps connection-local PRAGMAs across `Engine.fork()`. SQ21 runs
parent-side `ON DELETE` actions for `INSERT OR REPLACE`/`REPLACE INTO` and
adds `PRAGMA legacy_alter_table` as a connection-local setting. SQ22 adds
`ALTER TABLE ... RENAME TO` / `RENAME COLUMN` with storage-key and payload
migration, dependent SQL rewrites, and `PRAGMA recursive_triggers`. The PostgreSQL/MySQL/SQLite corpora run
together in the `sql-dialects` CI job. Durable contract:
`labs/PRD_SQLITE_PRAGMAS.md`; evidence:
`labs/reports/SQ17_SQ19_SQLITE_SEMANTICS.md`, `labs/reports/SQ21_REPLACE_FK.md`,
`labs/reports/SQ22_RENAME.md`.
The core `mycelium` package owns the DB, store, codecs, and engine. The optional
`mycelium_ext` package owns adapters, connectors, `/srv`, validation, the JSON
HTTP server, and the replica cluster. `import mycelium` never imports
`mycelium_ext`; the core CLI loads `serve-http` lazily. Parser, planner, and
executor dialect behavior now goes through `SqlAdapter` methods.

T194 (IVF range scan) is merged at `3d30c7f` (#101). SQ5 (SQLite dynamic
affinity, query plans, and D1 batch) is merged at `eec0610` (#100). T193
(vectorized D4 batch build) is done.
SQ4 is merged at `1853e61` (#99). SQ3 is merged at `3a6b0fa`, SQ2 at `a599bfe`,
SQ1 at `7e5e7fb`, and SQ0 at `ff2c867`; T187 (C7b) and SQ0 are merged at
`ff2c867`; T185/T186 at `c006792`, T184 at `09e060b`, T183 at `ceaf907`,
T182 at `a886d01`, T181 at `01073db`, and T180 at `11d41fc`. The product
sequence is MySQL first, SQLite second.
Lanes batch on `perf/engine-pass`: T188 vectorizes the IVF candidate handoff;
T189 removes a retained D4-IVF vector copy and makes snapshot flush atomic;
T190 groups vector-shard `put_many`, fixes compact reopen, and adds the bounded
streaming vector build (1M: 2.57 GB peak RSS, 118.9 MB MYCS4, recall 1.000
writable / 0.949 compact reopen, 17.1% first-query bytes at `nprobe=1`; a
`--no-compact` control reopens at recall 1.000 with a 322 MB store); T191 takes
the reliability slice to 17 scenarios and records the 10-minute soak (27,476
cycles, 2,649,435 ops, 0 errors, RSS 48.8 -> 59.7 MB); T192 adds the
search-performance regression gate; T193 vectorizes D4 quantization and key
encoding, chunks unique-key decoding, drops the unused IVF posting-list build,
and returns NumPy arrays from the candidate scan. The 100k build falls from
10.638 s to 0.556 s (19.1x) and search p50 from 1.476 ms to 1.348 ms. T194
scans IVF row ranges with cached norms and a dot-product distance, cutting
100k search p50 from 1.551 ms to 0.481 ms (3.22x) for D4-IVF and 1.531 ms to
0.483 ms (3.17x) for E8-IVF, with identical top-10 order on 200 queries.
T204 vectorizes packed D4/E8/residual batch encode/decode, compact
`put_many_code` WAL replay, and D4-PQ/E8-PQ index build: 5k x 64D compact
`put_many` falls from 2.50 s to 0.105 s, WAL replay from 0.306 s to 0.063 s,
D4-PQ index build from 0.897 s to 0.100 s, and E8-PQ from 1.408 s to 0.112 s
with unchanged recall.
T205 batches WAL frame encoding: `put_many` and `put_many_code` build into one
`bytearray`, `None` payloads use a shared prefix, and internal records carry
NumPy vectors and raw code bytes. Frame bytes are unchanged. Encoding 5k x 64D
`put_many` falls from 30.05 ms to 18.64 ms, `put_many_code` from 15.00 ms to
3.47 ms, and a plain `put_many` write from 92.0 ms to 40.8 ms.
T206 builds 10M synthetic 64D vectors in eight compact key-hash shards with the
published native 0.3.0 wheel on a 4-core, 15.6 GB sandbox: 420.6 s build wall,
960.5 MB snapshot, 2.3 GB search RSS, recall@10 0.9930 at p50 506.03 ms, and a
resume pass that skips all eight shards. It is a synthetic probe, not the SIFT
10M gate.
Reports: `labs/reports/T188_QUERY_HOTPATH.md`, `T189_BUILD_FLUSH.md`,
`T190_VECTOR_STREAM.md`, `T191_RELIABILITY.md`, `T192_SEARCH_GATE.md`,
`T193_D4_BATCH_BUILD.md`, `T194_IVF_RANGE_SCAN.md`,
`T204_CODEC_BATCH.md`, `T205_WAL_BATCH.md`, `T206_NATIVE_10M_SANDBOX.md`,
`T207_FLAT_F32.md`, `T208_10M_E8IVF_GAUSSIAN.md`.
The root README now links the website, docs, Creadev.org, npm, PyPI, and
crates.io. The `release` job
creates or updates the GitHub Release from the dated CHANGELOG
body and attaches every built artifact; the `verify` job re-reads npm, PyPI,
native PyPI, and crates.io and compares hashes. Dependabot PRs #73-#78 are
merged. T163 is done: `v0.3.0` is tagged at `a92c88e`, release run
`49229716769` is fully green, and npm, PyPI, native PyPI (four wheels), and
crates.io publish `0.3.0`; the `verify` job passed. T164 is done: the 0.3.0
1M SIFT E8-IVF direct path measures recall@10 0.998995, p50 5.60 ms, p99
6.65 ms, 177.4 QPS, and 4,815.7 MB peak RSS under an 8 GiB cap, so the direct
p99 20 ms gate is met. T165 is done: the 0.3.0 streaming path passes 100k SIFT
(recall 0.9950, p99 3.92 ms) and 10M synthetic (recall 0.9940, p99 1098.04 ms,
3.97 GB peak RSS, no failures) under guarded runs. T166 is done: the 1M
read-only HTTP service now uses one native Rayon worker per request and can
override `nprobe`/`candidates`; `nlist=244, nprobe=12, candidates=150` measures
recall 0.9695, p99 13.42 ms, and 504 QPS at concurrency 4. T167 is done: the
root docs and current-status docs now agree on 0.3.0, four native wheels, and
the T163 release evidence. T168 is done: current-version strings were removed
from static docs and site source, the release ledger and `check_published.py`
read the canonical `pyproject.toml` version, `check_release.py` also guards both
lockfiles and rejects a version in the private site package, and
`check_docs.py` fails on release-version drift. T171 is done: a 71-plan E8-IVF
search matrix and a calibration-backed `search_with_budget()` chooser. The
SIFT1M answer from T166 keeps the staging auto profile (`nlist=244, nprobe=23`)
and rejects the synthetic-only `nlist=128` candidate. T172 is done: the same
calibration now drives `mycelium search --calibration` and
`serve-http --calibration`, with index/dimension validation at startup and the
selected measured recall in the explain record. T173 is done: the no-native
top-k fallback uses `argpartition` plus distance/index ordering, about 3-4x
faster on a 100k x 64 top-10 microbenchmark while keeping native tie order.
T174 is done: read-only WAL opens report deferred damage instead of silently
accepting a damaged tail, and a failed append rolls back to its previous length
so an unacknowledged frame cannot replay; the bounded reliability slice now
runs 14 scenarios. T175 is done: coreforge 1.5.1 is the site rig, the
paint-scheme parity gate reads `web/src/themes/active.css`, and
`coreforge doctor` plus the web build pass on the adopter tree. T176 is done:
coreforge 1.7.0 adds `check-lock`, refreshes a moved pin's lock, moves the
shell CLI reference to `shell-cli/`, and pins the docs lane to freestruct
1.6.0 and poststruct to 1.6.0; the shell docs join a Site rig nav section,
and the product docs stay at `/cli/`. T177 is done on `hypha/eyestruct-ui`,
now fast-forwarded to `staging` and `main` at `6deee7f`: eyestruct 1.5.0 pins
Chrome 159 and commits 24 baselines for six routes at 1280x800 and 390x844 in
dark and light. `?theme=dark|light` and `?paint=<scheme>` apply before first
paint, `scripts/eyes.mjs` serves `web/dist` with the `.mjs` MIME the community
page needs, and the `web` CI job runs `eyes:gate` plus `eyes:check` and uploads
hidden candidates on failure. CI caught two integration issues: hosted runners
default to subpixel font rasterization, now pinned by `labs/.eyes/fonts.conf`
through `FONTCONFIG_FILE`, and native buttons kept the UA font, now
`font-family: inherit`. Docs: `docs/VISUAL.md`. Upstream `.mjs` MIME fix:
dhaupin/eyestruct#161 against `staging`, green and clean. T178 is done:
pgwire connections now own a transaction, `BEGIN`/`START TRANSACTION`,
`COMMIT`, `ROLLBACK`, savepoints, abort status, and staged reads are real
instead of no-ops, and transaction-local vector search scans exact staged
vectors. The HTTP query endpoint rejects transaction statements because it is
stateless. `docs/SQL.md` and `docs/TRANSACTIONS.md` carry the contract; tests
cover engine, transaction, pgwire, and HTTP behavior. T179 is done:
`sql/corpus/postgres/corpus.json` carries 36 golden cases, and
`python -m experiments.sql_corpus` runs them all against the engine and writes
`labs/data/sql_corpus_receipt.json`. The dev lane now includes `pg8000`, and
`tests/test_pgwire_pg8000.py` proves a real Python Postgres driver connects,
runs transactions and savepoints, sees aborted state, and reads vector
distances over pgwire. The corpus also found and fixed a direct-engine gap:
an error inside a transaction now aborts it without waiting for the wire
layer. T180 is merged at `11d41fc`: the SQL read slice runs inner, left, right,
full, cross, self, and `USING` joins; derived tables; recursive CTEs with
column aliases; set operations; `INSERT ... SELECT`; and scalar, correlated,
`IN`, and `EXISTS` subqueries. T181
adds the `pg_catalog` namespace/class/attribute/type/tables compatibility
views, stable public/table OIDs, and the `pg_table_is_visible`,
`pg_get_userbyid`, `format_type`, `has_table_privilege`, and `current_schemas`
helpers. T182 adds `pg_index`, `pg_constraint`, and `pg_indexes`, plus the
primary-key index relation and its key attribute in `pg_class`/`pg_attribute`;
`pg_tables.hasindexes` and `pg_class.relhasindex` are now true. T183 adds
`RETURNING` to `INSERT`, `UPDATE`, and `DELETE`, including `*`, `table.*`,
expressions, aliases, and empty results with columns. Returning validation and
duplicate-key checks run before writes. The committed corpus is 75 cases. T184
adds the MySQL grammar adapter: backtick/ANSI identifiers, `?` parameters, `#`
comments, backslash escapes, `LIMIT offset, count`, `SHOW TABLES`,
`CONCAT`/`IFNULL`/`NULLIF`, and a 21-case corpus at
`sql/corpus/mysql/corpus.json`; the wire stays PostgreSQL. The next SQL task is
the next C7 door, either another Postgres-family grammar or the separate MySQL
wire protocol; the 24-hour soak gate completed later as T228.
T159 added the content gates. Packstruct and poststruct are
pinned devDependencies; the web CI job lints `/packs/public` and audits the
baked tree with the prose pack. T158 finished the shell chrome and content pass: the
Creadev.org footer credit, the full 20-app suite launcher, a docs sidebar link
back to the site, and stale version/count/codec copy. T157 moved the site shell
to coreforge 1.5.0: static docs theme defaults, the generated scheme list, the
site-owned `site.css`, and the removed `theme-default.js` shim. T155 is the
content truth pass after the
T152/T154 audit ladder. It removes stale version/test/status copy, qualifies benchmark and
decoder claims, replaces the privacy and terms placeholders with real site
copy, and adds source-contract tests for the corrected marketing claims.
T152 is the community audit ladder; `scripts/ops/audit.py` wraps the S0 scale
and S5 soak harnesses with durable work directories and audit envelopes;
`sift100k`/`sift1m` and the 24-hour soak stay opt-in, never init defaults. T153
hardens manifest paths and the HTTP query row cap; T154 adds the opt-in
data-only lane solve loop and the marketing/docs links.
Home CTAs now point at the hobbyist and developer lanes, internal routes use
client-side links, the suite launcher lists the family apps, and the docs
gain an install/quickstart page. The `react-router-dom` build warning is fixed
upstream in coreforge PR #183. T141/T144/T143/T142 are done. Compact storage
preserves float32 vectors and int8 E8 codes: 1M SIFT steady RSS is 1.41 GiB
(from 2.63 GiB), snapshot 224 MB (from 243 MB), build peak 4.61 GiB (from 7.82
GiB), and recall is 0.973. Chunked fit/receipts and 100k index adds remove the
build peak. Adaptive nprobe is opt-in and raises recall to 0.985 at +1 ms p99.
Forked COW replicas share ~1.33 GiB PSS across four 1M workers; native Rayon is
disabled after fork. T139 has a bounded 1M SIGKILL/replay drill; T228 completed
the full 24-hour soak gate run. T140 freezes the formats and T145 adds
`persist_index=False`; 0.3.0 is released and T164 closes the direct 1M p99 gate. 0.2.0 is tagged at `v0.2.0` (`74b6e31`)
and fully
published. T156 is the generated release ledger: `scripts/generate_releases.py`
reads CHANGELOG.md and the four public registries into
`web/src/data/releases.json`; `npm run releases:sync` refreshes it and
`releases:check` gates staleness. T225 records a single-maintainer decision to
keep 6+5; no community roster or ballot exists. T150 is done: the
coreforge site and docs cutover are live, with 27 routes, 25 legacy redirects,
a green production smoke, and `docs.creadev.org/mycelium` serving the new
docs. The codec registry has
a scalar-int8 pilot, the Hadamard gate includes a text holdout, and the SQL
engine is in `mycelium_ext/adapters/sql/` with wire doors in
`mycelium_ext/connectors/sql/`. AC13 keeps the core package free of extension
imports. E1 Phase 3
and R0 web cutover are complete. T42/T52 use the T225 maintainer decision to
keep 6+5; no community roster or ballot exists, and issue #119 remains the
future four-seat path. Engine/runtime/feature/compatibility/
serverless PRDs are drafted; the scale contract is in `labs/PRD_SCALE.md`.
S3 now has a bounded-memory streaming loader, Python/Node MYCS4 vector fanout,
and a 10M synthetic native build; the SIFT1M 10M probe is done (T211), and the
24-hour soak runs through the chained GitHub workflow (T227), and T228 completed
the real gate run. T122 adds a read-only snapshot server (`serve-snapshots`)
with scoped tokens and a per-token snapshot allow list. S5b makes the soak
checkpoint/resume, segmentable, and key-bounded. Runbook: `docs/SOAK.md`. S3E adds Linux aarch64 to the native-wheel test
and release matrices; the next release publishes the fourth wheel. T123 cuts
the 1M SIFT E8-IVF p50 from 87.87 ms to 13.48 ms at nprobe 8 (recall 0.99849,
65.7 QPS); p99 is 23.00 ms, so the PRD p99 20 ms gate is still open. T124
fixes the E8 parity-tie shadow mismatch; full shadow is green. T125 adds the
AArch64 NEON f32 kernel; ARM CI run `49024576161` passed the native-python and
aarch64-wheel jobs. A nprobe 6 control reaches p99 22.31 ms but drops recall to
0.9905, so it is not a promotion candidate. PR #65 (S3F corpus labels) and PR
#66 (S6 cost model and scale gate) are merged; `docs/COST.md` links are clean.
S4 first slices add admission control (`max_concurrent`, fast `503`/`Retry-After`)
and two harnesses: a 100k exact service slice at ~46 QPS and a 1M HTTP search
slice at concurrency 1/4/8. S4c adds read-only `SO_REUSEPORT` replicas
(`serve-http --workers`), socket request timeouts (`408`/`57014`), and
per-process queue/connection metrics. T132 closes the local 1M p99 gate:
the IVF candidate scan reads a per-dimension int8 view (exact f32 rerank), and
native scans release the GIL. At nprobe 8/2/1, c1/c4/c8 p99 is
9.79/14.85/17.83 ms with QPS 151/516/393 and zero errors; the 1M store run is
recall 0.998492, p50 4.91 / p99 7.81 ms, 182.2 QPS. Reports:
`labs/reports/S4_SERVICE_SLO.md`, `labs/reports/S4_QUERY_SLO.md`, and
`labs/reports/T132_QUERY_FAST_PATH.md`. T126
moves the WAL to `MYCW2` with a CRC-32 per frame and upgrades legacy `MYCW1`
logs on their next append. T127 persists the payload index in the snapshot and
loads it on open; T128 updates a loaded index in place; T129 makes the stored
state binary and 83.62% smaller; T130 adds the Node read-only index; T131 adds
snapshot-isolated `scan_view`. Next scale work is a durable-host 1M replica
run, a larger host, or a smaller candidate budget.
`docs/PUBLISHING.md` covers PyPI/crates setup; the Cargo package is
`mycelium-db`, consistent with npm and PyPI. SQL decision: PostgreSQL +
`pgwire` stage 1, Supabase HTTP stage 2, SQLite separate lane.

Status values: `todo`, `in_progress`, `done`, `blocked`.

## Parallel lanes (2026-12-12)

| Lane | Branch | Owner | Current scope | Merge |
| --- | --- | --- | --- | --- |
| Integration | `staging` | main thread | review/merge, shared docs, S3/S5 evidence, release sync | direct; fast-forward `main` at a gate |
| Hypha | `hypha/<topic>` | subagent | one bounded task from its launch prompt | PR base `staging`; squash merge |

Hypha starts from `origin/staging`, rebases before each push, and never reuses a
merged branch. One writer per branch/worktree; no force-push. Shared files are
main-owned: `AGENTS.md`, `labs/TASKS.md`, `labs/PRD_SCALE.md`, `CHANGELOG.md`,
`README.md`, `pyproject.toml`, `web/dist/`, and `web/functions/`. Hypha writes
feature reports under `labs/reports/` and puts shared-doc edits in the PR body.
Main runs the full Python and Node suites on `staging` after each merge. PR #63
is merged at `653678b`; PR #64 (S3E) is merged at `9e44cfa`. The next hypha
branch must start from `9e44cfa` or newer. The remote `hypha` ref is stale and
still blocks `hypha/<topic>`; use `hypha-<topic>` until it is removed.

S3E reserved these files while it was active: `.github/workflows/test.yml`,
`.github/workflows/release.yml`, `docs/NATIVE.md`, `docs/PUBLISHING.md`,
`docs/BENCHMARK.md`, `docs/SOAK.md`, `labs/reports/S3E_AARCH64_WHEEL.md`, and
the status line in `labs/reports/S3D_NATIVE_10M_DESIGN.md`. The PR is merged;
future hypha work must not reuse the branch name.

| ID | Task | Status | Notes |
| --- | --- | --- | --- |
| T1 | D4 quantizer: exact decoder, keys, 24-cell viewer | done | 0/300 decoder mismatches; 8.6% lower G than Z4 |
| T2 | Mobile support: burger nav, touch, collapsible HUD | done | deployed on CF Pages |
| T3 | D4 4D cell index with multi-probe + exact rerank | done | 99.7% recall@10 at 8.8% candidates |
| T4 | D4 product-quantized index for D=4m | done | 13.5x compression, 96.0% recall@10 |
| T5 | Real embeddings benchmark | done | 96.4% at 21.5% (4D); 97.1% at 3.75% (64D) |
| T6 | Packed fixed-width D4 codes | done | 48 bytes, 5.3x, MSE 0.0025, 96.9% |
| T7 | IVF coarse quantizer for high-D | done | 99.9% at 5.9% scanned (synth); 96.9% at 28% (real) |
| T8 | E8 (8D) vs D4 (4D) for product quantization | done | G 6.4% lower; MSE -34%; 99.1% vs 96.8% (synth) |
| T9 | KV API + persistence | done | 0.27 ms IVF at 99.7%; 2.27 MB snapshot |
| T10 | Validate the 3D/4D cut-and-project | todo | fork #2 |
| T11 | Duoprism sweeps / exceptional polytopes | done | bounded sweep closed negative; no lane promoted; PR #55 |
| T12 | Persist ANN index + packed E8 codes | done | warm query 4-6 ms; packed E8 -30% MSE at +1 byte |
| T13 | WAL + incremental persistence | done | 77 us/put (1.26 ms fsync); 88 ms replay |
| T14 | Code-only snapshot | done | 0.953 MB, recall 99.0% vs 100% flat |
| T15 | Incremental compact persistence | done | 1k batch 0.51 s; 9.2x faster |
| T16 | Binary WAL + group commit | done | 0.749 MB, 43 ms replay, one batch fsync |
| T17 | Vant sidecar prototype | done | 918 chunks, 287 ms, 0.746 MB |
| T18 | Portable JS snapshot | done | 918 chunks, Node load 16.8 ms, 0.4 ms search |
| T19 | Compressed portable snapshot | done | 0.747 MB, 21.5 ms load, 0.8 ms search |
| T20 | Writable JS snapshot | done | 918 -> 919, 58 ms add, 30.5 ms save |
| T21 | Batch Node writes | done | 100 vectors, 75 ms batch, 32.4 ms save |
| T22 | Node delete/tombstone | done | 918 -> 917, 29.9 ms save, no ghost hit |
| T23 | Batch Node deletes | done | 918 -> 818, 27.5 ms save, 0 ghost hits |
| T24 | Durable snapshot saves | done | MYCS3 sha256; fsync +6.7 ms; corrupt rejected |
| T25 | Vertical-slice DB | done | 500 puts, WAL replay 515, Node MYCS3 read |
| T26 | Codec/lane registry | done | E8 + D4 lanes, both Node reads |
| T27 | Incremental persistence | done | 100 appends 32 ms; 0.16 MB delta |
| T28 | Delta integrity | done | MYCD2 CRC; auto-compaction |
| T29 | Delta deletes | done | MYCD3 tombstones; replay + compaction |
| T30 | Batched replay | done | 200 records: 26 ms vs 146 ms |
| T31 | Python delta replay | done | 938 keys match; 60 delta records |
| T32 | Python delta writes | done | 40 records; Node 918 keys match |
| T33 | Lane search harness | done | 56 candidates, 15 Pareto lanes |
| T34 | Lane leaderboard | done | 15-row frontier; validator; promotion docs |
| T35 | Community benchmark worker | done | worker reproduces; edge validator; 4 Node tests |
| T36 | Pages Function preview + deploy | done | production live with `MYCELIUM_LANE_EDGE_KV`; staging preview `degraded` because the UI exposes no Preview binding |
| T37 | Local shard contract | done | 4 shards; recall 1.0; checksummed manifest |
| T38 | Shard-aware portable export | done | 0.0506 MB; Node top-1 exact, recall 0.9958 |
| T39 | Real-corpus lane sweep | done | 56/56, 22 Pareto; 2000 train / 300 holdout |
| T40 | Real-corpus leaderboard | done | lanes.html holdout table + report links |
| T41 | Promotion dry run | done | simulated 13 keep / 11 promote; advisory, not binding |
| T42 | Binding promotion gates | done | Node + second-corpus gates cleared; C1 store shipped; maintainer decision keeps 6+5; no community roster or ballot; migration draft remains not authorized |
| T42b | Second corpus / larger holdout | done | digits 1197/600, seeds 7/11/23; 168/168 pass; 24 Pareto |
| T42c | Promotion evidence evaluator | done | lane_gate.json: evidence ready; maintainer decision and sign-off recorded |
| T43 | Local browser lab | done | 1-1000 runs; 5-run job 1.85 s, 29 frontier appearances |
| T44a | Browser receipt contract | done | versioned receipt, legacy export accepted, structure only |
| T44b | Trusted browser receipt recompute | done | 56 lanes rerun; bytes exact; MSE/recall bounded; tamper rejected |
| T44c | Local verified grid receiver | done | task manifest, bounded receipt store, Node recompute; production edge binding live |
| T44d | Local receipt submission CLI | done | explicit POST to local grid; no auto-upload |
| T44e | Edge receipt store | done | 256 KiB, canonical id, 30-day TTL, 60s per-client gate, CORS, idempotent, fail-closed; 19 Node tests; real workerd KV |
| T44f | Task manifest + kill switch | done | content-addressed `web/task-manifest.json`; local `--disabled`; edge `LANE_GRID_ENABLED`; tests |
| T44g | Production receipt smoke | done | live readiness/write/idempotency/readback/404; `npm run smoke:edge:prod`; report `T44G_PRODUCTION_RECEIPT_SMOKE.md` |
| T44h | Production kill-switch drill | done | disabled: readiness `disabled`, POST 503, reads 200; restored: readiness `ready`, writes 200 |
| T45 | Package vertical slice | done | public API, no optional imports; 512x64D quick path; receipt `labs/data/package_vslice_report.json` |
| T46 | DB contract | done | writer lock, context close, iteration, closed errors |
| T47 | Parallel subagent program | done | lane scout, break hunter, Vant bridge; own branch + staging PR |
| T48 | Agentic flow docs | done | AGENTS + HUMANS document Cloud Canvas and subagent launch/review |
| T49 | Torn WAL tail probe | done | torn frame after a snapshot corrupted replay + lost later acked writes; tail now repaired on replay; 2 tests |
| T50 | Read-only shared readers | done | shared readers coexist; writer excludes; mutation rejected; sidecar read-only fix; cross-process probe |
| T51 | Vant shard lane guard | done | mixed-lane shard rejected; manifest + cross-shard checks; 22/22 parity |
| T52 | Decision packet | done | 4 roles, COI, ballot, quorum, authority; community vote path kept for a future packet; maintainer decision path recorded; binding true for the decision, community_vote false |
| T224 | T42/T52 roster collection opened | done | issue #119; packet allows a partial roster while status=awaiting-votes; `experiments.lane_vote_collect` adds roster entries and ballots, refuses ballots before open, and publishes a tally; report `labs/reports/T224_ROSTER_COLLECTION.md`; superseded by T225 |
| T225 | Maintainer decision for the 6+5 default | done | no four distinct real people; packet is status=decided, binding=true for decision.authority=maintainer, community_vote=false, quorum_met=false, default_changed=false; `record_maintainer_decision()` and `maintainer-decide` refuse to override ballots; tests `tests/test_lane_vote_collect.py` (9), `tests/test_lane_vote_packet.py`, `tests/test_lane_promotion_gate.py`; report `labs/reports/T225_MAINTAINER_DECISION.md` |
| C1 | Community vertical slice on MyceliumDB | done | 26 records, public `MYCS3` + pointer + receipt, `/community` reader; roster/votes empty; decision record included |
| B1 | Browser benchmark arena | done | six fixed workloads, 1k-1M tiers, 512 MiB typed gate, `/bench`, committed field example |
| T53 | Canonical host and origin fallback | done | creadev canonical; direct pages.dev; no host redirect; data CORS/CSP; host-policy.json |
| T55 | Full DB vertical slice | done | Python CLI, lifecycle API, Node read-only CLI; 289 Python + 69 Node tests; end-to-end receipt |
| T65 | Atomic mixed write batches | done | `write_batch`; one `batch` WAL frame; Python + Node CLI; cross-language receipt |
| T66 | Filtered counts and deletion | done | `count`/`delete_where`; one `delete_many` frame; Python + Node CLI; cross-language receipt |
| T67 | Filtered payload updates | done | `update_where`; one `batch` WAL frame; Python + Node CLI; cross-language receipt |
| T68 | Node snapshot creation | done | `init --dim` and `--file` seed; codec fit; Python import receipt |
| T69 | Explicit compaction | done | `compact` flushes WAL; Node full rewrite; cross-language receipt |
| T70 | Key-range reads and deletes | done | `scan(before=...)`, `delete_range`; Python + Node CLI; cross-language receipt |
| T71 | Key-range payload updates | done | `update_range` preserves vectors; Python + Node CLI; cross-language receipt |
| T72 | Bounded counts | done | `count(prefix=, after=, before=)` composes with filters; Python + Node CLI; cross-language receipt |
| T73 | Sharded bounded counts | done | `ShardedDB.count`; Node counts portable shard dirs; cross-language receipt |
| T74 | Base-E8 snapshots across runtimes | done | `packed-e8` registry + portable export; Node and WASM decode; golden fixture + snapshot test |
| T75 | Release version gate and PyPI OIDC workflow | done | `scripts/check_release.py` + `.github/workflows/release.yml`; dry-run builds and installs native wheels on Linux/macOS/Windows; tag/dispatch publishes both projects |
| T76 | Node writes packed-e8 snapshots | done | `writableCodec` routes save/add/append/delete/delta through base-E8 encode; Python re-reads Node output byte for byte; `tests/packed_e8_write.test.mjs` + `tests/test_packed_e8_node_write.py` |
| T77 | Cross-runtime codec width validation | done | Python portable/compact readers and Node/browser manifest builders reject a code width or block count that disagrees with the codec; malformed `MYCS3` tests |
| T78 | Marketing site refresh | done | product home; hobbyist/developer/agent lanes; research hub; refreshed nav, CSS, footer, sitemap, and OG metadata; `tests/test_web_marketing.py` |
| T79 | First publish readiness | done | npm tarball install smoke in CI; `cargo publish --dry-run` packages the crate; release dry-run green on Linux/macOS/Windows; checklist `labs/reports/first-publish.md` |
| T44 | Opt-in verified grid | done | local recompute/store + edge store + manifest/kill switch (T44b-f); production receipt smoke (T44g); disabled/enabled kill-switch drill (T44h) |
| T80 | Lane-level public/private scope | done | `SearchSpec` + visibility on `LaneSpec`; `lane_visibility` in store/snapshot/CLI; export gate; Python/edge canonical parity; 559 Python + 198 Node tests |
| T81 | Docs/root truth sweep | done | Lane visibility across PRDs/docs/glossary/flows; `SearchSpec` marked identity-only; public default corrected; stale test/task counts fixed |
| T82 | Codec registry + `scalar-int8` pilot | done | `codec_registry.py` dispatch + `validate_codec`; per-dim int8 with Python/Node golden bytes; snapshot round-trip; `docs/CODECS.md`; not a default lane |
| T83 | Text holdout for Hadamard | done | 1,071-chunk LSA holdout from repo prose; gate covers digits + outlier + text; text at E8 ceiling, D4 +0.18pt, Hadamard stays opt-in; `labs/reports/T83_TEXT_TRANSFORM_GATE.md` |
| T84 | PostgreSQL-wire read-only SQL slice | done | SQL engine and pgwire v3; SELECT + payload predicates + vector `<->` + LIMIT/OFFSET + `information_schema`; raw-protocol tests; `docs/SQL.md`; trust auth only |
| T85 | Live sidecar CI interpreter | done | Node tests probe for an interpreter that can import `numpy` and `mycelium`; PR #55's node job passes |
| T86 | Default compact lane for 4D | done | issue #45; `MyceliumKV` picks `packed-d4` for compact dimensions that are multiples of 4 but not 8; explicit E8 refusal names the D4 override |
| T87 | Empty delta sidecar | done | issue #50; zero-byte `.delta` is an empty `MYCD3` journal in Python and Node; tests on both readers |
| T88 | Point/batch read shape docs | done | issue #44; `get` tuple plus `KeyError` and `get_many` `GetItem` shapes documented in `docs/READS.md` and `docs/DB.md` |
| T89 | Lane receipt v1 | done | issues #56-60; optional `lane`, `space`, `saturation` manifest keys; `search(source="codes")`; conformance allowlist; `docs/LANE_RECEIPT.md`; 11 receipt tests |
| T90 | Canonical compact export | done | issue #52; `sort_keys=True` orders keys, payloads and codes together; `timestamps=False` omits `created`; CLI `--sort-keys --no-timestamps`; byte-identical export test |
| T91 | Git-mergeable delta journals | done | issue #49; `docs/GIT_DELTA.md` and `scripts/merge-myc-delta.sh`; A+B equals one writer; duplicate keys reported in stats/verify; repeated puts replace instead of duplicating |
| T92 | Vant connector writes deltas | done | issue #51; `addAsync`/`addBulk`/`delete*` use `snapshot.append`/`deleteBulk`; base stays byte-identical; `compact` defaults to `never` with `compact()`; Node replay is last-write-wins and reports duplicate counts |
| T93 | Artifact recall path | done | issue #48; `stats()["scanned"]` says vectors/codes; `search(source="codes")`; `docs/LANES.md` vetting rule; pin where live recall is 1.0 and snapshot recall is lower |
| T94 | Shard lane/space guard | done | issue #47; portable shard manifest carries `lane`/`space`; Python and Node reject a shard whose lane hash or space disagrees; old manifests stay readable |
| T95 | Fit lifecycle and receipt | done | issue #46; explicit `db.refit()`; `fit_policy` warn/refit/error/ignore checked before encode; `fit_generation`/`fit_sha256`/`fit_basis`; saturation plus reconstruction; two-scale tests; old snapshots read as generation 0 |
| T96 | `MYCS4` section-directory snapshot | done | 64-byte header; sorted 32-byte section entries; CRC-32 per section; canonical manifest `content_hash`; record index/key/payload/code sections; Python writer/reader and Node reader; one-record range read; `MYCS3` remains default |
| T97 | SQL L1 write slice | done | single-table INSERT/UPDATE/DELETE; expression and parameter values; type coercion; duplicate-key and primary-key-update rejection; pgwire command tags; writable server with `--read-only` opt-out |
| T98 | Query budget and explain | done | `search_with_budget`; recall/latency/bytes/candidate/probe/source budgets; deterministic `SearchExplain`; honest `None` recall for approximate paths; CLI `search --budget`/`--source` |
| T99 | Local lane catalog | done | `LaneCatalog` with `private/` then `public/` roots; data-only `LaneSpec` records verified against canonical hashes; release writes the public spec and removes the private entry; CLI `lane-add`/`lane-list`/`lane-show`/`lane-release` |
| T119 | Cut 0.2.0 | done | tag `v0.2.0` at `74b6e31`; dry run green; release run `48934572916` fully green; all four public projects publish 0.2.0; npm and both PyPI projects carry provenance. The first run failed pure PyPI and npm until their trusted publishers were fixed. Report: `labs/reports/T119_RELEASE.md` |
| T120 | 0.2.0 public surface sweep | done | `/releases` page with registry and provenance links; footer/nav link; stale homepage "Not yet" claims replaced with shipped HTTP API, SQL, branches, backups, transactions, replication, and shards; lane evidence now labeled with its measured code version; sitemap rebuilt |
| T121 | 1M memory, reopen, and bounded S3/S5 evidence | done | 1M SIFT1M `e8ivf` warm/reopen: recall 0.99799, p50 87.87 ms, 9.98 QPS, 10.4 GB peak, 105.6 s reopen; bounded 200k 4-shard slice; 60 s soak and 200/200 MYCS4 fuzz; reports `labs/reports/T121_MEMORY.md`, `S3_SHARDS.md`, `S5_RELIABILITY.md` |
| T122 | Token-scoped remote MYCS4 access | done | `SnapshotServer` + `serve-snapshots` serve named MYCS4 files with HEAD/Range/ETag and read/write/admin bearer scopes; optional per-token snapshot ACL; `RemoteSnapshot.open(token=...)`, `--token-file`/`--token-env`, Node `token` parity; report `labs/reports/T122_REMOTE_TOKENS.md` |
| T123 | Query-path v1: native f32 IVF scan | done | 1M SIFT1M `e8ivf` nprobe 8: recall 0.99849, p50 13.48 ms, p95 20.25 ms, p99 23.00 ms, 65.7 QPS, 9.62 GB peak; native f32 full/subset scan, AVX2/FMA kernel with scalar fallback, Rayon rows, cached per-cell ids, chunk scan without gather/upcast, query breakdown; p50 target met; p99 was open at this revision and T132/T164 later closed it; report `labs/reports/T123_QUERY_FAST_PATH.md` |
| T124 | E8 parity-tie shadow fix | done | Python parity repair uses stable coordinate order; native and Node already use index order. The soak vector that clipped two equal-magnitude coordinates now encodes identically in Python, native, and Node. Full `MYCELIUM_NATIVE=shadow` suite: 831 passed. Tests: `tests/test_native_bridge.py`, `tests/codec_golden.test.mjs` |
| T125 | AArch64 NEON f32 scan | done | `l2_f32_neon` uses four f32 lanes with `vmlaq_f32`; `l2_kernel()` selects it on aarch64. `cargo check --target aarch64-unknown-linux-gnu --features python` clean; ARM CI run `49024576161` passed native-python and the aarch64 wheel. No aarch64 latency measurement yet; report `labs/reports/T125_AARCH64_NEON.md` |
| T126 | WAL frame checksums | done | `MYCW2` frames carry CRC-32; mutation fails replay and reports `reason: "checksum"`; `MYCW1` remains readable and is rewritten as `MYCW2` on append. Tests: `tests/test_wal.py`; report `labs/reports/T126_WAL_CHECKSUMS.md`; docs: `docs/FORMAT.md`, `docs/DB.md` |
| T127 | Persisted payload index | done | Snapshot stores canonical postings plus payload SHA-256; `build_payload_index()`/`build-payload-index` persist; valid state loads on open; stale state falls back to lazy rebuild. Tests: `tests/test_payload_index.py`, `tests/test_cli.py`; report: `labs/reports/T127_PERSISTED_PAYLOAD_INDEX.md` |
| T128 | Incremental payload index maintenance | done | Loaded indexes apply per-key `add`/`replace`/`remove` on puts, updates, deletes, batches, and WAL replay; no full invalidation; ordered duplicate values are key-sorted for exact removal; receipt now checks `mutation_updates_index`. Tests: `tests/test_payload_index.py`, `tests/test_filter_index_receipt.py`; report: `labs/reports/T128_INCREMENTAL_PAYLOAD_INDEX.md` |
| T129 | Compact payload-index state | done | Snapshot writes `MYPI` binary columnar postings with varints, key indexes, canonical value tags, and digest; legacy JSON still loads; 10k state 101,465 B vs 619,379 B JSON (83.62% saved). Tests: `tests/test_payload_index.py`; receipt: `labs/data/payload_index_state.json`; report: `labs/reports/T129_PAYLOAD_INDEX_STATE.md` |
| T130 | Node payload index | done | `payload-index.js` mirrors Python candidates; Node search, scan, count, update-where, and delete-where use candidates; `MyceliumSnapshot.search` accepts a row subset; compiled predicate still applies. Tests: `tests/payload_index_node.test.mjs`; report: `labs/reports/T130_NODE_PAYLOAD_INDEX.md` |
| T131 | Snapshot-isolated scans | done | `MyceliumDB.scan_view()` captures sorted keys, deep-copied payloads, optional vectors, prefix and predicate; `ScanView.page()` keeps cursor semantics; live `scan()` stays non-isolated. Tests: `tests/test_scan.py`; report: `labs/reports/T131_SCAN_SNAPSHOT.md` |
| T132 | Int8 candidate scan and GIL-free concurrent search | done | IVF builds a per-dimension int8 decoded view and scans it with `nearest_l2_subset_i8_f32` (AVX2/FMA, scalar elsewhere); exact f32 rerank keeps neighbors. Native scans release the GIL. 1M SIFT E8-IVF nprobe 8: recall 0.998492, p50 4.91 / p99 7.81 ms, 182.2 QPS, RSS 9,734 MB. HTTP c1/c4/c8 p99 9.79/14.85/17.83 ms at nprobe 8/2/1, QPS 151/516/393. Reports: `labs/reports/T132_QUERY_FAST_PATH.md`, `labs/reports/S4_QUERY_SLO.md`; receipts `labs/data/t132_q8.json`, `labs/data/s4_q8_*.json` |
| T133 | Native int8 quantizer | done | `quantize_i8_f32` builds the IVF q8 view in two Rayon passes; byte-identical to NumPy. 1M x 128: 0.256 s / 122 MB transient RSS versus 0.323 s / 976 MB; cold reopen first search 392 ms versus 467 ms. Report: `labs/reports/T133_NATIVE_QUANTIZE.md`; receipts `labs/data/t133_q8.json`, `labs/data/t133_quantize_*.json` |
| T134 | SQL aggregates and grouping surface | done | Single-table `count`/`sum`/`avg`/`min`/`max`, `DISTINCT` aggregate arguments, `GROUP BY`, `HAVING` with aliases, alias ordering, empty-input semantics, and SQLSTATE `42803` grouping checks are documented and tested; `version()` reports 0.2.0. Docs: `docs/SQL.md`; tests: `tests/test_sql_engine.py` |
| T135 | `SELECT DISTINCT` | done | Parser flag and executor dedupe projected rows before `LIMIT`/`OFFSET`; vector ordering is rejected with `0A000`. Tests cover ordered distinct, limit-before-dedupe, NULL values, `SELECT DISTINCT *`, and the vector-order rejection. Docs: `docs/SQL.md`; tests: `tests/test_sql_engine.py` |
| T136 | Release the decoded IVF matrix after q8 | done | The q8 candidate view is the normal scan path; the decoded float32 code matrix is rebuilt from stored codes only for code-space reads or a pre-q8 fallback. Saves about 366 MiB steady RSS on 1M x 128; add-after-release rebuild is covered. Report: `labs/reports/T136_DECODED_RELEASE.md`; receipt: `labs/data/t136_memory.json`; test: `tests/test_ivf.py` |
| T138 | Automatic 1M index profile | done | `index="auto"` is the default for new stores: exact flat below 50k vectors, then e8ivf for 8-aligned dims or ivf for 4-aligned dims. Resolved index persists; existing snapshots keep their index. E8/D4 batch encoding cuts a 1M SIFT build from ~295 s to 54.8 s. 1M SIFT: 0.971 recall@10, direct p50/p99 3.38/5.96 ms, HTTP c4 p99 19.47 ms, 2.26 GiB steady RSS. Report: `labs/reports/T138_AUTO_PROFILE.md`; receipt: `labs/data/t138_auto_profile.json`; tests: `tests/test_auto_index.py`, `tests/test_e8.py`, `tests/test_d4.py` |
| T139 | 24-hour soak and crash matrix | done | Bounded 1M SIGKILL/replay/reader drill passes 3/3; T228 completed the 24-hour soak gate. `python -m experiments.durability_drill --path /tmp/sift1m.db --cycles 3 --crash-after 2.0`; receipt: `labs/data/t139_crash_matrix.json` |
| T140 | Format freeze for 0.3.0 | done | Frozen magic/header versions, default descriptor digests, snapshot meta v1; `tests/test_format_freeze.py`; report `labs/reports/T140_FORMAT_FREEZE.md`. 0.3.0 tag/publish remains |
| T141 | Compact vector and code storage | done | float32 vector rows, int8 E8 codes with promotion, 1.41 GiB steady RSS, 224 MB snapshot; report `labs/reports/T141_COMPACT_STORAGE.md` |
| T142 | Copy-on-write replica memory | done | Four forked 1M workers share 1.33 GiB PSS; native Rayon disabled after fork by default; `--native-in-workers` opt-in |
| T143 | Adaptive nprobe and batch search | done | `adaptive_nprobe`/`adaptive_extra`, `search_batch()`, HTTP search-batch; 1M recall 0.969 -> 0.985 at adaptive 1.4 |
| T144 | Chunked index build and receipts | done | 10k fit sample, 100k adds, 50k receipt chunks; build peak 4.61 GiB |
| T145 | Snapshot compression and layout | done | `persist_index=False` drops 1M snapshot 224.0 MB -> 178.5 MB (-20.3%) and rebuilds on open; `snapshot_compresslevel` 0-9; receipt `labs/data/t145_snapshot_layout.json` |
| T137 | Share exact vectors with the IVF index | done | The index reranks from the store's vector row list instead of a second exact matrix. Saves about 976 MiB steady RSS on 1M x 128; incremental adds and warm-snapshot reloads reattach the rows. Report: `labs/reports/T137_VECTOR_ROW_SHARING.md`; receipts: `labs/data/t137_memory.json`, `labs/data/t137_latency.json`, `labs/data/t137_service.json`; tests: `tests/test_kv.py`, `tests/test_ivf_memory.py` |
| T150 | Coreforge site migration | done | Replace the Python-generated `web/dist` with the coreforge React shell and Jekyll docs at `docs.creadev.org/mycelium`. PR #70 merged as `0f12f8d`; production Pages build green; 27/27 routes, 25 legacy redirects, 27 sitemap URLs, headers, docs, and the production receipt smoke pass. Plan: `labs/COREFORGE_MIGRATION.md`; ADR-56 |
| T151 | Web/docs polish pass | done | Home CTAs point at `/hobbyist` and `/developer`; internal route links use `Link`; the suite launcher lists the family apps; docs add `/install` with Python, Node, and CLI quickstarts; `test_docs_links_resolve_to_a_docs_page` guards docs URLs; coreforge PR #183 fixes the `react-router-dom` build warning |
| T152 | Community audit ladder and durable ops profiles | done | `scripts/ops/audit.py` + wrappers; durable `~/.local/share/mycelium/audit`; smoke/1h/6h/24h and SIFT 100k/1M; audit envelope; 100k recomputes exact truth; 1M and 24h are opt-in, never init defaults; `docs/AUDIT.md`, nav, README, marketing lanes |
| T153 | Manifest and HTTP hardening | done | Backup/branch/changefeed reject unsafe manifest paths; remote reader rejects non-http(s) schemes and redirects; HTTP `/v1/query` defaults to the 1000-row cap and rejects a null bypass; tests cover each |
| T154 | Opt-in community lane solves | done | `audit.py solve` and `soak --solve-jobs` run the existing data-only `lane_worker`; receipts report measured solves/hour and a parallel upper bound; no upload; docs explain the estimate and marginal cost |
| T155 | Content truth pass for marketing | done | Refreshed README/HUMANS/LEGAL/SECURITY/AGENTS; replaced privacy/terms placeholders with real data-handling and site terms, including Cloudflare Zaraz/GA4, cookies, retention, privacy rights, naming/non-affiliation, and no-warranty copy; qualified decoder, recall, snapshot, and historical-receipt claims; corrected replication/status/test counts; added `test_web_marketing` guards for the removed fiction and legal route metadata |
| T158 | Suite chrome and content cleanup | done | Footer credits Creadev.org and links https://creadev.org; web and docs app launchers list all 20 suite apps; docs sidebar links back to mycelium.creadev.org; stale coreforge version references, test counts, and MYCS4 "planned" copy corrected; Agent page documents exit code 4 |
| T159 | Packstruct and poststruct content gates | done | Exact devDeps `packstruct@1.1.5` and `poststruct@1.5.0`; site pack `packs/public/mycelium-content/` covers footer, suite apps, audience/legal copy, install surfaces, release ledger, sitemap, theme boot, and stale copy; `npm run lint:packs` gates the pack tree; `npm run content` composes pack lint + tree gates; poststruct audits through `coreforge check-shipped`; web CI runs both after the build |
| T160 | 0.3.0 boundary hardening | done | PR #71 squashed into `staging` at `09c238d`, then fast-forwarded to `main`; snapshot `index_kwargs` cannot override path/dim/index and must be finite; remote readers reject cross-origin redirects; changefeed, ACL, pgwire, HTTP timeout, and prune/gc inputs validated; 968 Python at T160 (current suite 943 Python, 17 native tests skipped, 960 with the native wheel), 247 Node, 27 sidecar tests; CI green on Python 3.11/3.12, native wheels, rust, npm-pack, web, and scale-gate; 0.2.0 npm/PyPI/native/crates dry-runs pass |
| T163 | Cut the 0.3.0 release | done | docs/dependency truth pass and 0.3.0 Rust/native/Python/npm dry-runs are green: `cargo publish --dry-run` packages 19 files / 30.8 KiB compressed, the native wheel imports and passes 28 bridge tests, `npm pack` is 15 files / 262.9 kB, and PyPI wheel + sdist build; pre-release hardening replaces SQL `LIKE` regex backtracking with a wildcard matcher, rejects oversized `MYCS4` canonical numbers, rejects symlinked backup/branch artifacts, caps HTTP replication bodies at 64 MiB, and moves `pyo3` to 0.29.3 plus `numpy` 0.29.0 (RUSTSEC-2026-0176); a second pass verifies backup checksums before restore, rejects symlinked backup/branch/lane manifests and branch `HEAD`, turns search-budget, SQL/planner, CLI-vector, timeout, and fit-threshold numeric overflow into validation errors, and validates canonical JSON keys before sorting; gates: 970 Python, 247 Node, 16 Rust, 27 sidecar, `cargo audit` clean, docs/release checks green; bumped `pyproject.toml`, `mycelium/__init__.py`, `Cargo.toml`, `crates/mycelium-core/pyproject.toml`, `package.json`, both lockfiles, `CHANGELOG.md`, and the generated release ledger; tag `v0.3.0` is pushed at `a92c88e`; release run `49229716769` is fully green and all four registries publish 0.3.0; the tag is the first live exercise of T161/T162 |
| T164 | 0.3.0 1M p99 confirmation | done | 1M SIFT1M `e8ivf` nprobe 8, 200 queries, compact, warm index/reopen, 8 GiB cap: recall@10 0.998995, p50 5.60 ms, p95 6.40 ms, p99 6.65 ms, 177.4 QPS, 4,815.7 MB peak RSS, shell guard 5.73 GB; direct p99 20 ms gate met; HTTP concurrency 4 at nprobe 8 is p99 24.92 ms, so T137 nprobe 4 remains the service setting; compact reopen recall is 0.9945 on 1,000 queries (decoded-vector rerank), below the 0.995 lane floor; report `labs/reports/T164_1M_P99.md`; receipt `labs/data/t164_1m_p99.json` |
| T166 | 1M service thread budget and auto list tuning | done | `serve-http --native-threads 1` stops per-request Rayon oversubscription; `--nprobe`/`--candidates` override the stored IVF settings; auto profile uses one list per 4,096 vectors capped at 256 and probes ~9%. 1M SIFT E8-IVF, c4, 200 queries: default 4 threads recall 0.9695/p99 17.39 ms/340 QPS; 1 thread p99 14.15 ms/401 QPS; `nlist=244, nprobe=12, candidates=150` recall 0.9695/p99 13.42 ms/504 QPS; auto `nlist=244, nprobe=23` recall 0.9890/p99 15.04 ms. Build +0.3 s, snapshot +1%, peak RSS flat. Report `labs/reports/T166_SERVICE_THREADS.md`; receipts `labs/data/t166_*.json`; tests `tests/test_native_bridge.py`, `tests/test_auto_index.py`, `tests/test_cli.py`, `tests/test_query_slo.py`; PR #79 |
| T165 | 0.3.0 100k and 10M streaming confirmations | done | 100k SIFT subset, 4 key-hash shards, `e8ivf`, nprobe 8, compact/warm: recall@10 0.9950, p50 2.39 ms, p99 3.92 ms, 356.5 QPS, 318.3 MB peak RSS; 10M synthetic, 8 key-hash shards, `flat`, native 0.3.0: recall@10 0.9940, p50 1005.65 ms, p99 1098.04 ms, 0.92 QPS, 3,971.9 MB peak RSS, 845.729 s build, 1,849,228,840 B snapshot, no failures; 10M used `--isolate-shards`, `--max-rss-mb 6000`, `--resume`, and an 8 GB process-tree guard; temp shard tree removed; report `labs/reports/T165_STREAM_030.md`; receipts `labs/data/stream_100k_030.json`, `labs/data/stream_10m_030.json` |
| T167 | 0.3.0 root docs refresh | done | README, HUMANS, DEPLOY, LEGAL, AGENTS, docs/index, docs/PUBLISHING, docs/NATIVE, docs/BENCHMARK, docs/SOAK, labs/PRD, labs/PRD_INDEX, labs/README, and horcrux/README now agree on 0.3.0, four native wheels, 975 Python / 247 Node, T163 release evidence, and the durable-host 24-hour next gate. Historical 0.2.0 notes stay; PR #80 |
| T168 | Remove version drift from static docs | done | Root docs, `docs/`, current-status `labs/` docs, legacy marketing copy, and site source no longer restate a product version; `/releases` remains the generated ledger. `scripts/generate_releases.py` and `check_published.py` read `pyproject.toml`; `check_release.py` checks `package-lock.json`, `Cargo.lock`, and rejects a version in `web/package.json`; `check_docs.py` rejects release-version literals outside CHANGELOG/TASKS/DECISIONS/reports; browser bench and lab receipts take the current version instead of hardcoded 0.1.0. 976 Python, 247 Node, 27 sidecar, docs/release/ledger/site checks green; PR #81 |
| T171 | Search plan calibration | done | `experiments/search_perf.py` sweeps 71 fixed/adaptive E8-IVF plans with exact truth and writes `mycelium-search-perf@1`; `SearchCalibration`/`SearchPlan` select the lowest-p99 measured fixed row for a recall/p99 request, and `search_with_budget(calibration=...)` reports the measured recall instead of `None`; synthetic 100k x 64, 1M x 64, digits, nlist, cell-scale, and training-sample receipts committed; T166 SIFT1M auto profile is the default; report `labs/reports/T171_SEARCH_PERF.md` |
| T172 | Calibration-backed CLI and HTTP search | done | `mycelium search --calibration` and `serve-http --calibration` load `mycelium-search-perf@1` receipts; `HttpApiServer`/`HttpReplicaCluster` validate index and dimension at startup, `/health` reports the receipt identity, and an unbudgeted calibration selects the lowest-latency measured fixed plan; 62 targeted tests; report `labs/reports/T172_CALIBRATION_SURFACE.md` |
| T173 | Pure-Python top-k fallback | done | `mycelium/store/l2.py` uses `argpartition` plus distance/index `lexsort` when `k < rows`, stable argsort when `k` covers the set; native tie order preserved; 100k x 64 top-10 fallback 5.30-5.80 ms -> 1.32-1.77 ms; 2 tests; report `labs/reports/T173_TOPK_FALLBACK.md` |
| T174 | WAL damage visibility and append rollback | done | `read_records(repair=False)` reports a damaged tail with `deferred: true` and leaves the file untouched; `append_records()` truncates a failed write/fsync back to its previous length; `_replace()` cleans its temporary file; `experiments/reliability.py` adds checksum, read-only, and fsync-failure scenarios; stale S5/FINDINGS WAL claims corrected; report `labs/reports/T174_WAL_INTEGRITY.md`; tests `tests/test_wal_integrity.py` |
| T175 | Coreforge 1.5.1 site and docs update | done | `coreforge` moves from 1.5.0 to 1.5.1; the adopter parity gate now reads `web/src/themes/active.css`, so `coreforge doctor` passes; `package.json`, `package-lock.json`, and `.coreforge/stamp.json` carry 1.5.1; shell `docs/cli.md` and `docs/theme.md` stay omitted; web build passes, docs Jekyll build is CI-only here; report `labs/reports/T175_COREFORGE_151.md` |
| T176 | Coreforge 1.7.0 site and docs update | done | `coreforge` moves from 1.5.1 to 1.7.0; `poststruct` moves to exact `1.6.0`; the docs lane moves to freestruct `1.6.0`; `check-lock` passes 10 pins; `coreforge doctor` and the 27-route web build pass; shell `docs/shell-cli.md` and `docs/theme.md` are adopted under a Site rig nav section; report `labs/reports/T176_COREFORGE_170.md` |
| T178 | SQL transactions and savepoints | done | pgwire sessions fork a connection-local `Engine`; `BEGIN`/`START TRANSACTION`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`, and `ROLLBACK TO SAVEPOINT` stage writes and commit one `write_batch` frame; `Transaction` now overlays `scan`, `search_with_budget`, `in`, and `len`, and exposes savepoints; `ReadyForQuery` reports `I`/`T`/`E`; errors abort until rollback, and `ROLLBACK TO SAVEPOINT` recovers; HTTP `/v1/query` rejects transactions; docs `docs/SQL.md`, `docs/TRANSACTIONS.md`; tests `tests/test_sql_engine.py`, `tests/test_sql_pgwire.py`, `tests/test_transactions.py`, `tests/test_http_api.py`; report `labs/reports/T178_SQL_TRANSACTIONS.md` |
| T179 | PostgreSQL dialect corpus and real-client certification | done | 36 golden cases in `sql/corpus/postgres/corpus.json` cover projection, filters, vector order, aggregates, DML, transactions, savepoints, abort state, `EXPLAIN`, and expected SQLSTATE failures; `python -m experiments.sql_corpus` writes `labs/data/sql_corpus_receipt.json`; `pg8000` joins the dev extra and `tests/test_pgwire_pg8000.py` certifies a real Python driver over pgwire; direct `Engine.execute` now aborts a transaction on any statement error; docs `docs/SQL.md`; report `labs/reports/T179_SQL_CORPUS.md` |
| T180 | SQL joins, subqueries, and CTEs | done | parser and executor support inner/left/right/full/cross/self/`USING` joins, derived tables, non-recursive `WITH` CTEs with column aliases, and scalar/correlated/`IN`/`EXISTS` subqueries; `alias.*`, qualified columns, ambiguity errors, and `EXPLAIN` nested-loop plans; read-only cross-collection catalog tables; nested-loop guard at 1,000,000 pairs; corpus grows to 59 cases with a `tenants` table; `tests/test_sql_c4.py`; report `labs/reports/T180_SQL_JOINS.md`; merged at `11d41fc` |
| T181 | PostgreSQL `pg_catalog` compatibility views | done | add `pg_namespace`, `pg_class`, `pg_attribute`, `pg_type`, and `pg_tables` views with stable public/table OIDs; add `pg_table_is_visible`, `pg_get_userbyid`, `format_type`, `has_table_privilege`, and `current_schemas`; share type OIDs in `mycelium/adapters/sql/types.py`; corpus grows to 67 cases; tests `tests/test_sql_catalog.py`; merged at `01073db` |
| T182 | PostgreSQL index and constraint catalogs | done | add `pg_index`, `pg_constraint`, and `pg_indexes`; model the implicit `<table>_pkey` primary-key index with OIDs from `20000` and constraint OIDs from `21000`; `pg_class` lists table and index relations, `pg_attribute` lists index key attributes, and `pg_tables.hasindexes`/`pg_class.relhasindex` are true; corpus grows to 71 cases; tests `tests/test_sql_catalog.py`, `tests/test_pgwire_pg8000.py`; report `labs/reports/T182_SQL_INDEX_CATALOG.md` |
| T183 | PostgreSQL `RETURNING` | done | add `RETURNING` to `INSERT`, `UPDATE`, and `DELETE`; support `*`, `table.*`, expressions, aliases, and empty results with columns; validate returning expressions and duplicate keys before writing; expose columns over pgwire and HTTP; corpus grows to 75 cases; tests `tests/test_sql_engine.py`, `tests/test_pgwire_pg8000.py`, `tests/test_http_api.py`; report `labs/reports/T183_SQL_RETURNING.md` |
| T184 | MySQL grammar adapter | done | `mycelium/adapters/sql/dialect.py` selects `postgres` or `mysql`; MySQL accepts backtick/ANSI identifiers, `?` parameters, `#` comments, backslash escapes, `LIMIT offset, count`, `SHOW TABLES`, and `CONCAT`/`IFNULL`/`NULLIF`; `Engine`, `python -m mycelium.connectors.sql --dialect`, `serve-http --sql-dialect`, and the replica cluster thread the dialect; `sql/corpus/mysql/corpus.json` has 15 cases and writes `labs/data/sql_corpus_mysql_receipt.json`; tests `tests/test_sql_dialects.py`, `tests/test_sql_corpus.py`, `tests/test_http_api.py`; report `labs/reports/T184_SQL_DIALECTS.md` |
| T185 | Dialect capability contract | done | `Dialect` carries `returning`, function allowlists, and SQLSTATE-to-engine error mapping; MySQL rejects `RETURNING` and PostgreSQL-only functions, and PostgreSQL rejects MySQL-only functions; `VERSION()` is dialect-aware; parser accepts `SET NAMES` / `SET CHARACTER SET` / `SET SESSION|GLOBAL` startup probes; tests `tests/test_sql_dialects.py` |
| T186 | MySQL wire first slice | done | `mycelium/connectors/sql/mysql_wire_server.py` implements handshake v10, `mysql_native_password` trust auth, `COM_QUERY`, text result sets, OK/ERR/EOF packets, `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`, `COM_RESET_CONNECTION`, `COM_SET_OPTION`, multi-statement status flags, and SQLSTATE-to-MySQL error numbers; `python -m mycelium.connectors.sql --wire mysql` defaults to port 3306; `pymysql>=1.1` joins the dev extra; `tests/test_mysql_wire.py`, `tests/test_mysql_pymysql.py`; receipt `labs/data/mysql_wire_receipt.json` (9/9); docs `docs/SQL.md`; report `labs/reports/T186_MYSQL_WIRE.md` |
| T187 | MySQL wire hardening (C7b) | done | `COM_STMT_PREPARE`/`EXECUTE`/`CLOSE`/`RESET` with typed parameters and binary rows; `COM_FIELD_LIST`; `SHOW VARIABLES`/`COLUMNS`/`FIELDS`/`WARNINGS`; `@@variable`; `information_schema.schemata`; TLS terminates at a proxy; MySQL Connector/Python prepared receipt 6/6; tests `tests/test_mysql_wire.py`, `tests/test_mysql_connector.py`, `tests/test_sql_dialects.py`; docs `docs/SQL.md`; report `labs/reports/T187_MYSQL_HARDENING.md`; ADR-58 |
| SQ0 | SQLite/D1 corpus and unsupported list | done | `sql/corpus/sqlite/corpus.json` (21 cases, 29 steps); `planned.json` (14 features by gate); `unsupported.json` (15 features, 8 never / 7 later); `experiments/sqlite_corpus.py`; receipt `labs/data/sqlite_corpus_plan.json`; tests `tests/test_sqlite_corpus.py`; report `labs/reports/SQ0_SQLITE_CORPUS.md` |
| T188 | Vectorized IVF candidate handoff | done | `D4IVFPQIndex._scan_sorted` returns candidate ids as a NumPy array; `search` maps the whole array through `_decoded_order` in one vectorized operation and keeps the existing rerank/tie order; report `labs/reports/T188_QUERY_HOTPATH.md` |
| T189 | Build-memory and atomic-flush slice | done | `D4IVFPQIndex.add(..., keep_vectors=False)` and `add_matrix` avoid a retained float32 row copy; `MyceliumKV.flush()` writes `<snapshot>.tmp`, fsyncs, atomically replaces, and removes the temporary file on failure; 1M build peak falls 3321.5 -> 2817.1 MB; report `labs/reports/T189_BUILD_FLUSH.md` |
| T190 | Vector-shard batching, compact reopen, and streaming build | done | `VectorShardedDB.put_many()` groups by routed shard into one WAL frame per shard, keeps the last duplicate value, and removes a moved key from its old shard; `open()` trusts the recorded compact assignment and still rejects duplicate keys; `experiments/vector_stream_scale.py` builds 1M in 87 s at 2.57 GB peak RSS, writes 118.9 MB, and reads 17.1% of bytes at `nprobe=1`; report `labs/reports/T190_VECTOR_STREAM.md`; receipts `labs/data/vector_stream_1m*.json` |
| T191 | Reliability slice and 600 s soak | done | the bounded slice runs 17 scenarios, including shared readers, writer-blocks-reader, and snapshot-flush failure; the 600 s soak did 27,476 cycles / 2,649,435 operations with 0 errors, `verify()` true, and RSS 48.8 -> 59.7 MB; report `labs/reports/T191_RELIABILITY.md`; receipt `labs/data/s5_soak_600.json` |
| T192 | Search-performance regression gate | done | `experiments/search_gate.py` compares two `mycelium-search-perf@1` receipts on the chosen plan (recall, p99, QPS, bytes/query); `search_perf` records `chosen`; `scale-gate.yml` builds a native-off 20k candidate and gates it against `labs/data/search_perf_baseline_20k.json`; report `labs/reports/T192_SEARCH_GATE.md` |
| T193 | Vectorized D4 batch build | done | `d4.quantize_batch` is batched, `d4.encode_batch` vectorizes small-coordinate keys with a scalar fallback, `D4ProductQuantizer.decode_batch` decodes unique keys per bounded chunk, `D4IVFPQIndex` drops the unused `_lists` build, and `l2` returns NumPy arrays to the candidate scan; 100k build 10.638 s -> 0.556 s (19.1x), search p50 1.476 ms -> 1.348 ms; tests `tests/test_d4.py`; report `labs/reports/T193_D4_BATCH_BUILD.md`; receipt `labs/data/t193_d4_batch_build.json` |
| T195 | SQL adapter dialect behavior extraction | done | `SqlAdapter` owns named-parameter prefixes, DDL/PRAGMA/EXPLAIN/INSERT-OR/ON-CONFLICT gates, rowid and `sqlite_master`, negative LIMIT, type coercion, comparisons/IN/BETWEEN, MySQL system variables/SHOW surfaces/version text, and SQLite payload-range pushdown; parser, planner, and executor call those methods instead of `dialect.name`; `dialect.name` remains only in error text; tests `tests/test_sql_dialects.py`; SQL corpora 75/75, 15/15, 36/36; D1 8/8 |
| T196 | SQL adapter review follow-up | done | `Engine.execute`/`describe` and the pgwire, MySQL, D1, and HTTP query doors now pass the engine's `SqlAdapter` object to `parse`/`split_statements` instead of only its `Dialect`, so a custom adapter's grammar hooks are honored end to end; planner helpers keep the `dialect=` keyword while accepting an adapter; regression tests `tests/test_sql_dialects.py::test_engine_uses_adapter_grammar_hooks`, `tests/test_sql_planner.py::test_planner_keeps_the_dialect_keyword`; full Python 1166, Node 249, sidecar 29, docs/release/extensions checks pass |
| T197 | SQL dialect completion (C8) | done | shared parser/executor now covers PostgreSQL `ON CONFLICT`, `ILIKE`, `DISTINCT ON`, JSON1 operators, window functions, aggregate `FILTER`, `CREATE TABLE`, `DROP TABLE`, `CREATE INDEX ... USING mycelium`, `ALTER TABLE ADD COLUMN`, and `TRUNCATE`; MySQL `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, `INSERT IGNORE`, `AUTO_INCREMENT`, DDL, JSON1, and windows; SQLite JSON1 `->`/`->>`, `WITHOUT ROWID`, `AUTOINCREMENT`, windows, savepoints, `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, and the documented `PRAGMA` set; `sql/corpus/{postgres,mysql,sqlite}` pass 83/83, 21/21, 46/46; tests `tests/test_sql_completion.py`; docs `docs/SQL.md`, `labs/PRD_COMPATIBILITY.md`, `labs/PRD_SQLITE.md` |
| T202 | SQLite `ATTACH DATABASE` (SQ11) | done | `ATTACH DATABASE '<path>' AS <schema>` opens another Mycelium snapshot read-only; schema-qualified SELECT/joins, attached `sqlite_master`, `PRAGMA table_info`, and `PRAGMA database_list` work; writes/DDL to attached schemas fail `0A000`; `.sqlite`/`.sqlite3`, primary path, reserved/duplicate schemas, missing/invalid files, and ATTACH in a transaction fail closed; D1 and HTTP reject ATTACH; corpus gains `attach-database` (47 cases / 119 steps) and `{extra:<name>}` path placeholders; tests `tests/test_sqlite_attach.py`, `tests/test_sqlite_http.py`, `tests/test_http_api.py`; report `labs/reports/SQ11_ATTACH_DATABASE.md`; SQ19 later makes attached snapshots writable and adds attached DML/DDL |
| T203 | SQLite `PRAGMA` setters (SQ12) | done | `PRAGMA user_version`, `application_id`, `journal_mode`, `synchronous`, and `foreign_keys` accept write-side assignments, validate values, and persist in `<database>.pragma.json` across reopen; `journal_mode` returns the new mode as a row; read-only stores, transactions, attached schemas, and catalog-only PRAGMAs fail closed; D1 and HTTP treat setters as writes; corpus grows to 48 cases / 129 steps; tests `tests/test_sqlite_pragmas.py`, `tests/test_sqlite_http.py`, `tests/test_http_api.py`, `tests/test_sql_embedded.py`; report `labs/reports/SQ12_PRAGMA_SETTERS.md` |
| SQ13 | `synchronous` fsync policy | done | `PRAGMA synchronous` maps to `store.fsync`: `OFF` disables fsync only with `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`; `NORMAL`/`FULL`/`EXTRA` keep it on because Mycelium has one durability switch; connection-local; tests `tests/test_sqlite_pragmas.py` |
| SQ14 | `journal_mode` storage policy | done | `wal` keeps the append/replay WAL and disables snapshot-on-write; `delete`/`memory`/`off` flush and remove the WAL; `truncate`/`persist` flush and leave a zero-byte marker; the mode persists in `<database>.pragma.json` and is reapplied on open; tests `tests/test_sqlite_pragmas.py` |
| SQ15 | Foreign-key parsing and enforcement | done | `REFERENCES` and `FOREIGN KEY` parse into a persisted catalog, single-column targets must be the parent primary key, `INSERT`/`UPDATE`/`DELETE` enforce `NO ACTION`/`RESTRICT`/`CASCADE`/`SET NULL`/`SET DEFAULT`, and `PRAGMA foreign_key_list|foreign_key_check` work; composite/deferred/non-primary targets fail closed; tests `tests/test_sqlite_foreign_keys.py` |
| SQ16 | Multi-table relational storage | done | schema v2 stores a `tables` list with per-table key prefixes (`documents` keeps `""`); vectorless tables are allowed for relational parents; `DROP TABLE` and `TRUNCATE` stay table-scoped; v1 schemas still load; `\x1f` is reserved; tests `tests/test_sqlite_ddl.py`, `tests/test_sqlite_foreign_keys.py`; docs `labs/PRD_SQLITE_PRAGMAS.md` |
| SQ21 | REPLACE parent actions and `legacy_alter_table` | done | `INSERT OR REPLACE` and `REPLACE INTO` run the parent-side `ON DELETE` plan before reinserting: `CASCADE`/`SET NULL`/`SET DEFAULT` act, `RESTRICT` fails `23503`, and `NO ACTION` succeeds on the same reinserted key; child cascade triggers fire and the replaced parent row does not. `PRAGMA legacy_alter_table` reads/writes a connection-local 0/1 value. Tests `tests/test_sqlite_foreign_keys.py` (32), `tests/test_sqlite_pragmas.py` (12); report `labs/reports/SQ21_REPLACE_FK.md` |
| SQ22 | SQLite rename and recursive triggers | done | `ALTER TABLE ... RENAME TO` moves the table storage keys to the new prefix and updates foreign-key parents, indexes, view SQL, and trigger targets/bodies; `ALTER TABLE ... RENAME [COLUMN] old TO new` migrates payload keys, key/vector roles, composite key columns, indexes, foreign-key parent columns, and dependent SQL. `PRAGMA recursive_triggers` is a connection-local 0/1 setting: 0 suppresses active-trigger re-entry and 1 allows it. `legacy_alter_table` now controls whether view and trigger body references are rewritten. Tests `tests/test_sqlite_rename.py` (9), `tests/test_sqlite_recursive_triggers.py` (2), `tests/test_sqlite_pragmas.py` (12); corpus 50/50, 143 steps; report `labs/reports/SQ22_RENAME.md` |
| T201 | In-process SQLite connector (SQ10) | done | `sql.embedded` opens a MyceliumDB, builds Catalog + Engine, and exposes execute/query, explicit transactions, context-managed close, read-only mode, and the one-writer lock with no HTTP or SQLite file format; `sqlite` aliases `sql.embedded`; tests `tests/test_sql_embedded.py`; report `labs/reports/SQ10_SQL_EMBEDDED.md` |
| T200 | SQLite triggers (SQ9) | done | single-statement `BEFORE`/`AFTER` `INSERT`/`UPDATE`/`DELETE` triggers, `WHEN`, `NEW`/`OLD`, `DROP TRIGGER`, `sqlite_master` rows, durable schema storage, self-recursion suppression; D1 trigger DDL is single-statement only; tests `tests/test_sqlite_triggers.py`; report `labs/reports/SQ9_SQLITE_TRIGGERS.md` |
| T199 | SQLite views (SQ8) | done | read-only `CREATE VIEW [IF NOT EXISTS]` / `DROP VIEW [IF EXISTS]`, optional column aliases, nested views, `sqlite_master` rows, durable schema sidecar storage, circular-view guard; D1 view DDL is single-statement only; tests `tests/test_sqlite_views.py`; report `labs/reports/SQ8_SQLITE_VIEWS.md` |
| T198 | SQLite active pipeline and D1 batch transactions (SQ7) | done | SQLite moved from a separate lane to an active dialect pipeline; `sql/corpus/sqlite/planned.json` carried SQ8-SQ11 at SQ7 completion; D1 batches execute in one transaction with rollback on failure and read-your-writes; DDL is single-statement; `experiments.sqlite_http_receipt` passes 11/11; new `sql-dialects` CI job runs PostgreSQL, MySQL, and SQLite corpora together; tests `tests/test_sqlite_http.py`; docs `docs/SQL.md`, `labs/PRD_SQLITE.md`, `labs/DECISIONS.md` ADR-60 |
| T194 | IVF range-scan distance evaluation | done | `l2.nearest_ranges_arrays` scans contiguous decoded-cell slices with cached row norms and the dot-product distance, avoiding the per-query `N x dim` gather and broadcast temporary; D4/E8 IVF p50 1.551/1.531 ms -> 0.481/0.483 ms (3.22x/3.17x) at 100k x 64D, 200 queries, with identical top-10 order; tests `tests/test_l2.py`, `tests/test_ivf.py`; report `labs/reports/T194_IVF_RANGE_SCAN.md`; receipt `labs/data/t194_ivf_range_scan.json`; PR #101 |
| T204 | Vectorized packed-codec batch paths | done | `PackedD4Codec`, `PackedE8Codec`, and `PackedResidualE8Codec` batch encode/decode in 8192-vector chunks and stay byte-identical to scalar, including the E8 parity tie; compact `put_many` 2.50 s -> 0.105 s, WAL replay 0.306 s -> 0.063 s, D4-PQ index build 0.897 s -> 0.100 s, E8-PQ 1.408 s -> 0.112 s at 5k-10k x 64D; tests `tests/test_packed.py`, `tests/test_packed_e8.py`, `tests/test_store.py`, `tests/test_e8.py`; report `labs/reports/T204_CODEC_BATCH.md`; receipt `labs/data/t204_codec_batch.json`; merged at `118b7b7` (#104) |
| T205 | Batched WAL frame encoding | done | `put_many`/`put_many_code` frames build into one `bytearray`, `None` payloads use a shared prefix, and internal records carry NumPy vectors and raw code bytes instead of Python lists and base64; frame bytes are unchanged for all seven operations at `MYCW1` and `MYCW2`; encode 5k x 64D `put_many` 30.05 ms -> 18.64 ms, `put_many_code` 15.00 ms -> 3.47 ms, plain `put_many` 92.0 ms -> 40.8 ms; tests `tests/test_wal.py`, `tests/test_store.py`, `tests/test_write_batch.py`; report `labs/reports/T205_WAL_BATCH.md`; receipt `labs/data/t205_wal_batch.json`; merged at `c01a060` (#105) |
| T206 | 10M native-wheel sandbox probe | done | published `mycelium-db-native==0.3.0`, `MYCELIUM_NATIVE=on`; 10M synthetic 64D, 8 compact key-hash shards, flat; build wall 420.6 s, snapshot 960.5 MB (96.05 B/vector), search RSS 2.3 GB, recall@10 0.9930, p50 506.03 ms, p99 631.79 ms, 1.74 QPS; `--resume` skips all eight shards and preserves build times; synthetic probe, not the SIFT 10M gate; report `labs/reports/T206_NATIVE_10M_SANDBOX.md`; receipts `labs/data/stream_10m_sandbox.json`, `labs/data/stream_10m_sandbox_resume.json`; merged at `1f2977f` (#106) |
| T212 | Parallel isolated shard builds | done | `--isolate-shards --workers 2` divides the 6 GB guard into 3 GB per child and builds two SIFT 10M e8ivf shards at once. Build+warm wall 533.1 s vs ~1,223.6 s serial (2.30x); query recall 0.990, p50 35.62 ms, p99 89.76 ms; peak 5.48 GB. Report `labs/reports/T212_PARALLEL_BUILD.md`; PR #114, merged at `c37dd47` |
| T213 | SIFT 10M stability rounds | done | Three independent query passes each at nprobe 40/48 on the T212 SIFT 10M index. nprobe 40 p50 35.69-36.09 ms, p99 84.07-86.88 ms; nprobe 48 p50 41.69-41.87 ms, p99 90.85-91.57 ms; recall 0.990/0.992 and RSS 5.48 GB every run; cold max 3.83-3.95 s. Report `labs/reports/T213_STABILITY.md`; PR #115, merged at `9e04e75` |
| T216 | Persist the IVF int8 scan matrix | done | `state_dict()` persists `q8`/`q8_scale`; `load_state()` restores them and skips the float32 decode. True SIFT 10M nprobe 40: p50 35.35 ms (same), p99 45.27 ms (was 89.76), max 46.77 ms (was 3,883.89), QPS 27.76 (was 13.38), RSS 3.39 GB (was 5.48), index 2.838 GB (+25.8%). Three passes; recall 0.990. Report `labs/reports/T216_Q8_CACHE.md`; PR #118, merged at `818d45b` |
| T226 | Graph lane, batch search, and larger IVF lists | done | Optional faiss HNSW `graph` lane with snapshot persistence; `nearest_batch`/`search_batch`; `--batch-queries`; `persist_q8=False`. True SIFT 10M graph M16 efS256: recall 0.998, p50 5.37 ms, p99 7.74 ms, QPS 187.17, RSS 4.01 GB, index 4.11 GB, build wall 2,446 s; batch p50 2.01 ms, QPS 498.52. e8ivf nlist 1024 nprobe 80: 0.990, 24.62 ms, p99 34.52 ms, QPS 39.14, index 2.90 GB. Report `labs/reports/T226_GRAPH_BATCH.md`; PR #120, merged at `f0099a0` |
| T227 | Chained 24-hour soak workflow | done | `.github/workflows/soak.yml` chains five explicit `soak-segment.yml` jobs with `needs`, artifact handoff, `--segment-seconds 19800`, and a final `complete`/zero-error check. Manual dispatch only; runbook `docs/SOAK.md`. Smoke run `49799017784`: all 5 jobs green, 60.098 s cumulative, 2,580 cycles, 246,970 ops, zero errors; receipt `labs/data/t227_soak_smoke.json`; report `labs/reports/T227_SOAK_WORKFLOW.md`. T228 completed the real 24-hour dispatch; report `labs/reports/T228_SOAK_24H.md` |
| T228 | S5 24-hour soak gate run | done | Run `49800274737` on `main` completed all five segments: `complete=true`, 86,400.048 s cumulative active time, 4,182,770 cycles, 403,635,305 operations, 0 soak errors, 0 WAL repairs, `verify_ok=true`, p50 8.721 ms, p99 71.989 ms, RSS 53.6 -> 242.6 MB, `retain_cycles=100`. Receipt `labs/data/t228_soak_24h.json`; report `labs/reports/T228_SOAK_24H.md` |
| T229 | Graph efficiency profiles on SIFT 10M | done | True SIFT 10M, 8 compact shards, 100 queries. M8 efC128 efS256: recall 0.978, p50 3.63 ms, p99 5.01 ms, 276 QPS, batch 1.25 ms / 803 QPS, RSS 3.69 GB, index 3.76 GB, build 1,534 s. M12 efC160 efS256: recall 0.996, p50 4.53 ms, p99 6.24 ms, 223 QPS, batch 1.77 ms / 564 QPS, RSS 3.89 GB, index 3.95 GB, build 1,969 s. M16 remains 0.998 at 5.37 ms / 187 QPS. Report `labs/reports/T229_GRAPH_PROFILES.md`; receipts `labs/data/stream_sift10m_graph_m8*.json`, `..._m12*.json` |
| T236-PERF | Product `ShardedDB` fanout on true SIFT | done | `experiments/product_fanout.py` opens an existing shard directory through `ShardedDB` and measures `search_workers` directly. True SIFT 1M, 8 compact graph shards, M12: 1.000 recall, 3.70 ms p50 / 279 QPS at 1.87 GB RSS with one worker; 2.13 ms p50 / 477 QPS with four workers; index-only 2.14 ms p50 / 474 QPS at 0.95 GB RSS; true SIFT 10M index-only 0.996 recall, 4.99 ms p50 / 205 QPS with one worker and 2.68 ms p50 / 375 QPS with four workers at 8.76 GB RSS. Receipts `labs/data/product_fanout_sift1m_{vectors,index_only}.json` and `labs/data/product_fanout_sift10m_index_only.json`; report `labs/reports/T236_PRODUCT_FANOUT.md` |
| T240-PERF | Bounded product shard search | done | `ShardedSearch` keeps `resident_shards` shards decoded and fans a query batch to each group. True SIFT 10M, 8 compact graph shards, 0.996 recall: `resident_shards=4`, 4 workers, 2.17 ms p50 / 2.92 ms p95 / 446 QPS at 9.79 GB RSS; `resident_shards=3` 2.60 ms p50 / 385 QPS at 7.85 GB; `resident_shards=2` 2.87 ms p50 / 352 QPS at 5.93 GB. Index-only r4 5.20 GB / 448 QPS. Checksums and metadata are checked on every group load. Receipts `labs/data/product_fanout_sift10m_bounded_*.json` and `labs/data/product_fanout_sift10m_build.json`; report `labs/reports/T240_BOUNDED_PRODUCT.md` |
| T242-PERF | Batched bounded product search | done | `ShardedSearch.search_batch(..., batch_queries=True)` sends the whole query list to each resident shard's `nearest_batch()`. True SIFT 1M, 8 compact graph shards, `resident_shards=4`, 4 workers: 1.000 recall, 760 QPS / 131.5 ms batch wall at 1.08 GB RSS, 1.53x the per-query 496 QPS. True SIFT 10M same root: 0.996 recall, 552 QPS / 181.0 ms batch wall at 9.81 GB RSS, 1.56x the per-query 355 QPS; T240 per-query reference was 446 QPS. Reports `labs/reports/T242_BATCHED_PRODUCT.md`; receipts `labs/data/product_fanout_sift1m_bounded_batch.json`, `labs/data/product_fanout_sift10m_bounded_vectors_r4_batch.json` |
| T241-SQL | Dialect string aggregates | done | MySQL/SQLite `group_concat`, MySQL `SEPARATOR`, SQLite two-argument form, and PostgreSQL `string_agg`; nulls skip, `DISTINCT` and window aggregates work, results cap at 1,000,000 characters. Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; tests `tests/test_sql_string_aggregates.py`; report `labs/reports/T241_STRING_AGGREGATES.md` |
| T243-SQL | Ordered string aggregates | done | Aggregate-local `ORDER BY` for PostgreSQL `string_agg`, MySQL `GROUP_CONCAT`, and SQLite `group_concat`; `ASC`/`DESC`, multiple keys, `DISTINCT`, `FILTER`, and window frames work; PostgreSQL/SQLite accept `NULLS FIRST`/`LAST`, MySQL rejects it, and nested aggregates in the order key raise `42803`. Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56 (164 steps); PostgreSQL and MySQL wire tests cover the ordered form; 50k-row bench 168.1 ms unordered vs 309.7 ms ordered; tests `tests/test_sql_string_aggregates.py`; receipt `labs/data/sql_bench_t243.json`; report `labs/reports/T243_ORDERED_STRING_AGGREGATES.md` |
| T244-SQL | MySQL multi-expression GROUP_CONCAT | done | MySQL accepts `GROUP_CONCAT(expr [, expr ...])`; each row's non-null values concatenate with no separator, rows join with `SEPARATOR` or comma, `DISTINCT` keys the whole tuple, and `ORDER BY`/`FILTER`/windows still work. SQLite's second argument remains the row separator. MySQL corpus 88/88 plus a multi-expression step; wire and executor tests; report `labs/reports/T244_MYSQL_GROUP_CONCAT_ARGS.md` |
| T246-SQL | Join-side payload-index pushdown | done | Join sides translate supported predicates through `to_json_filter()` and read candidates with `db.scan(where=...)`; the exact SQL predicate still guards every row. Simple-equality filters no longer disable the fast join count. 50k rows, d8: filtered join 83.71 -> 44.76 ms (1.87x), filtered join count 141.72 -> 26.78 ms (5.29x); a range matching half the table is unchanged. Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; tests `tests/test_sql_c4.py`; receipts `labs/data/sql_join_probe_t246.json`, `labs/data/sql_bench_t246.json`; report `labs/reports/T246_SQL_JOIN_INDEX.md` |
| T247-SQL | Index-aware join-side pruning | done | A bounded inner/left equi-join uses the distinct left join values as an `$in` candidate filter on the right payload index, so a filtered small left side does not materialize the whole right table. The exact join still runs; primary-key/vector joins, right/full joins, unsupported text collations, and value sets above the bound fall back. The fast count uses the same prefilter and consults `payload_candidates()` to avoid an extra scan on broad ranges. 50k rows, d8: left-filtered join 67.92 -> 7.96 ms (8.53x), left-filtered count 29.01 -> 5.70 ms (5.09x), right-filtered controls unchanged. Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; tests `tests/test_sql_c4.py`, `tests/test_sql_dialects.py`; receipts `labs/data/sql_join_probe_t247.json`, `labs/data/sql_bench_t247.json`; report `labs/reports/T247_SQL_JOIN_KEY_INDEX.md` |
| T249-SQL | Filtered-right-side join-key pruning | done | The join-key filter is symmetric. An inner join with only the right side filtered materializes the right side first, then prunes the left side through its payload index; a right join prunes only the left side, and a left join only the right side, so unmatched preserved rows stay. The fast join count does the same for a filtered right side. Primary-key/vector keys, CTEs, views, full joins, non-finite or non-scalar values, and MySQL text collations fall back. 50k rows, d8: right-filtered join 46.26 -> 6.94 ms (6.67x), right-filtered count 28.47 -> 5.50 ms (5.18x), left-filtered controls flat. Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; tests `tests/test_sql_c4.py`; receipts `labs/data/sql_join_probe_t249.json`, `labs/data/sql_bench_t249.json`; report `labs/reports/T249_SQL_REVERSE_JOIN_INDEX.md` |
| T235 | Product shard fanout and index-only handles | done | `ShardedDB` and `VectorShardedDB` accept `search_workers` and read-only `load_vectors=False` for graph shards. Parallel and sequential search match on keys, distances, and shard ids; invalid worker counts fail closed. Docs `docs/SHARDING.md`, `docs/VECTOR_SHARDS.md`; tests `tests/test_sharding.py`, `tests/test_vector_shard.py` |
| T234 | Bounded parallel shard fanout for graph search | done | `experiments/stream_scale.py --search-workers N` loads one group of N shards, warms, searches, releases, then loads the next group. True SIFT 1M, 8 compact graph shards, M12 efC160 efS256, 100 queries: sequential 3.67 ms p50 / 280.73 QPS; 2 workers 2.53 ms / 395.91 QPS; 4 workers 1.80 ms / 557.57 QPS at 1.03 GB RSS. True SIFT 10M: sequential 0.996 / 4.56 ms / 220.2 QPS / 3.79 GB; 2 workers 3.14 ms / 319.9 QPS / 5.75 GB; 4 workers 2.86 ms / 345.1 QPS / 9.66 GB. GC is paused during timed search and the RSS guard fails closed with `memory_budget`. `--graph-index-only` skips decoded vectors and fits all eight 10M shards: 2.48 ms / 388.43 QPS / 8.76 GB, or 1.69 ms / 593.03 QPS batch. Batch stays sequential at 1M: 1.24 ms / 809.66 QPS. Report `labs/reports/T234_PARALLEL_FANOUT.md`; receipts `labs/data/stream_sift1m_graph_m12_*.json`, `labs/data/stream_sift10m_graph_m12_search{1,2,4}.json` |
| T233-ROUTING | 32-shard vector routing on SIFT 1M | done | True SIFT 1M, 32 vector shards, `e8ivf`, 100 queries, exact subset truth. `nlist=256` per 31k-vector shard caps recall at 0.830 even at route 32; `nlist=32` route 8/16 reaches 0.961/0.967 at 10.49/20.28 ms; `index_nprobe=16` route 16 reaches 0.993 at 19.73 ms. The 1M graph control is 1.000 at 3.67 ms sequential / 1.80 ms bounded parallel. Rejected as the next 10M build; routing and per-shard IVF probes are now separate via `index_nprobe`. Report `labs/reports/T233_VECTOR_SHARD_ROUTING.md`; receipts `labs/data/vector_shard_sift1m_32*.json` |
| T232 | SQL scalar and MySQL collation parity | done | Shared scalar set across PostgreSQL, MySQL, and SQLite (math, string, `concat`/`concat_ws`, `greatest`/`least`, `strpos`/`instr`, `if`, `octet_length`, `substr` edge starts); MySQL case-insensitive string comparison, grouping, `DISTINCT`, set operations, joins, and ordering; MySQL NULL-first ascending / NULL-last descending and `NULLS FIRST`/`LAST` rejection; MySQL `AVG` over exact integers rounds to four decimals while approximate inputs stay float; MySQL text predicates fall back to adapter evaluation instead of the byte-ordered payload index. Shared conformance 15/15 each; corpora PostgreSQL 87/87, MySQL 85/85, SQLite 55/55. Tests `tests/test_sql_scalar_functions.py` (10), `tests/test_sql_dialects.py`, `tests/test_sql_conformance.py`; report `labs/reports/T232_DIALECT_PARITY.md` |
| T230 | SQL dialect completion | done | `INSERT ... SELECT` (including CTE, set-op, conflict, and `RETURNING` paths), `UNION`/`UNION ALL`/`INTERSECT`/`EXCEPT` with final ordering, `WITH RECURSIVE` with a 1,000-iteration/100,000-row guard, and read-only views shared by PostgreSQL, MySQL, and SQLite. `information_schema.tables` reports views as `VIEW`. Corpora: PostgreSQL 87/87 (128 steps), MySQL 85/85 (134), SQLite 55/55 (161). Tests `tests/test_sql_insert_select.py` (20 passed, 1 skipped), `tests/test_sql_set_ops.py` (25), `tests/test_sql_recursive_cte.py` (21) |
| T211 | True SIFT 10M probe | done | first 10M BigANN SIFT vectors (128D), 100 queries, exact L2 truth; 8 compact shards, e8ivf nlist 256. nprobe 32 0.988 @30.38 ms; 40 0.990 @35.33; 48 0.992 @42.36; flat 0.992 @260.94; 5.49 GB RSS under 6 GB. Report `labs/reports/T211_SIFT_10M.md`; PR #111, merged at `6aa8044` |
| T209 | Real 10M corpus ANN probe | done | `deep-image-96-angular` (9.99M x 96, real, angular; L2 on normalized vectors), 8 compact shards, e8ivf nlist 256: nprobe 8/16/32/64/128 recall 0.944/0.976/0.992/0.994/0.994 at p50 10.97/16.61/27.12/47.50/86.91 ms; flat control 0.995 at 227.46 ms; nprobe 32 is 8.4x faster at p50 for 0.003 recall loss; build peak 4.23 GB under a 6 GB guard; report `labs/reports/T209_REAL_10M.md`; receipts `labs/data/stream_10m_deep_*.json`; PR #108, merged at `88372e3` |
| T210 | D1/HTTP multi-table foreign keys | done | `Engine.fork()` copies connection-local `_synchronous` and `_foreign_keys`, so a D1 batch keeps `PRAGMA foreign_keys = ON`; D1/HTTP tests cover multi-table FK DDL, single-statement and batch enforcement, atomic batch rollback, cascade delete, and `PRAGMA foreign_key_check`; D1 receipt 16/16; tests `tests/test_sqlite_http.py` (13), `tests/test_sqlite_foreign_keys.py` (26); report `labs/reports/T210_D1_HTTP_FK.md`; merged at `6e4e330` (#112) |
| T214 | Release-lane docs and site truth pass | done | `web/src/pages/Releases.jsx`, `experiments/web_marketing.py`, `DEPLOY.md`, `docs/PUBLISHING.md`, `README.md`, `labs/PRD_INDEX.md`, and `labs/PRD_REPO.md` now point at `.github/workflows/publish.yml`, describe the rendered `publish`/`publish-pypi`/`publish-pypi-native`/`publish-crates`/`release`/`verify` jobs and `mode: publish|verify-only` dispatch, and carry coreforge 1.8.0; release docs no longer claim `release.yml` publishes or attaches all four artifact sets |
| T215 | Coreforge 1.8.1 and publish-lane readiness | done | `coreforge` moves to exact 1.8.1 in `package.json`, `package-lock.json`, and `.coreforge/stamp.json`; update conflicts resolved while keeping site docs shape and omitting colliding shell docs; `.github/workflows/release.yml` loses its `v*` tag trigger; `publish.yml` ports the 1.8.1 release-job fixes (find all artifacts, promote/assert a published release, wait for all publishers, upload native wheels); `publish-pypi`/`publish-crates` install Node + coreforge before the served-bytes proof; no tag or publish; report `labs/reports/T215_COREFORGE_181.md` |
| T217 | Verify-only rechecks all registries | done | `.github/workflows/publish.yml` `verify` originally downloaded the GitHub Release artifacts and ran `scripts/verify_release.py`, so `mode: verify-only` rechecked PyPI, native PyPI, crates.io, npm, and the GitHub Release; the rendered lane later dropped that script from `verify` (each publisher proves its own registry, `verify` checks npm and the GitHub Release, and `scripts/verify_release.py` is manual); `.github/workflows/release.yml` drops the dead tag-only `verify` job; workflow tests added; no tag or publish; report `labs/reports/T217_VERIFY_ONLY_ALL_REGISTRIES.md` |
| T218 | Dry-run mode for all publish lanes | done | `.github/workflows/publish.yml` adds `mode: dry-run`: npm package gate and pack, PyPI build and `twine check`, four-OS native build and install smoke, and `cargo package` run and upload workflow artifacts; registry uploads, OIDC, `release`, and `verify` are skipped; branch dispatch run `49769830693` passed with 7 artifacts; coreforge issue #234 tracks upstream support; report `labs/reports/T218_DRY_RUN_LANE.md` |
| T219 | Release workflow cleanup and verify-only dispatch | done | `.github/workflows/release.yml` drops the stale `dry_run` workflow input, unused `validate` version output, and the unused version read step; test pins the cleanup; Node CLI adds `--version`; `publish.yml` verifies the four registry artifacts before the coreforge ladders, splits the npm and GitHub Release ladders, requires release success in verify, requires a tag ref for release, guards manual `mode: publish` against untagged new versions, uses an unprotected `dry-run` environment, and names native artifacts `native-wheels-*`; verify-only run `49772520809` passed all four registry checks; run `49776496110` ran separate npm (fails on served 0.3.0 bin) and GitHub Release (PASS) steps; dry-run run `49776685188` passed all four build lanes with 7 artifacts; docs and AGENTS updated |
| T220 | Schema-migration parity | done | `DROP INDEX [IF EXISTS] [ON table]`, `ALTER TABLE ... DROP [COLUMN] [IF EXISTS]`, and rename table/column are shared by PostgreSQL, MySQL, and SQLite. `DROP COLUMN` migrates payload rows and refuses the primary key, vector column, indexed columns, foreign-key columns, and columns referenced by a view or trigger; `DROP INDEX` refuses `<table>_pkey`. Tests `tests/test_sql_migration.py` (13); corpora 84/84, 81/81, 51/51 (151 steps); report `labs/reports/T220_SCHEMA_MIGRATION.md` |
| T221 | MySQL corpus expansion | done | MySQL grammar corpus grows from 22 to 81 cases and 124 steps: filters, aggregates/`DISTINCT`, vector order, join variants, subqueries, CTEs, transactions/savepoints, `EXPLAIN`, JSON `->`/`->>`, `SHOW VARIABLES`/`COLUMNS`, `@@version_comment`, multi-row insert, windows, and DDL. Explicit rejection cases pin `RETURNING`, `ILIKE`, and `ON CONFLICT`. Corpora: PostgreSQL 84/84, MySQL 81/81, SQLite 51/51. Report `labs/reports/T221_MYSQL_CORPUS.md` |
| T222 | PostgREST-style HTTP read slice | done | `GET /rest/v1/{table}` builds a `SELECT` over the configured SQL `Engine` and `Catalog`. Supports `select`, `eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`like`/`ilike`, `in.(...)`, `is.null|true|false`, `not.`, `order`, `limit` (max 1000), and `offset`. Errors use `{code,details,hint,message}`; a missing table is 404 `42P01`. Tests `tests/test_postgrest.py` (6); docs `docs/POSTGREST.md`; report `labs/reports/T222_POSTGREST_READ.md` |
| T223 | SQL unsupported manifests and cross-dialect conformance | done | Adds `sql/corpus/{postgres,mysql,sqlite}/unsupported.json` (PostgreSQL 16, MySQL 16, SQLite 5). `experiments/sql_conformance.py` validates them, runs 15 shared cases on all three dialects, and records scan/vector `EXPLAIN` snapshots. Results: PostgreSQL 15/15, MySQL 15/15, SQLite 15/15; receipt `labs/data/sql_conformance.json`; tests `tests/test_sql_conformance.py` (4); report `labs/reports/T223_SQL_CONFORMANCE.md` |
| T208 | 10M e8ivf Gaussian probe and probe forwarding | done | `search_shards()` now forwards `--nprobe`/`--candidates` to `ivf`/`e8ivf` stores instead of silently using index defaults; 10M synthetic 64D Gaussian, 8 shards, nlist 256, warm, 100 queries: nprobe 8/64/128/256 recall 0.353/0.880/0.975/0.993, p50 11.77/66.21/123.33/185.17 ms, QPS 25.10/10.55/6.60/4.67, RSS ~2.95 GB; nprobe 8 is not competitive; flat f32 remains 0.9930 at 192.77 ms; test `tests/test_stream_scale.py`; report `labs/reports/T208_10M_E8IVF_GAUSSIAN.md`; receipts `labs/data/stream_10m_e8ivf*.json` |
| T207 | Exact flat index keeps float32 rows | done | `FlatIndex.add()` no longer casts float32 rows to float64; float32/float64 input keeps its dtype, other float kinds become float32, and non-float input stays float64; 2M x 64 synthetic, 50 queries, top-10, p50 100.360 ms -> 39.229 ms (2.558x), matrix 1,024,000,000 B -> 512,000,000 B, top-k ids agree; 10M synthetic rerun p50 506.03 -> 192.77 ms, p99 631.79 -> 304.52 ms, QPS 1.74 -> 3.94, RSS 2,305 -> 1,842 MB at the same 0.9930 recall; test `tests/test_auto_index.py`; harness `experiments/flat_dtype_bench.py`; report `labs/reports/T207_FLAT_F32.md`; receipts `labs/data/t207_flat_dtype.json`, `labs/data/stream_10m_flat_f32.json` |
| SQ1 | SQLite L0 `SELECT` dialect and corpus pass | done | `SQLITE` dialect in `DIALECTS`; `?`/`?NNN` and named parameters, block comments, `LIMIT offset, count` and `LIMIT -1`, case-insensitive `LIKE`, `CASE`, `typeof`, `sqlite_version`, `ifnull`, `INSERT OR REPLACE`/`IGNORE`, `ON CONFLICT DO NOTHING|UPDATE` with `excluded.*`, and `RETURNING`; `python -m experiments.sql_corpus --dialect sqlite` passes 21/21; receipts `labs/data/sql_corpus_sqlite_receipt.json`, `labs/data/sqlite_corpus_plan.json`; tests `tests/test_sqlite_corpus.py`, `tests/test_sqlite_dialect.py`; report `labs/reports/SQ1_SQLITE_SELECT.md` |
| SQ2 | SQLite DDL and remaining writes | done | `CREATE TABLE [IF NOT EXISTS]` with a `TEXT PRIMARY KEY` and one `BLOB` vector column, `DROP TABLE [IF EXISTS]`, declared `NOT NULL`, and a durable `<database>.schema.json`; SQLite-only and rejected inside transactions; `python -m experiments.sql_corpus --dialect sqlite` passes 26/26; receipts `labs/data/sql_corpus_sqlite_receipt.json`, `labs/data/sqlite_corpus_plan.json`; tests `tests/test_sqlite_ddl.py`, `tests/test_sqlite_corpus.py`; report `labs/reports/SQ2_SQLITE_DDL.md` |
| SQ3 | SQLite catalog and connection state | done | `sqlite_master`/`sqlite_schema` list the primary table and implicit `<table>_pkey` index; `rowid` maps to the primary key and stays out of `SELECT *`; `last_insert_rowid()` and `changes()` track the connection; `PRAGMA table_info|index_list|database_list`; SQLite-only and fail-closed for unknown pragmas; `python -m experiments.sql_corpus --dialect sqlite` passes 33/33; tests `tests/test_sqlite_sq3.py`, `tests/test_sqlite_corpus.py`; report `labs/reports/SQ3_SQLITE_CATALOG.md` |
| SQ4 | D1-style HTTP endpoints | done | `POST /query` and `POST /execute` plus `/d1/...` and `/v1/d1/...` aliases; always SQLite grammar; D1 envelope with column-keyed `results` and `meta.changes`/`last_row_id`/`changed_db`/`rows_read`/`rows_written`/`size_after`/timings; write scope and read-only rejection; batch, transactions, `SHOW`, `SET`, `DISCARD`, and `EXPLAIN` rejected; `python -m experiments.sqlite_http_receipt` passes 7/7; tests `tests/test_sqlite_http.py`; report `labs/reports/SQ4_SQLITE_HTTP.md` |
| SQ5 | SQLite dynamic affinity and remaining features | done | `mycelium/adapters/sql/sqlite/affinity.py` implements INTEGER/REAL/TEXT/BLOB/NUMERIC affinity; declared types persist in `<database>.schema.json`; SQLite comparisons apply column affinity and storage-class ordering; ordered range predicates fall back to scan; `EXPLAIN QUERY PLAN` returns `id`/`parent`/`notused`/`detail`; D1 batch accepts up to 100 statements (SQ7 adds atomicity); `RETURNING` corpus coverage; `python -m experiments.sql_corpus --dialect sqlite` passes 36/36; tests `tests/test_sqlite_affinity.py`, `tests/test_sqlite_http.py`, `tests/test_sqlite_corpus.py`; report `labs/reports/SQ5_SQLITE_AFFINITY.md` |
| SQ7 | D1 batch transactions | done | `POST /execute` batches run in one engine transaction; any failure rolls back every statement; later statements read earlier writes; DDL is rejected in batches with `0A000`; single-statement DDL still works; `python -m experiments.sqlite_http_receipt` passes 11/11; tests `tests/test_sqlite_http.py`; report `labs/reports/SQ7_D1_TRANSACTIONS.md` |
| SQ10 | In-process SQLite connector | done | `sql.embedded` over MyceliumDB + Catalog + Engine; execute/query, explicit transactions, context-managed close, read-only mode, one-writer lock, no HTTP, no SQLite file format; `sqlite` aliases `sql.embedded`; tests `tests/test_sql_embedded.py`; report `labs/reports/SQ10_SQL_EMBEDDED.md` |
| SQ9 | SQLite triggers | done | single-statement `BEFORE`/`AFTER` triggers for `INSERT`, `UPDATE`, and `DELETE`, with `WHEN`, `NEW`/`OLD`, `DROP TRIGGER`, `sqlite_master` rows, durable schema storage, and self-recursion suppression; D1 trigger DDL is single-statement only; tests `tests/test_sqlite_triggers.py`; report `labs/reports/SQ9_SQLITE_TRIGGERS.md` |
| SQ8 | SQLite views | done | read-only `CREATE VIEW [IF NOT EXISTS]` / `DROP VIEW [IF EXISTS]`, optional column aliases, nested views, `sqlite_master` rows, durable schema sidecar storage, circular-view guard; D1 accepts view DDL as a single statement and rejects it in a batch; tests `tests/test_sqlite_views.py`; report `labs/reports/SQ8_SQLITE_VIEWS.md` |
| AC0 | Connectors/adapters and `/srv` PRD | done | `labs/PRD_CONNECTORS.md` defines engine-side adapters, connectors, principal/schema binding, the connector x adapter matrix, `/srv`, and a typed EFI bridge; links `PRD_INDEX.md` and `labs/README.md`; no code moved yet |
| AC1-AC8 | Connectors, adapters, `/srv`, EFI, and Julia | done | First SQL-family slice; placement under `mycelium/sql/` was corrected by AC9. `mycelium/srv/` typed EFI registry, Python sidecar `/call` + `srv_contract`, optional `srv/julia/` `l2_topk` spike; PR #102 |
| AC9 | Engine-level adapters and connectors | done | `mycelium/adapters/` generic `Adapter` registry + `adapters/sql/` (postgres/mysql/sqlite, affinity); `mycelium/connectors/` generic `Connector`/`Principal`/`Binding`/`Session`/`ConnectorSpec` + `connectors/sql/` (pgwire/mysql_wire/d1_http) and adapter-agnostic `http.api`; namespaced ids with aliases; `mycelium/sql/` no longer owns either; matrix receipt regenerated; tests `tests/test_connectors.py`, `tests/test_connector_matrix.py`; PR #103 |
| AC10 | Engine boundary docs | done | `labs/PRD_CONNECTORS.md` v0.2, `docs/SQL.md`, `AGENTS.md`, `README.md`, `CHANGELOG.md`, `labs/PRD_INDEX.md`, and `labs/TASKS.md` describe top-level adapters/connectors and SQL as a family |
| AC11 | Retire `mycelium/sql/` | done | SQL dialect, types, parser, planner, catalog, and executor moved to `mycelium/adapters/sql/`; pgwire/MySQL servers, D1, and the runner moved to `mycelium/connectors/sql/`; old package and shim removed; `python -m mycelium.connectors.sql`; guard test `tests/test_sql_layout.py`; all SQL corpora and receipts pass |
| AC12 | Extension specs, schemas, and docs | done | `schemas/adapter.schema.json`, `connector.schema.json`, and `srv.schema.json`; runtime validation for ids, family prefixes, versions, JSON-safe manifests, ports, bindings, and typed srv args/results; `scripts/check_extensions.py` in CI; guides `docs/EXTENSIONS.md`, `ADAPTERS.md`, `CONNECTORS.md`, `SRV.md`; tests `tests/test_extension_contracts.py` |
| AC13 | Core and extension package separation | done | `mycelium/` is core only; `mycelium_ext/` owns `adapters/`, `connectors/`, `srv/`, `validation.py`, the JSON HTTP server, and the replica cluster; `mycelium/__init__.py` no longer exports HTTP classes; `serve-http` imports the extension lazily; boundary test `tests/test_sql_layout.py`; full Python, Node, and sidecar suites pass |
| T161 | GitHub Release object on the tag lane | done | `scripts/release_notes.py` extracts only a dated, non-empty version section and refuses `[Unreleased]`; `release` job has `contents: write`, creates or edits the Release, attaches Python/native/npm/crate artifacts, and is idempotent; dry runs skip it; `tests/test_release_notes.py` |
| T162 | Post-publish artifact verification | done | `scripts/verify_release.py` compares local artifact hashes with npm, PyPI, native PyPI, and crates.io metadata, requires all four native platforms, and retries for five minutes; `verify` job runs with `always()` and reports each registry; `tests/test_verify_release.py` |
| T118 | Format and API hardening | done | `ValueError` contract for malformed `MYCS3`/`MYCS4`/`MYCD3`; duplicate-key and manifest range checks; zlib errors normalized; HTTP Content-Length/body/limit/boolean guards; seeded negative corpus; report `labs/reports/T118_HARDENING.md` |
| T117 | MYCS4 generic codec descriptor | done | optional `codec_descriptor` `{id,version,params,digest}` in MYCS4; MYCS3 frozen; canonical digest and manifest cross-checks in Python and Node; unknown id/digest/params fail closed; scalar-int8 parity; 7 new Python + 1 new Node test |
| T116 | Change-feed checkpoints and rotation | done | atomic per-consumer checkpoints, `read_new`/`follow`, size/count rotation with SHA-256 segment manifest, `verify`, `rebuild_manifest`, `prune`; CLI `changes --checkpoint/--follow/--verify/--prune-keep`; 9 new tests |
| T115 | Remote replication over HTTP | done | `HttpReplicationTarget` over the JSON API transaction endpoint; resumable key cursor, dry-run, keep-extra, scoped write token, space/count/fit guards; CLI `replicate --target-url`; 5 tests |
| T114 | HTTP stats and metrics | done | JSON collection stats plus Prometheus text metrics for records, dimension, read-only, snapshot/WAL bytes, and fit generation |
| T113 | Scoped HTTP API keys | done | `read`/`write`/`admin` scopes, constant-time bearer comparison, repeatable `serve-http --api-key`; read keys cannot mutate |
| T112 | Opt-in change feed | done | `ChangeFeed` JSONL events for every public write path; exclusive `after` cursors, tail, stats, custom paths, `MYCELIUM_CHANGE_LOG`, CLI `changes` |
| T111 | HTTP atomic writes | done | `POST /v1/collections/{name}/transaction` validates up to 1000 put/delete operations and applies one `write_batch` frame; read-only returns `42501` |
| T110 | Managed backup snapshots | done | `BackupStore` named checksummed backups with manifests, list/show/verify, restore, delete, prune; tamper detection; CLI `backup-snapshot`/`backups`/`backup-show`/`backup-verify`/`backup-restore`/`backup-delete`/`backup-prune` |
| T109 | Explicit write transactions | done | `MyceliumDB.transaction()` stages puts/deletes, exposes staged `get`, commits one `write_batch` frame, rolls back, supports context managers, and rejects read-only commits |
| T108 | Incremental replication | done | `compare()`/`replicate()` copy key/vector/payload differences in bounded `write_batch` frames; dry-run, keep-extra, idempotence, dimension/path checks; CLI `replicate` |
| T107 | Branch diff and three-way merge | done | `BranchStore.diff()` added/removed/changed keys; `merge()` over `base`/`left`/`right` with conflict detection, `left`/`right` resolution, and a merge manifest with both parents; CLI `branch-diff`/`branch-merge` |
| T106 | JSON HTTP API | done | `HttpApiServer` reuses SQL `Engine`/`Catalog`/`SearchBudget`; `/health`, `/v1/tables`, `/v1/query`, collection search, record CRUD, keyset pagination, bearer auth, CORS, read-only rejection, JSON error envelope; CLI `serve-http` |
| T105 | Vector-aware sharding | done | deterministic k-means `VectorShardSpec`, `partition_records`, bounded `nprobe` search, `VectorShardedDB` with checksummed manifest and misplaced-key rejection; CLI `vector-shard-train`/`vector-shard-route` |
| T104 | Adaptive lane selection | done | `LaneSelector`/`select_lane()` over measured Pareto rows; bytes/recall/MSE/kernel filters; bytes/recall/mse/balanced/latency preferences; index recommendation; CLI `lane-recommend` |
| T103 | Snapshot branches and time travel | done | `BranchStore` with immutable branch snapshots, parent lineage, `HEAD`, SHA-256 verification, checkout to a new database, delete, and retention GC; CLI `branch`/`branches`/`branch-log`/`branch-checkout`/`branch-delete`/`branch-gc` |
| T102 | Browser/Node MYCS4 range reader | done | `mycelium-range.js`: `HttpRangeSource` + `RemoteMycs4` on `fetch`/`Uint8Array`/`DataView`; bounded record reads, `If-Match`/ETag checks, optional section verification, CORS test fixture |
| T101 | SQL planner v1 and `EXPLAIN` | done | `mycelium/adapters/sql/planner.py` chooses vector search vs. scan; supported predicates push into the payload index; SQL `EXPLAIN`/`EXPLAIN ANALYZE` reports plan, execution, and `SearchExplain`; `--budget` server flag |
| T100 | HTTP/R2 range reader | done | `HttpRangeSource` with HEAD size discovery, `Range` reads, `If-Match`/ETag checks, and fail-closed handling of ignored ranges; `RemoteSnapshot` reads MYCS4 header/manifest and one record with bounded requests; CLI `remote-info`/`remote-record` |
| E1 | Engine Phase 0: format spec + conformance harness | done | PRD_ENGINE; `docs/FORMAT.md` and `docs/FORMAT_PLAN.md` frozen; `experiments/conformance` reports 123/123 parity across Python/Node/browser; `labs/reports/conformance_phase0.*`; boundary audit in `labs/reports/e1-format-boundary-audit.md` |
| E2 | Engine Phase 1: deduplicate the JavaScript codec | done | `shared/codec-core.js`; Node requires it, web build copies it; `tests/codec_shared.test.mjs` + `tests/test_codec_shared.py`; ADR-52 |
| E3 | Engine Phase 2: Rust core spike | done | `mycelium-db` codec/format/delta; PyO3 and WASM bindings; `cargo test --workspace`; parity report `labs/reports/e1-rust-spike.md`; go native/PyO3, no-go browser WASM |
| E4 | Engine Phase 3: Python native bridge | done | PyO3 `NativeD4`/`NativeE8Base`/`NativeE8`; `MYCELIUM_NATIVE=auto/off/on/shadow`; fallback + parity + shadow tests; native CI builds/installs abi3 wheel; NumPy buffer binding; native L2 scan for all index searches; 23.9x put+save, 13.0x load, 2x flat nearest, 1.7x E8-PQ nearest; import +10 ms; `labs/reports/e1-native-python.md` |
| E5 | Engine Phase 3 release: publish native wheels | done | `.github/workflows/release.yml` builds and smoke-installs `mycelium-db-native` on all three OSes; release run `48934572916` published npm, PyPI, PyPI native (three wheels), and crates.io at 0.2.0; npm and both PyPI projects carry provenance; `scripts/check_published.py` reports 0.2.0 on all four; 0.1.0 stays untagged |
| E5a | Crate publish name | done | crates.io `mycelium-db` is live at 0.2.0; 0.1.0 was the bootstrap; Cargo package renamed from `mycelium-core`; library crate remains `mycelium_core` |
| E5b | npm publish lanes | done | `scripts/npm-bootstrap.cjs` (checkout) + `scripts/ship-from-download.cjs` (phone) + `scripts/check-npm-package.cjs`; `prepublishOnly` gate; `docs/PUBLISHING.md` |
| E5c | Native PyPI name | done | PyPI `mycelium-core` is not ours; native wheel renamed to `mycelium-db-native`; module stays `mycelium_core` |
| R0 | Web cutover: `web/dist` + `web/functions` | done | Pages root `web`, output `dist`; functions at `web/functions`; local smoke passes |
| R1 | Rust workspace and core crate | done | workspace + `mycelium-core` with PyO3 and WASM feature bindings; full multi-crate split remains future work |
| R4 | OSS files and package names | done | MIT, `mycelium-db` on PyPI/npm/crates, `mycelium-db-native` optional wheel, CONTRIBUTING/SECURITY/CoC/GOVERNANCE, issue/PR templates |
| R5 | Release automation: PyPI OIDC workflow and npm publish | done | PyPI OIDC workflow + npm OIDC provenance job + version gate; dry-run builds/installs all three native wheels; PyPI 0.1.0 bootstrap and 0.2.0 OIDC uploads are complete |

## Backlog - scale and site/operations (not started)

These are not active. S0 is documentation and harness work and can start before
the engine gates; S1+ need the current release work to settle.

| ID | Task | Status | Notes |
| --- | --- | --- | --- |
| S0 | Benchmark contract, corpus manifest, result schema | done | `docs/BENCHMARK.md`; `experiments/corpora.json`; `experiments/scale-run.schema.json`; validator + 8 tests |
| S1 | 1M-vector harness on SIFT1M | done | `labs/reports/T72_SCALE.md`; 0.998 recall@10, p50 336.9 ms, 2.9 QPS, RSS 4.87 GiB |
| S2 | External baselines with fair tuning | done | SIFT1M FAISS flat/IVF-Flat/IVF-PQ/HNSW, pgvector IVFFlat/HNSW, Qdrant HNSW; 1,000 eval + 200 disjoint tune queries; `labs/reports/S2_BASELINES.md` |
| S3 | 10M-vector and shard fanout | done | Streaming loader, 20k SIFT smoke, 100k SIFT 0.3.0 confirmation, 10M synthetic native build, and true SIFT 10M probe done; durable-host repeat open. `experiments/stream_scale.py`, `labs/reports/S3_STREAM.md`, `labs/reports/T165_STREAM_030.md`, `labs/reports/T211_SIFT_10M.md` |
| S3a | Streaming corpus loader and shard-by-shard build | done | Fixed-block synthetic/HDF5 source; per-shard build; chunked exact truth; `--max-rss-mb` failure receipt; 20k SIFT, 4 shards, 0.997 recall, 127.1 MB RSS |
| S3b | MYCS4 vector-routed fanout | done | Python `VectorShardedDB.export_portable` + `VectorShardedRemote`, Node `VectorShardedRemote`/`routeVectorShards`; 2k/4-shard receipt: nprobe 1/2/4 reads 18.1/36.1/71.9% of bytes at 0.396/0.672/0.996 recall |
| S3c | 10M native streaming build | done | 10M synthetic, 8 isolated shards, native 0.2.0: 0.994 recall, p50 1005 ms, 4.6 GB RSS, 1.85 GB snapshot, 832.7 s build; 0.3.0 repeat: 0.994 recall, p99 1098.04 ms, 3.97 GB RSS, 845.7 s; `labs/reports/S3_10M_NATIVE.md`, `labs/reports/T165_STREAM_030.md` |
| S3d | True SIFT 10M probe | done | First 10M BigANN SIFT, 100 queries, exact squared-L2 truth; e8ivf nlist 256 nprobe 40 0.990 @35.33 ms p50 / 85.82 ms p99 / 5,485 MB RSS; flat 0.992 @260.94 ms; T213 stability, T216 q8 p99 45.27 ms, T226 graph 0.998 @5.37 ms; 4-core/15.6 GB sandbox, not a durable-host SLO; `labs/reports/T211_SIFT_10M.md`, `labs/reports/T213_STABILITY.md`, `labs/reports/T216_Q8_CACHE.md`, `labs/reports/T226_GRAPH_BATCH.md` |
| S3E | Linux aarch64 native wheel CI | done | `ubuntu-24.04-arm` in test/release matrices; dry run `49017463384` uploaded four artifacts and skipped publish jobs; wheel tag `manylinux2014_aarch64.manylinux_2_17_aarch64`; 0.2.0 remains three wheels; report `labs/reports/S3E_AARCH64_WHEEL.md` |
| S3F | 10M corpus label and HDF5 preflight | done | `--corpus sift10m`; `sift10m-subset` receipts; train/test/neighbors preflight; report `labs/reports/S3F_CORPUS_LABEL.md` |
| S4 | Query-service SLO and concurrency | done | Admission control, read-only concurrent searches, read-only replicas, request timeouts, and queue/connection metrics; T132 int8 scan + GIL release closes the local 1M p99 gate: c1/c4/c8 p99 9.79/14.85/17.83 ms at nprobe 8/2/1, QPS 151/516/393, zero errors; reports `labs/reports/S4_SERVICE_SLO.md`, `labs/reports/S4_QUERY_SLO.md`, `labs/reports/T132_QUERY_FAST_PATH.md` |
| S4a | HTTP admission control and 100k service slice | done | `HttpApiServer(max_concurrent=N)`, `serve-http --max-concurrent`, 503/53300 + `Retry-After`; `experiments/service_slo.py`, `docs/SERVICE.md`; PR #67 |
| S4b | Read-only concurrent search + 1M budget harness | done | Read-only `read_lock` skips the process lock; writable path stays serialized; `experiments/query_slo.py`, `tests/test_http_api.py`, `tests/test_query_slo.py`, `labs/data/s4_query_slo.json`, `labs/reports/S4_QUERY_SLO.md` |
| S4c | Read-only replicas, request timeouts, queue metrics | done | `HttpReplicaCluster`, `serve-http --workers`, shared `SO_REUSEPORT` read-only snapshot, non-empty WAL rejection, `--request-timeout` 408/57014, `/v1/metrics` connection/admission/duration counters; `tests/test_http_replicas.py`, `tests/test_http_api.py`; local 100k replica slice 402 QPS at 4 workers/c8 vs 102 single, report `labs/reports/S4_REPLICAS.md`, receipt `labs/data/s4_replicas.json`; POSIX-only |
| S4e | Shared replica snapshot preload | done | Parent opens/warms one read-only snapshot then forks; workers share arrays COW; `--no-preload` fallback; 100k x 64D, 4 workers: 286.4 MB total PSS vs 916.6 MB per-worker (68.8% saved); `experiments/replica_memory.py`, receipt `labs/data/s4_replica_memory.json`; `tests/test_http_replicas.py` |
| S6 | Cost model and CI regression gates | done | `experiments/cost_model.py`, `experiments/scale_gate.py`, `docs/COST.md`, `scale-gate` workflow; report `labs/reports/S6_COST_MODEL.md` |
| S5 | Fault injection, fuzz, 24h soak | done | 17 fault scenarios, 600 fuzz cases, and the 24-hour gate run `49800274737` pass: 86,400.048 s, 4,182,770 cycles, 403,635,305 operations, 0 errors, `verify_ok=true`; `labs/reports/S5_RELIABILITY.md`, `labs/reports/T228_SOAK_24H.md`, receipt `labs/data/t228_soak_24h.json` |
| S5b | Resumable long soak | done | `--soak-dir`/`--resume`/`--segment-seconds`/`--retain-cycles`; unclean segments and WAL repairs recorded; `docs/SOAK.md`; crash/resume test passes |
| T250-PERF | Filtered search prefilter | done | `MyceliumDB.search()` and `search_batch()` filter the conservative payload-index candidate set before ranking and rank only matching keys with `k`. 50k x 64D, 16 queries: filtered batch search 9-21x faster for equality, range, and `$or` with identical digests. `mycelium/db.py`, `tests/test_filtered_search_prefilter.py`, `experiments/filtered_search_bench.py`, `labs/data/filtered_search_t250.json`, `labs/reports/T250_FILTERED_SEARCH_PREFILTER.md` |
| T251-PERF | Batched vector-shard search and faster routing | done | `VectorShardedDB.search_batch(..., batch_queries=True)` routes all queries once and calls each routed shard's `nearest_batch()` once; `route_batch()`, guarded k-means training, and chunked `partition_records()` remove per-row loops. 50k x 64D clustered, 8 shards, flat: 1.2-3.0x batch search speedup at exact recall; training 2.1-2.6x, `route_batch()` 7.5-10x, partitioning 4.8-5.3x; spec hashes unchanged. Receipt `labs/data/vector_shard_batch_t251.json`; report `labs/reports/T251_VECTOR_SHARD_BATCH.md`; tests `tests/test_vector_shard_batch.py` |
| T252-PERF | Bulk delete with a loaded payload index | done | `PayloadIndex.remove_many()` and `MyceliumKV._delete_keys()` compact a large delete batch in one pass when it covers at least 1/32 of the store. 50k x 16D loaded index: scattered-half `delete_many` 3.8-4.8x, 10% delete 2.7-3.4x, `delete_where` 2.3-3.1x faster; WAL, order, and reopen semantics unchanged. `mycelium/payload_index.py`, `mycelium/store/kv.py`, `tests/test_payload_index.py`, `experiments/bulk_delete_bench.py`, `labs/data/bulk_delete_t252.json`, `labs/reports/T252_BULK_DELETE_PAYLOAD_INDEX.md` |
| T253-PERF | Exact payload candidates skip redundant checks | done | `PayloadIndex.exact_candidate_keys()` returns the exact matching key set for scalar literals, `$eq`, `$ne`, `$in`, `$nin`, `$exists`, ordered scalar comparisons, and exact `$and`/`$or` trees. `MyceliumDB._matching_keys()` and `count()` use it directly; conservative plans still apply the full predicate. 50k x 64D, 16 queries: single filtered search 1.6-3.0x and batch 1.6-3.0x faster with identical digests. Tests `tests/test_payload_index.py`, `tests/test_filtered_search_prefilter.py`; receipt `labs/data/filtered_search_t253.json`; report `labs/reports/T253_FILTERED_SEARCH_EXACT_CANDIDATES.md` |
| T254-OPS | Task key allocator and collision check | done | Canonical task keys are `T###-LANE`. `scripts/task_ids.py next --lane LANE` scans `labs/TASKS.md`, reports, receipts, and open PR titles/bodies/files; `check` rejects duplicate keys, missing lanes from T249 onward, and artifacts without a TASKS mention. The main thread allocates IDs; subagents receive one in the launch prompt. Tests `tests/test_task_ids.py`; report `labs/reports/T254_OPS_TASK_ID_PROTOCOL.md`; receipt `labs/data/task_ids_t254.json` |
| T255-OPS-W4ERA | Five-character task-key nonces | done | New keys are `T###-LANE-<nonce>` with a 5-character Crockford Base32 nonce. Legacy T1-T254 keys without a nonce stay valid. The allocator generates the nonce, `check` rejects duplicate full keys and duplicate bases, and the portable protocol is in `docs/TASK_IDS.md`. Report `labs/reports/T255_OPS_TASK_ID_NONCE.md`; receipt `labs/data/task_ids_t255.json`; tests `tests/test_task_ids.py`. |
| T256-SQL-EVASZ | Composite equi-join keys | done | `_equi_join_keys()` collects every equality pair from an `AND` tree and supports multi-column `USING`; `_hash_join()` and the join-side `$in` filter use the tuple. `OR` subtrees stay exact and fall back to the full predicate. Tests `tests/test_sql_c4.py`; report `labs/reports/T256_SQL_EVASZ_COMPOSITE_JOIN.md`; receipt `labs/data/join_probe_t256_evasz.json`. |
| T257-SQL-TVGD4 | Composite fast join count | done | `_fast_join_count_direct()` accepts key-column lists and hashes tuple keys; `_fast_join_count_single()` keeps the scalar path. Composite `COUNT(*)` 5k x d8: 171.91 -> 0.19 ms vs the nested-loop baseline; 50k: 205.77 -> 0.75 ms. Single-key controls unchanged. Tests `tests/test_sql_c4.py`; report `labs/reports/T257_SQL_TVGD4_COMPOSITE_FAST_COUNT.md`; receipt `labs/data/join_count_probe_t257_tvgd4.json`. |
| T258-OPS-VQ8EJ | Subagent task-key contract | done | The three `.agents/agents/*.md` contracts now require the full `T###-LANE-<nonce>` key from the launch prompt in the PR title and commit, and fail closed if the prompt has no key. The main thread still allocates; subagents never guess. |
| T259-CORE-HC8D5 | 0.4.0 core safety and release integration | done | Owned vectors/payloads at API boundaries, strict JSON `clone_payload`/`json_equal`, crash-safe restore marker with recovery, `load_vectors=False` guards, live payload-index verification, atomic transaction validation/savepoints, and typed exact transaction `search`. Integrated the 0.4.0 release package and docs. Report `labs/reports/T259_CORE_0_4_OVERHAUL.md`. |
| T260-API-T4TK2 | Unified collection API and query surface | done | `mycelium/collection.py` adds `Collection`, JSON-safe `collection_capabilities()`, and `open_collection()` auto-detection. `ShardedDB`/`ShardedSearch` and `VectorShardedDB` gain filtered search/search_batch, bounded count, and merged key-ordered scan; tests `tests/test_0_4_collection.py` (8 passed). |
| T261-PERF-MBWJJ | 0.4.0 hot-path performance | done | Owned contiguous matrix/norm cache, cached code matrix, `PayloadIndex.add_many()` batch updates, raw-code WAL replay, exact subset L2 with cached norms, and IVF batch routing/rerank. 50k x 64D filtered search 1.4-1.8x faster than `1903014` with identical digests; receipt `labs/data/filtered_search_t261_mbwjj.json`; tests `tests/test_0_4_perf_primitives.py`. |
| T262-REL-7QSB7 | 0.4.0 durability and consistency | done | Failure-atomic delta/change-feed appends, strict portable payload validation and owned copies, JSON-semantic replication/branch comparison, branch space checks, fsync coverage, and lockless shared reads on read-only media; tests `tests/test_0_4_durability.py` (11 passed). |
| T263-BRIDGE-1K56B | 0.4.0 cross-runtime parity | done | Node reads/writes all four codecs, normalizes MYCS4-to-MYCS3 saves, adds filtered search/searchBatch, hardens shard/remote manifests, and fixes canonical float hashing; sidecar fixes explain-without-filter, collection metadata, and adds read-role `/search-batch`; Rust caps inflate, checks lengths, and validates packed-e8 manifests. Tests `tests/0_4_bridge.test.mjs`, `tests/0_4_sidecar_connector.test.mjs`, `tests/test_0_4_bridge_parity.py`; Rust workspace 20 passed (agent runner). |
| T264-EXT-6JWWM | 0.4.0 extension isolation and hardening | done | HTTP `/v1/collections/{name}/...` routes use per-collection key prefixes; `/srv` validates bounded strict JSON args and results; extension modules load lazily; adapter aliases and connector supported-adapters/capabilities metadata are live. Tests `tests/test_0_4_extensions.py`; `scripts/check_extensions.py` clean. |
| T265-DOCS-NBJP3 | 0.4.0 release package and docs | done | Version 0.4.0 across Python/npm/Rust/native/locks, dated changelog, refreshed README/HUMANS/docs index, new `docs/API.md` and `docs/UPGRADING.md`, regenerated release ledger, and checked release/docs gates. |
| T266-PERF-M7WWC | Precision-recall shelf study | done | Decimal/score/bit sweeps on 20newsgroups, digits, and repo text. Decimal shelf 3-4 places; score shelf ~4 decimals; q6r10 (133 B) zero missed top-10 across all three splits; q6r14 (165 B) exact ordered top-10. `experiments/precision_shelf.py`, receipt `labs/data/precision_shelf_t266_m7wwc.json`, report `labs/reports/T266_PRECISION_SHELF.md`. |
| T267-CORE-84WKW | High-recall codec | done | Added opt-in `packed-residual-e8-hp` (scalar residual 2-16 bits) and `packed-residual-e8-e8` (E8 lattice residual, ~10% lower MSE at +1 B). Existing codec bytes/default lane unchanged; 91 focused tests passed. `mycelium/store/codec_hp.py`, `tests/test_0_5_codec_hp.py`. |
| T268-CORE-NCYBP | Codec bulk encode/decode speed | done | Vectorized packed D4/E8/residual batch pack/unpack and lattice parity. 20k x 64D: residual batch encode 116.85 -> 65.67 ms, decode 32.74 -> 19.45 ms; scalar encode 4.0x; exact bytes unchanged. `experiments/codec_speed_bench.py`, `tests/test_0_5_codec_speed.py`. |
| T269-API-8ATSD | Community algorithm arena | done | Data-only `algo_registry` (rejects code/import/path fields), schema, deterministic four-corpus arena with Pareto front and high-recall shelf; 164 ok / 0 errors. `experiments/algo_arena.py`, `docs/ALGORITHMS.md`, receipt `labs/data/algo_arena_t269_8atsd.json`, report `labs/reports/T269_ALGO_ARENA.md`. |
| T270-CORE-ZYMF3 | Rotation and 4D+ block study | done | Orthogonal mixing cuts MSE 20-93% and lifts recall at equal bytes, but no basis wins everywhere; kept existing opt-in Hadamard, vectorized FWHT bitwise-identically, no new transform/default change. 280 rows in `labs/data/rotation_sweep_t270_zymf3.json`, report `labs/reports/T270_ROTATION_SWEEP.md`. |
| T271-BRIDGE-1E9W9 | Node high-recall codec parity | done | Added Node read/write parity, CLI support, and golden fixtures for `packed-residual-e8-hp`/`packed-residual-e8-e8`; exact byte/float32 parity across 18 fixtures + 1,680 sweep cases, MYCS3/MYCS4 round trips; full Node suite 289 passed. Rust/native still fail closed. |
| T272-PERF-CA4BF | Near-exact holdout verification | done | 10,800 unique queries across 4 corpora x 3 folds x 17 configs. q6r14 (165 B) zero missed top-10 but 6 exact-order swaps; q6r16 (181/182 B) exact ordered top-10 on all 10,800. Zero-miss 95% upper bound 3.415e-4; finite holdout cannot prove 1e-12. Receipt `labs/data/near_exact_holdout_t272_ca4bf.json`, report `labs/reports/T272_NEAR_EXACT_HOLDOUT.md`. |
| T273-CORE-0GTJD | Rust/native high-recall parity and opt-in lanes | done | Rust `E8HPCodec`/`E8E8Codec`, manifest validation, snapshot dispatch, PyO3 `NativeE8HP`/`NativeE8E8`, and WASM exports match golden fixtures and snapshot round-trips. `LaneSpec` kernels `e8-hp`/`e8-e8` (ids `e8-hp.v1.d64.b8.q6.r10`, `e8-e8.v1.d64.b8.q6.r10`, 2-16 residual bits), receipts in `MYCS3`/`MYCS4` and sharded exports, and edge lane parser/validator parity; existing ids/hashes and default 6+5 lane unchanged. `select_lane()` maps both new kernels to E8-family indexes (`e8pq`/`e8ivf`). Review pass deduplicated codec/binding helpers, fixed `load_state()` native cache reset, and made browser lane evaluation fail closed on high-recall kernels. Rust fmt/clippy/tests, native on/shadow, Node 292, task keys, and docs checks passed. Receipt `labs/data/native_hp_lanes_t273_0gtjd.json`, report `labs/reports/T273_CORE_0GTJD_NATIVE_LANES.md`. |
| T274-CORE-VZSYC | High-recall codec index verification | done | `packed-residual-e8-hp` and `packed-residual-e8-e8` verified end to end with recommended `e8pq`/`e8ivf` indexes across single/bulk write, flush, warm, compaction, reopen, hash shards, portable shards, and vectors/codes search. Fixed single `put()` on a fresh/unfitted `e8ivf` index and restored index settings on `ShardedDB.load_portable()`. Tests `tests/test_high_recall_indexes.py`; 5000x64D measurements in receipt `labs/data/high_recall_indexes_t274_vzsyc.json`; report `labs/reports/T274_CORE_VZSYC_HIGH_RECALL_INDEXES.md`. |
| T275-CORE-52P95 | High-precision scalar baselines | done | Benchmarked float16, per-dimension uniform scalar, per-vector and block (16D/8D) symmetric 12/14/16-bit integer codes, and per-8D affine 12/14/16-bit integer codes against the residual-E8 ladder on the T272 four-corpus multi-fold holdout (10,800 unique queries per config). No simple baseline matched the exact ordered top-10 on all queries; the smallest zero-miss simple baseline was affine block-8 16-bit at 192 B with 9 exact-order failures, versus residual-E8 q6r14 at 165 B zero-miss and q6r16 at 181/182 B exact order. Float16 (128 B) and all symmetric scalar baselines missed at least one top-10 partner. `experiments/high_precision_baselines.py`, tests `tests/test_high_precision_baselines.py`; receipt `labs/data/high_precision_baselines_t275_52p95.json`; report `labs/reports/T275_CORE_52P95_HIGH_PRECISION_BASELINES.md`. |
| T276-CORE-1X0KC | Error-bound top-k certification and near-tie flags | done | Added prototype error-bound top-k certification and near-tie flagging over the T272 four-corpus holdout (10,800 queries, 17 residual-E8 configs, 3 bound strategies). Audited codec bounds: scalar residual uses 0.5*sqrt(dim)*scale*1.0001; E8 lattice residual requires sqrt(3*n_blocks)*scale*safety because clipping plus odd-sum parity repair can raise one 8D block's squared error to about 3 (the naive sqrt(n_blocks)*scale bound is invalid). Certified exact top-10 sets and strict ordered top-10 from codes alone, or flagged near-ties for rerank; zero unsound certificates and every exact-order failure and missed set was flagged by every strategy. Best strict ordered certification reached about 98.9% at 184 B with hp_e8_b6_r16 plus a hypothetical upward-rounded float16 error norm (+2 B) versus about 98.7% scale-only at 181 B; +f32 adds at most 2 ordered queries over +f16 for 2 more bytes. No config proves all 10,800 queries under strict interval separation; r16 still flags about 1-1.5% correct-but-unproven near-ties. Existing lanes, defaults, codecs, and snapshot formats are unchanged. Core helpers experiments/error_bound_core.py; harness experiments/error_bound_certification.py; tests tests/test_error_bound_core.py and tests/test_error_bound_certification.py; receipt labs/data/error_bound_certification_t276_1x0kc.json; report labs/reports/T276_CORE_1X0KC_ERROR_BOUND_CERTIFICATION.md. |
| T277-CORE-JB37J | High-recall mixing and per-block widths | done | Tested seeded Hadamard mixing (seeds 1/7/42/123) with `packed-residual-e8-hp` and `packed-residual-e8-e8` at 8/10/12/14/16 residual bits and an experiment-only per-block scalar residual width prototype on the T272 four-corpus holdout (10,800 queries/config). Hadamard lowered MSE for all 10 uniform configs and cut exact-order failures on 8/10 at the best seed; `hp_e8_b6_r14` at 166 B with hadamard-s123 or s7 reached 0 exact-order failures and 0 missed queries on all 10,800 (identity had 2 failures), 16 B below uniform 6+16 E8 at 182 B, and `hp_scalar_b6_r12` at 149 B with hadamard-s7 had 5 failures with 0 missed. Hadamard is seed-sensitive: r16 configs stayed 0/0 under identity but picked up 1-2 failures under some seeds; no single seed wins everywhere. The block-width prototype (6-bit E8 base, per-8D-block widths from 8/10/12/14/16, 3-bit header, shared float32 scale) reached 0 missed queries at 152 B and 1 exact-order failure at 168 B, but did not beat the uniform ladder: scalar r12 at 149 B has the same 5 fail/0 missed, scalar r14 at 165 B has 1 fail/0 missed, and E8 r14 at 166 B reaches 0/0. Existing lanes, defaults, codecs, and snapshot formats are unchanged; block-width prototype is experiment-only. Core helpers experiments/mixing_width_core.py; harness experiments/high_recall_mixing_widths.py; tests tests/test_mixing_width_core.py and tests/test_high_recall_mixing_widths.py; receipt labs/data/high_recall_mixing_widths_t277_jb37j.json; report labs/reports/T277_CORE_JB37J_HIGH_RECALL_MIXING_WIDTHS.md. |
| T278-CORE-631V2 | High-recall promotion evidence and selection | done | Measured `e8-hp` and `e8-e8` at 6+10/14/16 on 64D real data (20 Newsgroups/digits, 5,100 queries) and a 128D SIFT1M subset (5,000 train rows x3 folds, 1,500 queries). Conformance 48/48 checks for Python/Node product snapshots, sharded portable exports, and mutation rejection on real and SIFT samples; high-recall gate passes all six candidates as evidence-ready (`opt_in`; default 6+5 unchanged; binding false). Added opt-in rows; `select_lane()` returns them with `include_high_recall=True`, `near_exact=True`, `min_recall>=0.999`, or an explicit `e8-hp`/`e8-e8` kernel; CLI adds `--high-recall`/`--near-exact`. At 6+14 `e8-e8` (166 B) cut exact-order failures from 4 to 0 on real embeddings and 5 to 3 on SIFT for +1 B at 64D (+2 B at 128D); at 6+16 `e8-hp` (181 B) matched or beat order with fewer bytes. Guide `docs/HIGH_RECALL.md`; receipt `labs/data/high_recall_lane_evidence_t278_631v2.json`; gate `labs/data/high_recall_gate_t278_631v2.json`; report `labs/reports/T278_CORE_631V2_HIGH_RECALL_PROMOTION.md`; tests `tests/test_high_recall_evidence.py`, `tests/test_lane_select.py`, `tests/test_lane_promotion_gate.py`. |
| T279-CORE-GZXBD | High-recall scale choice and fit precision | done | Fixed opt-in selection so `select_lane(64, include_high_recall=True)` and `lane-recommend --high-recall` alone return a high-recall lane (`e8-hp.v1.d64.b8.q6.r10`, 133 B) instead of a `d4` row; high-recall mode now chooses only opt-in/high-recall rows and fails closed when a report has none. Updated `docs/HIGH_RECALL.md`, `docs/LANES.md`, CLI help, and tests. Tested whether residual scale choice or fit precision caps the 14-16 bit gain on T278 fixed data (64D real, 5,100 queries; 128D SIFT subset, 1,500 queries; both kernels at 10/14/16 bits). Experiment-only clipping scale policies (`clip1`/`clip3`/`clip7` = 2nd/4th/8th largest residual coordinate per vector, same code bytes) never helped: 0/8 14-16 bit cases improved, at 14-16 bits clipping raised MSE by 77,984x-105,457,892x vs `max` and raised missed/order failures sharply (for example, 64D 6+14 `e8-hp` went from 0 missed and 4 exact-order failures to 203 and 1,118 for `clip1`), with the clip error not shrinking at 16 bits; the max-error scale is kept. Lower-precision fit storage changed MSE by at most 2% at 14-16 bits: float32 added 0 missed and 0 exact-order failures and removed 4 of the 21 float64 baseline exact-order failures; float16 added 1 missed and 5 exact-order failures while removing 5 order failures; bfloat16 added 6 exact-order failures while removing 4, so float16/bfloat16 flip near ties in both directions and float32 is the safe compact fit while float64 is needed to match the baseline order exactly. Existing lanes, defaults, codecs, and snapshot formats are unchanged; prototypes are experiment-only. Files: `experiments/scale_policy_core.py`, `experiments/fit_precision_core.py`, `experiments/high_recall_scale_fit.py`; tests `tests/test_scale_policy_core.py`, `tests/test_fit_precision_core.py`, `tests/test_high_recall_scale_fit.py`, `tests/test_lane_select.py`; receipt `labs/data/high_recall_scale_fit_t279_gzxbd.json`; report `labs/reports/T279_CORE_GZXBD_SCALE_FIT_LIMITS.md`. |
| T274-OPS-CWJ1A | Coreforge 1.9.0 and the 0.3.1 release lane | done | Exact `coreforge` 1.9.0 in `package.json`, `package-lock.json`, and `.coreforge/stamp.json`; `update`, `sync`, `publish declare --check`, and `doctor` pass (40 gates, 1 skipped, 0 fail). The rendered `publish.yml` carries the 1.9.0 registry probes, npm private guard, prerelease dist-tag, and GitHub prerelease flag; light-default manifest and update receipt are corrected; the site `.btn` override is removed. Why/what/how shared-page seams remain unseeded. Release: tag `v0.3.1` at `011b061`; run 50582793223 is green; npm, PyPI, native PyPI, crates.io, GitHub Release, and verify all pass; all four native wheels are served. The native lane now uses the PyPI action on Linux x86_64 and `scripts/pypi_oidc_publish.py` on arm/macOS/Windows; the proof runs under bash. Docs `DEPLOY.md`, `docs/PUBLISHING.md`. |
| T259-SQL-QYCFV | Vector index for `ORDER BY` with a join | done | `_vector_join_plan()` / `_vector_join_rows()` answer an `INNER` or `LEFT` join's driving table through `search_with_budget()` for `OFFSET + LIMIT` rows and join only those, deepening in doubling steps when the right side has no match. The right side must be unique on its join keys; driving-side predicates are pushed; cross-side predicates, `RIGHT`/`FULL` joins, descending or non-L2 order, subqueries, CTEs, and non-unique right sides fall back. `_join_order_needs_vector()` also fixes the scan fallback for vector `ORDER BY` over joins. 50k x 64D, 100 tenants: inner 1.03 ms and left 1.00 ms where the scan join raises `54000`; 2k/5k/10k inner 0.63/0.68/0.97 ms against 33.44/83.86/171.34 ms with identical rows. Tests `tests/test_sql_vector_join.py` (69); receipt `labs/data/sql_vector_join_t259.json`; report `labs/reports/T259_SQL_VECTOR_JOIN.md` |
| T274-SQL-X48YA | Wide filtered-side join probes, composite keys, calibrated recall | done | `_join_index_probe()` returns a `JoinProbe`: a single-column primary-key join column is probed by storage key (`_primary_key_probe()`), other join columns use payload-index `$in` filters in chunks of at most 4,096 distinct key tuples, and composite keys use a per-tuple `$or`. The fast `COUNT(*)` path counts distinct left keys and probes the right side by key or filter. 50k rows over 2,000 keys against 200k tenant rows, d8: wide materializing join 1,758.42 -> 226.46 ms, wide count 703.01 -> 127.73 ms, narrow join 1,547.57 -> 1.85 ms, narrow count 570.81 -> 0.74 ms, all row-for-row equivalent; T256/T257 composite controls unchanged. `Engine(calibration=...)`, `Engine.calibration_for()`, and `Engine.fork()` carry a `SearchCalibration`; `--calibration` on the SQL wire server and `sql.embedded`, and `serve-http`/replica engines receive their receipt. Tests `tests/test_sql_join_wide.py` (11). Composite primary-key targets keep the vector join for `INNER` and `LEFT` (row for row against the scan join), a partial key falls back, and `_vector_join_rows()` drops driving matches outside `Table.prefix` so another table in the same store cannot leak in; `tests/test_sql_vector_join.py` (74). Experiment `experiments/sql_join_wide.py`; receipt `labs/data/sql_join_wide_t274.json`; report `labs/reports/T274_SQL_WIDE_JOIN_PROBE.md` |
| T275-SQL-60JF7 | Measured search calibration for the SQL vector path | done | Committed `labs/data/sql_calibration_t275_60jf7.json`, the unedited output of `experiments/search_perf.py` on a 20k x 64D clustered corpus (32 clusters, `nlist` 32, 71 plans; chosen `nprobe` 2 at recall 1.0, p99 0.412 ms). The chain is proved by `tests/test_sql_calibration.py` (9): `Engine`, `Engine.fork()`, `build_engine`, the CLI parser, real pg8000 over pgwire, `/v1/query`, and `sql.embedded`. A dimension mismatch is ignored per database, a payload-key search keeps the index defaults, and a transaction reads an exact overlay scan (`fallback: transaction_scan`, recall 1.0) so a DBAPI client with autocommit off never sees the calibrated plan. `build_parser()` split out of `main()`; `docs/SQL.md` documents the receipt, the reproduce command, and the transaction limit; report `labs/reports/T275_SQL_CALIBRATION.md`. |
| T276-SQL-XVY73 | Composite primary-key join probes and vector-join right side | done | `_primary_key_probe(table, keys, tuples)` accepts the full key list and reads a composite primary-key target by storage key; a partial key still falls back. The vector join probes its right side per deepening round with `_probe_relation_rows()` instead of materializing it: 50k x 64D documents over 2,000 keys against 200k tenant rows, `LIMIT 10`, 680.288 -> 2.976 ms for `JOIN`, 673.034 -> 2.942 ms for `LEFT JOIN`, 120.816 -> 3.113 ms for a composite `ON`, row-for-row equivalent. Also fixed: a plain vector `ORDER BY` over a multi-table store returned another table's rows (`dims\x1ft000000`); `_visible_search()` now filters with `_table_key_visible()` and deepens until the table's top-k is complete. Tests: `tests/test_sql_vector_join.py` (79), `tests/test_sql_join_wide.py` (13); full suite 1,796 passed, 38 skipped; corpora 88/88, 88/88, 56/56; conformance 15/15 per dialect. Receipt: `labs/data/sql_vector_join_t276.json`; bench: `experiments/sql_vector_join_probe.py`; report: `labs/reports/T276_SQL_VECTOR_JOIN_PROBE.md`. |
| T278-SQL-4VB1D | Tokenizer and token-cursor fast paths | done | Comment prefixes are checked only for a character that can start one, multi-character operators are dispatched by first character (`MULTI_CHAR_OPERATORS`, longest first) instead of a twelve-way `startswith` ladder, and identifiers, numbers, and a string literal without `''` are scanned with one regex or `str.find`. A character that matches no operator candidate must fall through to the `unexpected character` error rather than the loop head, or `index` never advances. `Parser.peek()` drops the per-read `min()`, and `match()` compares the value before case-folding. Twelve 1,000-row `INSERT` statements, SQLite: parse only 336.662 -> 227.395 ms (1.48x; 473.968 ms before T277), bulk `INSERT` 694.007 -> 594.220 ms, 1,000 single-row inserts 1,316.546 -> 1,231.878 ms, tokenize alone 193.426 -> 113.502 ms (1.70x). Tests `tests/test_sql_tokenizer.py` (24); receipt `labs/data/sql_bulk_insert_t278.json`; report `labs/reports/T278_SQL_TOKENIZER.md`. |
| T279-SITE-M6YYP | Button font is host-independent; coreforge 1.9 verified | done | A `<button>` keeps the user-agent Arial, which fontconfig substitutes per host (DejaVu Sans in a bare container, Liberation Sans on a CI runner), so `/lab` and `/bench` rendered their button rows at two widths and the `web` job's `eyes:check` failed on exactly four desktop slots. `web/src/pages.css` now sets `.btn { font-family: inherit; }`; link-styled controls already inherited, so the 24 baselines are unchanged. Reproduced byte for byte by installing Liberation Sans locally: 98,279 / 98,951 / 87,485 / 87,769 B fresh against the committed baselines, then PASS with the rule. Also confirmed the 1.9.0 pin: `publish declare --check` PASS, `check` 33 gates, `sync:check` PASS, `build` PASS, `doctor` 40 gates 0 failures; `update:check` still offers six site-owned seams (`why`/`what`/`how`) that are not adopted. Docs: `docs/VISUAL.md`, `web/README.md`, `docs/PUBLISHING.md`, `AGENTS.md`. |
| T280-SQL-M6YYP | Composite primary-key probe | done | `_primary_key_rows()` collects per-column constraints instead of one key expression: a composite key is read by storage key when every key column is constrained by an equality or an `IN` list, and the product of those lists is the key set. `NULL` contributes no key, a type mismatch and a partial key fall back to the scan, and the exact predicate still runs over the returned rows. The product is chunked at `MAX_IN_KEY_VALUES`; above 1,000 values the probe compares the key count with the table row count and declines past a quarter of it (`MAX_KEY_PROBE_FRACTION`), because the measured crossover is about a third of the table. 36k rows, composite `(sku, region)`: equality 171.88 -> 0.24 ms (704x), trailing `IN` 170.43 -> 0.33 ms (523x), leading `IN` 157.56 -> 0.32 ms (495x), both-column `IN` 160.16 -> 0.38 ms (419x); partial-key control 167.97 vs 167.08 ms and 11k-key control 62.95 vs 62.68 ms stay at scan cost. `_coerce_key_value()` takes the key column. Tests `tests/test_sql_key_probe.py` (17); receipt `labs/data/sql_key_probe_t280.json`; report `labs/reports/T280_SQL_COMPOSITE_KEY_PROBE.md`; `docs/SQL.md`. |
| T281-SQL-XCHXK | Composite key prefix range | done | `_primary_key_rows()` counts the constrained leading key columns: all of them keep the T280 exact-key path, some of them seek the encoded key array instead. `_encode_composite_prefix()` emits `\x1e[["s","a"]` (the component's closing quote and bracket stay in the prefix, so a value carrying `]` or `"` cannot straddle two values), and `_key_prefix_rows()` pages `db.scan(prefix=...)` in `MAX_IN_KEY_VALUES` steps and returns rows in storage-key order. `_key_columns()` and `_key_probe_declines()` are shared with T280, so `NULL` entries, non-coercing values, and type mismatches behave the same. A folding adapter declines the prefix when a leading column is text (MySQL `plain_compare = False`); an integer leading column still probes. A prefix tuple costs about a dozen scanned rows, so the prefix guard declines past a sixteenth of the table (`MAX_KEY_PREFIX_FRACTION = 16`, measured crossover 2,600 of 3,600 leading values). 36k rows, composite `(sku, region)`: leading equality 161.12 -> 0.29 ms (558x), leading `IN` 145.27 -> 0.36 ms (402x), leading equality plus payload predicate 165.56 -> 0.33 ms (497x); all-values control 159.81 vs 159.36 ms, trailing-only control 161.54 vs 162.45 ms, range-predicate control 166.44 vs 165.21 ms. Tests `tests/test_sql_key_probe.py` (24); receipt `labs/data/sql_key_probe_t281.json`; report `labs/reports/T281_SQL_KEY_PREFIX_RANGE.md`; `docs/SQL.md`. |
| T282-SQL-AC9VH | LIKE literal head as a key range | done | `_primary_key_rows()` reads `LIKE` conjuncts on a key column. `_like_prefix_literal()` splits the pattern: `literal%` is a prefix, a wildcard-free pattern joins `equal_expressions` and reuses the exact-key read, and `%literal`, `literal%d`, `_`, or an escape keeps the scan. `_key_like_rows()` reads `db.scan(prefix=...)` for a single-column key or `_encode_composite_like_prefix()` (which ends inside the text component, `\x1e[["s","s001`) for a composite one, multiplied by the exact leading columns. Gated on a text key column, `like_case_insensitive` false (so PostgreSQL only; SQLite and MySQL fold and keep the scan), `plain_compare`, and no `ESCAPE` clause. Because a pattern has no width bound, each range is counted with a `db.count(prefix=...)` bisect (0.003 ms) and the scan is kept once the ranges cover more than half the table (`MAX_KEY_LIKE_COVERAGE = 2`); at full coverage the probe measured 0.87x. 36k rows, composite `(sku, region)`: narrow prefix 151.25 -> 0.26 ms (582x), 28%-wide prefix 155.59 -> 50.22 ms (3.1x), wildcard-free pattern 146.39 -> 0.29 ms (500x); wildcard-inside 156.28 vs 155.51 ms, table-covering 159.73 vs 159.15 ms, and trailing-column 156.44 vs 154.56 ms controls stay at scan cost. 12k single key: prefix 14.02 -> 0.32 ms (44x), exact 11.32 -> 0.09 ms (124x), covering control 14.80 vs 14.62 ms. Tests `tests/test_sql_key_probe.py` (34); receipt `labs/data/sql_key_probe_t282.json`; report `labs/reports/T282_SQL_LIKE_KEY_PREFIX.md`; `docs/SQL.md`. |
| T283-CORE-99ZBK | Browser high-recall lane support | done | `shared/codec-core.js` adds `fitE8HP`/`fitE8E8` with the reviewed `e8-hp`/`e8-e8` encoders and decoders, and `web/public/js/lane-codec.mjs` exports the high-recall fit/encode/decode helpers, codec manifest parsers, and `sweepSpecs`. The lane lab adds a default-off high-recall checkbox: default stays 56 lanes/`local-synthetic-56` with no `corpus.high_recall`; opt-in adds the six reviewed lanes (`e8-hp`/`e8-e8`, 6+10/14/16) for 62 lanes/`local-synthetic-62`/`corpus.high_recall: true`/`corpus.lanes: 62`. The trusted verifier recomputes 62 lanes from the flag; the receipt endpoint and lane grid accept `local-synthetic-62` only with the flag and reject it on the default task; the served 56-lane task manifest and its sha stay unchanged. Measured local Node worker sweep (64D, 192 train, 64 queries, seed 39, 1 run): default 56 rows, 19-lane frontier, 348.9 ms; opt-in 62 rows, 24-lane frontier, 312.2 ms; opt-in rows 133/134/165/166/181/182 B all have recall@10 1.0 with MSE 6.44e-08 down to 1.38e-11, and 5 join the frontier. Trusted verification 62/62 lanes, coverage 1, 24 frontier, 0 errors/warnings; default example still verifies (56 lanes, 29 frontier, 1 expected warning). Node full suite 303 passed; focused Python 32 passed; build and Coreforge check passed. Receipt `labs/data/browser_high_recall_t283_99zbk.json`; verification `labs/data/browser_high_recall_verification_t283_99zbk.json`; report `labs/reports/T283_CORE_99ZBK_BROWSER_HIGH_RECALL.md`. |
| T287-SQL-RG50M | A key-ordered LIMIT reads only its page | done | `_key_range_rows(..., stop_after=..., reverse=...)` reads one bounded page with `scan(limit=..., reverse=...)` instead of paging the whole range, and `_select_impl` sets `stop_after = offset + limit` only when there is a positive `LIMIT`, no `GROUP BY`/`HAVING`/`DISTINCT`/aggregate/window, the `ORDER BY` is exactly the one key column (`_key_order`, or absent), and the predicate is nothing but bounds on that column (`_key_bounds_only`); a residual predicate reads the whole range so the filter still runs before the page. The quarter-table guard is skipped only for a bounded read, which walks `offset + limit` rows whatever the range covers. 50,000 rows: 100-row page 193.17 -> 0.98 ms (197x), descending 208.60 -> 0.47 ms (449x), `OFFSET 500` 195.75 -> 2.98 ms (66x), 8% range count 170.70 -> 17.37 ms (9.8x), 25% range 3.4x; 50%, full, and composite controls 0.95-1.01x. Tests `tests/test_sql_key_range.py` (57); receipts `labs/data/sql_key_probe_t287.json` and `labs/data/sql_key_probe_t287_50k.json`; report `labs/reports/T287_SQL_KEY_PAGE.md`; `docs/SQL.md`. Next candidates measured but not started: a `count(*)` pushdown needs an exact JSON translation (70.90 ms executor versus 2.91 ms `db.count`), and a residual payload predicate over a key range still reads the whole range (228.06 ms). |
| T290-SQL-09BCN | Count a key range or an exact payload plan without building rows | done | `_counts_rows(statement, table)` is the shared shape test for one `count(*)`/`count(1)`/`count(key)`: one item, no `GROUP BY`/`HAVING`/`DISTINCT`/`ORDER BY`/`LIMIT`/`OFFSET`/CTE/set operation. `_key_bound_expressions` returns the comparison bounds on the one key column and `_key_bounds_only` is now its `is not None`, so `_key_range_count` can reuse `_key_range_bounds` (factored out of `_key_range_rows`) and count the range instead of reading it; the quarter-table guard does not apply because nothing walks the range. `_exact_payload_count` counts `store.payload_plan(where)`'s exact match set and leaves the candidate loop to conservative plans, so the filter semantics do not change. `_visible_count` keeps both shortcuts inside the queried table: a prefixed table filters by prefix, and the `documents` namespace scans the key list once (above `EXACT_COUNT_VISIBILITY_LIMIT`) or declines a key range when the store holds other tables' keys. 50,000 rows: full range count 183.80 -> 1.83 ms (101x), 50% range 183.47 -> 1.81 ms (101x), 4,167-row `BETWEEN` 489.38 -> 1.84 ms (266x), 8% range 185.35 -> 1.81 ms (102x), `n > 500` 146.99 -> 7.25 ms (20x); residual predicate, three-value `IN`, and composite-key controls 1.0x. 12,000 rows: 8% range 45.94 -> 0.55 ms, 25% 41.39 -> 0.54 ms, 100-row window 111.97 -> 0.56 ms. Tests `tests/test_sql_count_plan.py` (22) and `tests/test_sql_key_range.py` (59); receipts `labs/data/sql_key_probe_t290.json` and `labs/data/sql_key_probe_t290_50k.json`; report `labs/reports/T290_SQL_COUNT_PLAN.md`; `docs/SQL.md`. |
| T291-SQL-WNYDQ | A residual predicate over a key range reads the range | done | `_split_key_bounds()` splits a predicate into the bounds on the one key column and the residual conjuncts, and `_payload_filter()` translates the residual into one JSON filter. `_key_range_count()` passes that filter to `db.count(where=..., start=..., end=...)`, so `count(*) WHERE id > ? AND n > 500` intersects the range with the payload plan instead of reading every row of the range; `_key_range_rows()` passes it to `db.scan(where=...)`, so a page is a page of matches and `ORDER BY id LIMIT n` stops after n matches rather than after n keys. A page is trusted only when the residual translated; an untranslatable residual (LIKE, a folding dialect) keeps the old read of the whole range, and the quarter-table guard stays on the unfiltered read because a pushed filter is never more expensive than the read it replaces. The exact SQL predicate still runs over the rows returned. 50,000 rows: residual count 201.67 -> 6.85 ms (29x), full-range residual count 223.28 -> 8.43 ms (26x), `BETWEEN` residual count 502.36 -> 4.86 ms (104x), residual page 246.20 -> 3.41 ms (72x), at `OFFSET 100` 242.18 -> 3.91 ms (62x), descending 234.92 -> 3.37 ms (70x); composite-key and untranslatable controls 1.0x. Tests `tests/test_sql_count_plan.py` (24) and `tests/test_sql_key_range.py` (60); receipts `labs/data/sql_key_probe_t290.json` and `labs/data/sql_key_probe_t290_50k.json`; report `labs/reports/T291_SQL_RESIDUAL_PLAN.md`; `docs/SQL.md`. |
| T339-SQL-71BJ3 | A join aggregate that reads columns, not rows | done | The 100k 1v1 lane put the grouped join at 92.97 ms against SQLite's 3.75 ms, the worst SQL gap. `Engine._column_join_aggregate()` answers a two-table inner equi-join with `count`/`sum`/`avg`/`min`/`max`, grouped or not, from a table mask, a match array, and array reductions: the right side is bucketed on the join key, its codes are translated into the left side's code space, and each group is a radix-packed id. `PayloadColumns.key_coded()` reads a table's storage keys as codes, because a declared table keeps its key column out of the payload and a join key is usually the primary key. `Engine._column_group_result()` is the output stage both column paths now share. `Engine._join_output_estimate()` replaces the cross-product cap: 2000 x 600 pairs was refused with `54000` even when the keyed output was 600 rows, so a fact table against a small dimension table now answers; a real fan-out still fails closed. Shapes fall back unchanged: LEFT/RIGHT joins, HAVING, DISTINCT, windows, extra `ON` predicates, ambiguous names, a duplicate right key, a mixed-side WHERE, a CTE, a view, a composite key, and MySQL text group keys. 100k x 20 categories, 30 queries: filtered join aggregate 91.643 -> 0.707 ms (130x), unfiltered 1086.5 -> 2.063 ms (527x), product 1476.6 -> 2.471 ms (598x), right-filtered 948.3 -> 2.224 ms (426x), ungrouped 1301.8 -> 2.787 ms (467x); the 1v1 join op is 92.97 -> 0.778 ms, 24.8x slower than SQLite becomes 4.73x faster, digest unchanged. Counts, min, max, and integer sums are exact; a float sum is a float64 array reduction, so its last digits can differ from a sequential sum, and a group by without ORDER BY emits key order. Tests `tests/test_sql_join_columns.py` (28), join-cap cases in `tests/test_sql_c4.py`; full suite 3,640 passed, 18 skipped; corpora 90/90, 90/90, 59/59; conformance 15/15. Report `labs/reports/T339_SQL_JOIN_COLUMNS.md`; receipt `labs/data/sql_join_columns_t339.json`. |
| T341-SQL-9TA7Q | The INSERT floor, and a compiled point read | done | Two measured floors from the 1v1 lane. INSERT: `_insert_plan()` stored the column type strings, so every value paid a type-name lower, an affinity cache lookup, and a dispatch; `SqlAdapter.coerce_plan()` resolves one coercer per column at plan time (SQLite returns the affinity function, PostgreSQL and MySQL bind `coerce_value`), the row loop reads a positional tuple parameter directly with a `42P02` on a short list, passes `None` through without a call, and only scans accepted ids for an AUTOINCREMENT table. 100,000 rows: row-at-a-time 54,315 -> 63,072 rows/s (1.16x), 500-row statements 73,605 -> 87,084 (1.18x). Point read: a single-table `primary_key = <literal|param>` SELECT is compiled once per statement shape (table, projection columns, one compiled getter per column, predicate) and replayed, re-applying the exact predicate to the row it read so a fast answer is never wider than the general one; joins, CTEs, views, aggregates, windows, DISTINCT, ORDER BY, composite keys, multi-conjunct predicates, and non-literal right sides all fall back, and DDL or a moved column list drops the plan. Parameter 57.45 -> 20.04 us (2.87x), literal 63.87 -> 18.80 us (3.40x). `experiments/sql_1v1.py` also reports `bulk_insert_batch` (each engine's own batch API) next to the unchanged per-row `bulk_insert`, so the two numbers answer different questions. Range count at 100,000 rows is measured and root-caused but not fixed: `_ordered_count` filters every match in the value slice by key, O(matches); a covering-prefix shortcut measured 24.7x and was reverted because deciding coverage needs the ordered key list, which `test_sql_in_list.py` and `test_sql_key_probe.py` pin as untouched. The fix belongs in a key-sorted view inside `PayloadIndex`. Tests `tests/test_sql_insert_floor.py` (107), `tests/test_sql_select_shape_memo.py`; receipt `labs/data/sql_read_write_floor_t341.json`; report `labs/reports/T341_SQL_READ_WRITE_FLOOR.md`; `docs/SQL.md`. |
| T349-SQL-GYH67 | The write and count floors | done | Three floors from the 1v1 lane, fixed in the store and the payload index. `range_count`: `_ordered_count()` filtered every match of a value slice by key, O(matches). `PayloadIndex.window_count(field, bounds, low, high)` filters the ordered values for one table key window once per write and caches the sorted list (capped at 8 entries, cleared by `_invalidate_kinds()`), so each count is two bisections; `MyceliumKV.key_bounds()` returns the lowest and highest stored key, cached until the next write, so a single-table store skips the window test without reading `ordered_keys()`. 100,000 rows, two tables: 1.856 -> 0.056 ms (SQLite 0.288, PostgreSQL 1.890, MySQL 1.419). Point delete: `_delete_keys()` rebuilt the whole key map once per deleted row; it now deletes in reverse order and rewrites the map once from the lowest hole. 20,000 rows, middle key: 4,158 -> 1,336 us; 1v1 `delete` at 100,000 rows 2,733 -> 4,938 ops/s. A swap-with-last variant is O(1) but was rejected: it changes the physical row order that an unordered `LIMIT` observes and breaks four fast-path/row-path and DDL rename tests. WAL append: `wal.append_records()` did a mkdir, an exists+stat, a magic read, and a second stat on every record. `WalAppendState` caches the parent-ready and magic facts under the store's one-writer lock and trusts the magic only while the file is the length this writer left it, so a replaced, truncated, or legacy log is re-detected; `_append_bytes()` takes the known start offset. One-record append 89.5 -> 45.6 us; point `INSERT` with the WAL on 127 -> 75 us. Left open and measured: the insert floor is now the parse/plan path (74 us of which ~60 is not durability), `auto_flush=True` defaults cost a snapshot write per statement (1,069 us), a point delete is still O(n) in the position map, and a transactional update is 296 us/op against 194 us outside a transaction. Tests `tests/test_sql_count_window.py`, `tests/test_wal_append_state.py`; receipts `labs/data/sql_read_write_floor_t349.json`, `labs/data/sql_1v1.json`; report `labs/reports/T349_SQL_WRITE_COUNT_FLOOR.md`; `docs/SQL.md`. |
| T350-SQL-CZR5J | A full-width INSERT builds its row from the parameters | done | The 1v1 lane left a single-row INSERT at 56.6k rows/s against SQLite's 745.7k. `_insert_fast_plan()` recognises a full-width single-row positional INSERT (every table column listed once, all `?`/`$n` parameters, no defaults, conflict clause, RETURNING, trigger, foreign key, or composite key) and pre-binds the key slot, the vector slot, the per-column coercers, the NOT NULL names, and the parameter arity. `_insert_fast()` reads `params` positionally and calls one `put()`; a missing key on an autoincrement table keeps the general path. In-process A/B: 56,074 -> 83,719 rows/s (1.49x, a first run 1.57x), the SQLite gap 13x -> 8.7x, every other floor flat. Corpora 90/90, 90/90, 56/56; conformance 15/15; D1 16/16; MySQL wire 9/9; full suite 3797 passed, 79 skipped. Receipts `labs/data/sql_floor_t350.json`, `labs/data/sql_1v1_t350_2eng.json`; report `labs/reports/T350_SQL_INSERT_ROW_PLAN.md`; `docs/SQL.md`. |
| T340-SQL-SRG0E | One parse per statement shape, and a range that builds its index | done | `Engine._parse_cached()` keyed its cache on the exact text, so a client that inlines its values paid a full tokenize and parse per row (bound parameters always hit; inline literals never do). `literal_shape()` scans a statement once into a literal-free key plus its values, `Engine._shape_cache` keeps one parsed tree per key, and `rebind_literals()` rebuilds only the nodes on the path to each literal. A shape is stored only when the parser's literal order and types agree with the text scan, and comments, quoted identifiers, dollar quotes, named parameters, and backslash escapes are refused up front, so a folding or reordering parser keeps the exact-text path; a sign is an operator, so `= 5` and `= -5` are different shapes. `_select_shape()` and `_insert_plan()` now key on the shape instead of the statement object, so both memos keep hitting across a rebind. With the cache off and on in one process: 20,000 inline single-row inserts 87.3 -> 42.9 us/row (2.04x, 11.5k -> 23.3k rows/s), a varying-text point read 175.0 -> 85.7 us (2.04x); bound parameters unchanged. Second fix: `range_pushdown_allowed()` read `store._payload_index` directly, so a range on a fresh store was never pushed and the row scan that replaced it never built the index, leaving every later range query on the same slow path; the gate now builds the index the way `payload_candidates()` does, but only once an ordered comparison is present, so a key lookup or an ordered page does not pay for it. `count(*) WHERE category = ? AND qty > ?` at 20,000 rows: 46 ms on every call becomes a one-time 280 ms build then 1.26 ms; at 50,000 rows steady state is 1.26-1.32 ms against sqlite3's 1.86-1.89 ms (1.4x faster). The 1v1 lane binds parameters, so it moves only on join 0.778 -> 0.546 ms and order_limit 0.282 -> 0.177 ms; its remaining gaps are store-side insert cost and generic select machinery, not parsing. Tests `tests/test_sql_statement_shape.py` (18), `tests/test_sql_planner.py` (13, three reworked), `tests/test_rd_p2_sql_bounds.py`; receipt `labs/data/sql_statement_shape_t340.json`; report `labs/reports/T340_SQL_STATEMENT_SHAPE.md`; `docs/SQL.md`. |
| T330-SQL-PBVEG | Index answers for filtered aggregates, and a kind cache | done | Four fixes to the aggregate read path. `PayloadIndex.field_kinds` walked every distinct value in a field on every range query (10 ms at 100k rows) and is now cached per write epoch, dropped by every public mutator; `_fast_group_aggregate` iterates an exact payload plan's keys and skips the compiled predicate, the T253 rule applied to GROUP BY; `_index_counts` accepts a table key prefix so a declared table can answer `count`/`sum`/`avg`/`min`/`max` from postings, guarded to the row path when a column has more postings than four times the candidates; `_eval_series` resolves a plain column once per group instead of per row; `_insert_plan` memoizes column resolution, the coercion spec, and the default/NOT NULL lists per statement, guarded by a column-name token because `ALTER TABLE` mutates the list in place. 100k rows, 200 queries: `range_count` 6.72 -> 3.24 ms, `order_limit` 2.92 -> 0.18 ms (the ordered page path also asks for kinds), `group_by` 135.9 -> 91.7 ms, `filter_agg` 35.8 -> 11.7 ms once PR #222's exact-key iteration reached the same guard, `join` 118.9 -> 86.1 ms from PR #223's streaming join, and `bulk_insert` 24.5k -> 29.5k rows/s from the plan memo, all merged the same day. Mycelium now leads PostgreSQL on order_limit, point_get, update, and delete at 100k. The join and filtered-aggregate gaps are the generic dict-row pipeline and need a compiled join-aggregate path, not a tune. Digests still match sqlite3, PostgreSQL 17, and MySQL 8.4 on all six read shapes; corpora 90/90, 90/90, 59/59; conformance 15/15. Report `labs/reports/T330_SQL_INDEX_AGGREGATES.md`; tests `tests/test_sql_index_aggregates.py`, `tests/test_sql_migration.py`. Merged with PR #222, #223, #226, #225, and #228; full suite 3,520 passed, 31 skipped. |
| T336-OPS-ZGM38 | The 0.4.0 release | done | Tagged `v0.4.0` at `b84d5d3` on 2026-12-22 after a full QA ladder: 3,557 Python and 322 Node tests, `coreforge check` 40/0, `doctor` 50/0, 27/27 pages with poststruct PASS, eyes 24/13, conformance 15/15, corpora 90/90, 90/90, 59/59, and every lane dispatched on the tree (test, scale-gate, Deploy Docs, sync, soak smoke, release.yml, publish dry run). The changelog needed one fold first: `[0.4.0]` was drafted 2026-12-19 and the work since piled into `[Unreleased]`, so two 39-item sections described one release; the merge keeps 78 items byte-identical, drops the two pointers, and groups by Added/Changed/Performance/Fixed. Publish run 51119248038 is green on all nine jobs; `check_published` reads 0.4.0 on all four registries, `verify_release.py` against the downloaded Release assets says all registries serve the built artifacts, and the Release carries 10 assets including all four native wheels. Six macOS jobs stalled with `runner_name: ""` and zero steps; every one that started passed, and a rerun always took a runner, so it is capacity. Report `labs/reports/T336_OPS_040_RELEASE.md`. |
| T335-OPS-DAM73 | The rendered publish lane, dry-run twice | done | The lane was re-rendered on the coreforge 1.10.4 move (T331, PR #227) and had never been dispatched from that tree. `mode: dry-run` from `6180739` failed only on `publish-pypi-native (macos-latest)`, which was cancelled with `runner_name: ""` and zero steps (runner capacity, the documented stall); the re-dispatch from `f227622` (run 51099535832) is green on all seven publisher jobs with `release` and `verify` skipped. The macOS, Windows, and arm native jobs now pass the T274 `scripts/pypi_oidc_publish.py` path that the `v0.3.1` tag run failed at upload. Nothing was published: `check_published.py` still reads 0.3.1 on all four registries and the tags are `v0.3.1`/`v0.3.0`. The first real cut stays open with the changelog fold. Report `labs/reports/T335_OPS_DRY_RUN.md`. |
| T334-SQL-W4BJG | Non-numeric `sum`/`avg` name the type in PostgreSQL | done | `_fast_group_aggregate` accumulated `sum` with `current + number`, so a PostgreSQL `sum(text)` answered the concatenation `'alphabeta'`, and the row path's `avg(text)` leaked a Python message (`could not convert string to float`) as a `22023`. `_refuses_non_numeric_aggregate()` marks the dialects that have no `sum(text)`: PostgreSQL, whose three aggregate paths now answer `42883 function sum(text) does not exist` / `avg(text)` / `sum(boolean)`, while MySQL and SQLite keep coercing text to a number. `_fast_group_aggregate` declines the spec when the argument's declared type is not numeric so the row path raises, `_aggregate` and the window path call `_require_numeric_aggregate()` before reducing, and `count`/`min`/`max` over text are unchanged. Tests `tests/test_sql_dialects.py` cover ungrouped, grouped, and `OVER ()` forms plus the MySQL and SQLite controls; SQL suites 1,858 passed. Report `labs/reports/T334_SQL_NUMERIC_AGGREGATES.md`. |
| T333-SQL-ENYQ0 | Grouped aggregates as array work over payload columns | done | The T290/T291/T330 paths answer a filtered aggregate from the payload index and then walk the candidate rows in Python, so a 100k-row `GROUP BY` over 20 groups spent 38-46 ms on `sum`/`avg`/`min`/`max` and 6 ms on a group count. `mycelium/store/columns.py` adds revision-scoped column views over the store's payloads: a table mask, a numeric float64 view and a coded int32 view per field, and the id-to-key-order rank map, all filled in one pass and all dropped on the next write. `Engine._column_group_aggregate` answers one table, a plain-column `GROUP BY`, `count`/`sum`/`avg`/`min`/`max` over one column, a pushed filter, `ORDER BY` over a select position, and `LIMIT`/`OFFSET` with a mask and array reductions; it runs after the scalar path and before the posting group paths. `_column_filter_mask`/`_column_compare` build the same mask for equality, membership, ordered numeric comparison, and `$and`/`$or`; anything else, a field spelled two ways, a non-scalar value, a 4M-row overrun, `HAVING`, `DISTINCT` aggregates, a CTE, a set operation, a window, or a MySQL text group key falls back to the row path. A `Transaction` store reports no views, so staged rows stay exact. An ungrouped aggregate still answers one row on an empty match and `sum`/`avg`/`min`/`max` still answer `NULL` for a group with no values. MySQL group keys are now gated on the declared type's OID instead of a name list, so `double precision` groups. 100k x 8D, 20 groups: `sum` 38.134 -> 1.181 ms (32.3x), `avg` 38.798 -> 1.204 (32.2x), `min`/`max` 46.513 -> 1.754 (26.5x), all five 44.175 -> 2.816 (15.7x), group count 6.085 -> 0.927 (6.6x), `ORDER BY count(*) DESC` 6.233 -> 0.485 (12.9x), `WHERE n > 500 ... LIMIT 5` 17.016 -> 0.390 (43.6x); against the true row path the same receipt records 58x-574x. 50k declared SQLite table: `group_by_float` 46.058 -> 0.544 (84.7x), `group_by_float_wide` 77.775 -> 0.801 (97.1x), `group_by_int` 17.460 -> 0.528 (33.1x), `filter_agg_float` 4.476 -> 0.238 (18.9x), every answer digest unchanged. Cold first query 132 ms (payload-index build included) then 1.0 ms warm. `experiments/sql_index_counts.py` disables the column path in its fallback engine again. Tests `tests/test_sql_column_aggregates.py` (40); full suite 3,548 passed, 79 skipped; corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; conformance 15/15. Reports `labs/reports/T333_SQL_COLUMN_AGGREGATES.md`; receipts `labs/data/sql_group_index_100k_t333.json`, `labs/data/sql_filtered_agg_50k_t333.json`. |
| T332-SQL-MNDNH | Triage the merged SQL perf work, and re-baseline the combined tree | done | Five SQL/perf branches merged in one day while the 1v1 lane was being measured, and every receipt in `labs/data/` described its own branch tip against a base that no longer matched the tree. `labs/reports/T332_SQL_TRIAGE_COMBINED.md` names what each landed commit moves, then re-measures `dec7bae` against the three bases with the same scripts: cross-field `$and` 50.6x on the wide-equality case, filtered float aggregate 5.6x, integer `GROUP BY` 3.2x, integer `GROUP BY` with `HAVING` 9.6x, limited joins 25-34x, AUTOINCREMENT insert 51.9x (now 0.95x the explicit-id control), bulk insert 1.31x, transactional parameterized insert 1.22x, and the first committed 1v1 receipt at 100k rows. All digests match on every case. The search-perf gate still passes with identical bytes per query, so the CI baseline stays valid. Two notes recorded: the Rust WAL assembler from `9838a61` is inactive in this sandbox because the installed `mycelium_core` wheel predates it, so write numbers are the Python path; and `join_both_filtered_limit` is still 700 ms, the one shape streaming does not reach. Receipts refreshed: `payload_cross_field_and_50k.json`, `sql_filtered_agg_50k.json`, `sql_join_insert_50k.json`, `sql_autoincrement_insert.json`, new `sql_1v1_100k.json`. |
| T329-VECTOR-AGQRR | One vector workload against pgvector and Qdrant | done | `experiments/vector_1v1.py` loads the same SIFT1M slice into Mycelium, pgvector 17, and Qdrant 1.21, asks each for the same top-10, and records build time, on-disk bytes, recall against exact squared-L2 truth, and p50/p95/p99 plus QPS, with five warm-up queries per engine. 1M x 128, 200 queries: Mycelium `e8ivf` nprobe 8 builds in 37.7 s to a 181 MB snapshot at recall 0.9995, p50 6.11 ms, 161 QPS; pgvector HNSW m=16 ef_search 100 takes 3,517 s and 1,427 MB for recall 0.9923, p50 8.22 ms, 124 QPS; Qdrant HNSW m=16 hnsw_ef 128 takes 105 s and 875 MB for recall 0.9913, p50 5.30 ms, 185 QPS. At 200k the same order holds: 36.3 MB and 7.0 s against pgvector's 288 MB and 159 s at a higher recall. The honest caveats are in the report: the in-process 1M build peaks near 5.0 GB RSS against pgvector's 1.52 GB container and Qdrant's 635 MB, Mycelium's latency has no socket hop, and Qdrant needed `indexing_threshold=1` before its HNSW was used at all (the default leaves an appendable segment as a brute-force scan that reports 1.000 recall). Report `labs/reports/T329_VECTOR_1V1.md`; harness `python -m experiments.vector_1v1`. |
| T328-SQL-QSQMP | A 1-v-1 SQL benchmark against real engines, and the three gaps it exposed | done | `experiments/sql_1v1.py` runs one workload over the embedded `sql.embedded` engine, a real `sqlite3` file, PostgreSQL 17, and MySQL 8.4, recording p50/p95/p99 and a row digest per operation. 100k rows, 200 queries: all six read digests match across the four engines. The first pass exposed three defects. (1) A range predicate never reached the payload index on the SQLite dialect, because `supports_payload_range_pushdown()` is False for mixed storage classes; `planner.range_pushdown_allowed()` now pushes the range when the loaded index proves the column holds one kind (numbers for a numeric bound, strings for a text bound), and the exact predicate still re-checks every candidate. (2) `CREATE INDEX` was metadata only, so `Engine._ensure_payload_index()` builds and persists the payload index a declared index implies. (3) The `ORDER BY col LIMIT n` ordered walk bailed on `table.prefix` and `_store_has_separator()`, so it was dead code for every declared table; it now walks with a prefix filter (an unprefixed table still bails when other tables share the store) and sorts a tie group numerically when the key column is an integer. 100k rows: `range_count` 897 -> 31.5 ms (28x), `filter_agg` 285 -> 38.4 ms (7.4x), `group_by` 469 -> 131 ms (3.6x), `order_limit` 464 -> 2.90 ms (160x), with identical digests. Remaining gaps, in order: insert throughput 23.2k rows/s vs SQLite 371k, join 117 ms vs 3.8/2.0 ms, `group_by` 131 ms vs Postgres 11.5 ms, and `range_count` still materializing candidate rows. Tests `tests/test_sql_planner.py`, `tests/test_sql_order_limit.py`; report `labs/reports/T328_SQL_1V1.md`. |
| T327-SQL-EERNJ | UPDATE ... FROM and DELETE ... USING match through a key index | done | Both statements built the cartesian product of the target and the source in Python and merged every pair, so 5,000 x 5,000 meant 25M dicts; `DELETE ... USING` capped the source product but never the target x source one, and `UPDATE ... FROM` had no cap at all. `_source_equality_pairs()` reads the `t.col = s.col` conjuncts (qualified, unqualified, or several columns), `_source_index()` buckets the source once on `self._value_key`, and `_source_candidates()` gives each target row one bucket; the exact predicate still runs on every candidate and source order inside a bucket is preserved, so answers and 'first match wins' do not change. Without an equality pair the cartesian path stays behind a `54000` cap of 1,000,000 target x source pairs. 1,000 x 1,000: update 5.447 -> 0.0208 s (262x), delete 2.944 -> 0.0216 s (136x); 5,000 x 5,000 runs in 0.098 / 0.112 s. Tests `tests/test_sql_update_from_index.py` (9); experiments `sql_update_from.py`, `sql_bulk_update.py`; receipts `labs/data/sql_update_from.json`, `sql_update_from_1k.json`, `sql_bulk_update.json`; report `labs/reports/T327_SQL_UPDATE_FROM_INDEX.md`. Also re-measured the bulk UPDATE residual after T069-SYN-96MXM's `replace_many`: 144.4 -> 127.7 ms per 5,000-row statement, and a flat profile with the index held out (no single next lever in the executor). |
| T326-SQL-0XRCN | One declared fit precision: the codec encodes at the float32 a snapshot stores | done | A compact store kept two fits. `MyceliumKV` wrote `compact_center`/`compact_scale` as `float32` but the live codec encoded with its `float64` `fit()`, so a reloaded codec produced different code bytes, `fit_sha256` moved on reload, `describe()` declared a fit the snapshot did not hold, and the JavaScript codecs declared `float64` while Python declared `float32` (the conformance harness compared manifests "within float32" to tolerate it). `docs/FORMAT.md` already said `float32`; the codec now honours it. `declared_center`/`declared_scale` in `mycelium/store/packed.py` round the fit, and a scale steps one float32 up when rounding would shrink it so the fit still covers its training vectors; `fit()` rounds the center before measuring `max_abs`; `fit_arrays()`/`describe()` report the stored fit unchanged, so a fitted codec reports its declared float32 fit while a codec loaded from an existing artifact keeps exactly the fit that artifact declares. Applied to D4, E8, residual-E8, both high-recall bases, and scalar-int8 in Python, to `shared/codec-core.js` (`declareCenter`/`declareScale` in `fitCommon`, `fitD4`, `fitE8`, `fitE8HP`, `fitE8E8`, `fitScalarInt8`) and the inline E8 fit in `mycelium-snapshot.js`; `web/public/js/codec-core.js` regenerated. Python and JavaScript declare the same fit for 64 random centers and scales. Codes and digests moved, so the golden corpus, `conformance_phase0.json`, the packed-e8 node artifacts, `node_init_receipt.json`, `update_range_receipt.json` (drift 0.00053764 -> 0.00053762), and one `lane_lab.test.mjs` golden were regenerated; the harness is now 185/185 parity with an exact `product_writer` check. With one declared precision the T324 export reopens: `export_portable()` always writes from the open store, 200k x 64D 1.721 -> 1.072 s (1.60x) and 1M x 64D 9.402 -> 5.445 s (1.73x) with identical bytes, codes, and fit. Two fixtures were repaired rather than regenerated: `node_init_receipt` seeded three vectors tied at distance 2 and `b` is now strictly closer, and `test_remote_search_chunks_match_the_whole_code_section` pins the ranking exactly and the distances within 1e-12 because a BLAS gemv rounds per batch shape. Tests `tests/test_fit_precision.py` (6); full suite 3,296 passed, 56 skipped pure Python and 3,337 passed, 16 skipped with the native wheel at `auto` and at `shadow`; Node 304 passed; sidecar 36; docs 351 files, 0 missing. Report `labs/reports/T326_CODEC_FIT_PRECISION.md`; receipt `labs/data/export_cost.json`. |
| T325-SRV-TDDJ0 | Grow the `/srv` filter language past equality | done | `srv/rust/src/lib.rs` `matches()` was equality-only. It now evaluates the shared predicate language from `mycelium/filters.py`: `$eq/$ne/$in/$nin/$gt/$gte/$lt/$lte/$exists`, top-level `$and`/`$or`, typed comparisons (bool is never a number, numbers compare across int/float, strings compare by code point), structural equality for arrays and objects, missing fields never match a field operator, and a malformed or unknown operator narrows to no match. Tests: six unit tests in `lib.rs` plus `srv/rust/tests/filter.rs`, which drives `search` over the committed `corpus.mycs3` fixture and pins the same nine counts the SQL oracle pins. `cargo test --workspace` green. |
| T324-SQL-0MMY0 | Portable artifact over both SQL wire doors | done | `--portable` on `python -m mycelium_ext.connectors.sql` already existed; this pins it at the wire level for pgwire and MySQL (`tests/test_sql_portable_wire.py`: `SELECT`, `SHOW`, and the catalog read, writes and DDL refused, artifact digest unchanged, no WAL/lock/delta beside it) and maps SQLSTATE `25006` to MySQL `1290` (`ER_OPTION_PREVENTS_STATEMENT`), which used to fall through to `1105`. The paired export-without-reload idea is a recorded negative result: 1.64x at 200k x 64D (1.75x at 1M) with identical codes, but the live store declares full-precision codec fit parameters while the snapshot stores `float32`, so artifact bytes and `content_hash` change and `tests/test_vector_fanout.py` catches a last-bit chunked/whole divergence. Reverted; receipt `labs/data/export_cost.json`, harness `python -m experiments.export_cost`. |
| T323-GAMES-8XSVV | Write the games/world-state PRD (proposed, no code) | prd-written | `labs/PRD_GAMES.md` defines six nouns over primitives that already ship: `World` (seed, ruleset), `Tick` (hash-chained ledger, one WAL frame per tick), `Action` (idempotency key with CAS), `Heartbeat` (lease TTL), `Checkpoint` (tick to `BranchStore` branch), `Replay` (hash comparison with first divergence). A Godot 4 slice loads a `MYCS4` pack over range reads and branches a save per playtest; a C ABI covers Unity/Unreal. Non-goals pin the ECS, netcode, renderer, and cross-platform float determinism. First unblocked task: G1, `mycelium/world.py`. Refinement: Synmergia is on Godot 4.7.2, so G7 is pinned to 4.7 and the C ABI is specified (`myc_open/put/get/search/branch/flush`, opaque handle, caller-owned `myc_bytes`, no callbacks, `cbindgen` header diff). |
| T322-CRYPTO-HP1PV | Write the encryption PRD (proposed, no code) | prd-written | `labs/PRD_ENCRYPTION.md` defines the opt-in `MYCE1` envelope: chunked XChaCha20-Poly1305 over `MYCS3`/`MYCS4`/backup files, Argon2id/X25519/Shamir key wrapping, a detached integrity receipt that needs no key, and client-side search so the host stays a dumb blob store. Threat models T1 (stolen media) and T2 (untrusted host); non-goals pin SSE, convergent encryption, plaintext routing, and any default change. First unblocked task: E1, the Rust cipher. Refinement: shares adopt `dhaupin/vant`'s horcrux shard record (`index/total/threshold/payloadHash/data/shardHash`, census, quorum, strict read) so a Vant carrier can print or scan them, and carriers stay Vant's layer (E5b). |
| T321-SQL-ZHZ03 | Repackage a portable artifact without a writable copy | done | `export_portable()` re-loaded `self.path`, so on a portable handle it failed with a pickle message (the open item from T320). `portable.py` splits `export_store(store, ...)` out of `export_snapshot(path, ...)`, and `MyceliumDB.export_portable()` writes from the in-memory store when the handle is portable; `MyceliumDB.portable` is a class attribute now. `tests/test_portable_reexport.py` (6) proves MYCS3->MYCS4 and MYCS4->MYCS3 repackaging keeps keys, payloads, codes, and codec, that MYCS3->MYCS3 with a fixed `created` is byte-identical, and that a repackaged artifact serves SQL. Report `labs/reports/T321_SQL_PORTABLE_REEXPORT.md`. |
| T320-SQL-3TGG5 | Attach a portable artifact as a read-only schema | done | `ATTACH DATABASE` always opened writable, so attaching a `MYCS3`/`MYCS4` artifact answered `58030` with a pickle message. `mycelium.portable` now owns the one `PORTABLE_MAGICS` tuple and `looks_portable()` (removing three copies in `db.py`, `collection.py`, `cli.py`), and `_attach` opens a portable path with `open_portable`, so the attached schema is read-only and the existing gate answers `0A000` for writes. `tests/test_sqlite_attach_portable.py` (8) covers MYCS3/MYCS4 attach, join with the primary table, refused writes that leave the artifact byte-identical, `DETACH`, `58030` on a truncated artifact, and the shared magic tuple. Report `labs/reports/T320_SQL_ATTACH_PORTABLE.md`. |
| T319-SQL-S2FQQ | The SQL door and the /srv filter agree on the shared fixture | done | `T318-SYN-R7HTM` committed `srv/rust/tests/fixtures/corpus.mycs3` as the /srv contract and gave the Rust `search` an equality-only `where`. `tests/test_srv_fixture_sql.py` pins the same bytes to the SQL surface: nine predicates (`=`, `<>`, `>`, `>=`, `<`, `<=`, `IN`, `AND`, `OR`) select the same keys as `mycelium.filters.compile_where`, the four index paths answer from the portable artifact, and `/v1/query` over `HttpApiServer(open_collection())` agrees. One test module; no engine or format change. Report `labs/reports/T319_SQL_SRV_FIXTURE.md`. |
| T318-SQL-45K78 | Serve SQL and HTTP from a portable snapshot | done | A sidecar consumer holds a MYCS3 artifact, but `serve-http` and the SQL runner both called `MyceliumDB.open()` and refused a portable path. `serve-http --portable` opens with `open_portable` (read-only by construction, `/health` reports `portable`), refuses `--workers` and `--warm-index` with a reason, and `python -m mycelium_ext.connectors.sql --portable` implies `--read-only`. No storage or format change. `tests/test_sql_portable.py` (11) covers the four index paths over a snapshot, `25006` on a write, the HTTP door (`42501`), and a real `serve-http --portable` process. Report `labs/reports/T318_SQL_PORTABLE_DOOR.md`. |
| T317-SQL-JTXZJ | A plan estimate without a key set | done | `estimated_candidates` materialized the whole intersection or union of a multi-condition filter just to take its length: a two-range window spent 13.3 ms planning. `estimate_candidate_count` bounds a filter instead (single field exact, `$and` = smallest child, `$or` = sum) and `_scan_candidates` prefers it. 100k rows: two-range plan 13.267 -> 0.029 ms and the query 15.10 -> 0.233 ms; `$or` plan 12.786 -> 0.028 ms (its 13.4 ms query is the union key set the executor still needs); single-range and unfiltered plans unchanged. `EXPLAIN` reports an upper bound for multi-condition filters. Also adds `tests/test_http_sql_paths.py`, which proves the four index-backed SQL paths answer the row path over `/v1/query` for connector consumers. Tests `tests/test_sql_plan_estimate.py` (13), `tests/test_http_sql_paths.py` (8); report `labs/reports/T317_SQL_PLAN_ESTIMATE.md`. |
| T315-SQL-K9GV3 | An ORDER BY page inside a range | done | `WHERE n >= 500 ORDER BY n LIMIT 10` built a 50k-key candidate set and walked 50k entries to find ten rows. `_ordered_range_bounds` reduces a filter to bounds on the ordering column and `_ordered_bound_index` bisects the ordered list, so the walk starts at the first match and no candidate set is built. 100k rows: `n >= 500 LIMIT 10` 324.7 -> 0.160 ms (2,030x), `n DESC` 324.8 -> 0.171 ms, text `s >= 's45'` 119.5 -> 0.167 ms, `n >= 990` 5.586 -> 0.167 ms, a two-range window 198.2 -> 15.10 ms (the remaining cost is the planner's `$and` estimate). A contradictory range, another column, `$or`, `$ne`, `$in`, `$exists`, a bool, or a wrong-typed bound keep the candidate path. Tests `tests/test_sql_order_limit.py` (134); fuzz 1,350 statements, 0 differences; report `labs/reports/T315_SQL_ORDER_RANGE.md`. |
| T313-SQL-KAH51 | The key as an ORDER BY tiebreak | done | `ORDER BY n, id LIMIT 10` is how a page is paged, and T309 accepted only one order item. `_order_index_rows` now accepts the single-column primary key as a second item: ties are stored by key, so the four direction combinations are walk/reverse-run variants of the same index order. 100k rows: `ORDER BY n, id LIMIT 10` 440.7 -> 1.923 ms (229.2x), `n DESC, id DESC LIMIT 10` 454.0 -> 1.904 ms (238.4x), `n, id DESC LIMIT 10` 442.6 -> 2.117 ms (209.1x). An integer key and a non-key second item keep the sort. Tests `tests/test_sql_order_limit.py` (84); fuzz ORDERS gains five two-key shapes, 1,350 statements, 0 differences; report `labs/reports/T313_SQL_ORDER_TIEBREAK.md`. |
| T311-SQL-JZP9S | DISTINCT values read from the payload index | done | `SELECT DISTINCT s FROM t ORDER BY s` scanned, projected, deduplicated, and sorted every row. `_fast_distinct_values` reads the column's posting keys, sorts the distinct values, and intersects each posting with an exact filter. 100k rows: `DISTINCT s ORDER BY s` 456.5 -> 0.060 ms (7,650x), `LIMIT 5` 491.4 -> 0.061 ms, `DISTINCT n` 519.0 -> 0.396 ms, `DESC LIMIT 5` 522.0 -> 0.360 ms, filtered 14.41 -> 3.431 ms. Refuses no ORDER BY, another order column, multi-column DISTINCT, the key/vector column, a folded text column, a mixed-type column, an inexact filter, and a transaction overlay. Tests `tests/test_sql_distinct_values.py` (57); fuzz 1,350 statements, 0 differences (it caught a `SELECT n` tag mismatch first); report `labs/reports/T311_SQL_DISTINCT_VALUES.md`. |
| T309-SQL-SR0MZ | ORDER BY page read from the ordered index | done | `SELECT ... ORDER BY n LIMIT 10` built and sorted every row. `_order_index_rows` reads the first `OFFSET + LIMIT` matches in the column's sorted `(value, key)` list and fetches only those rows; ties keep key order both ways, NULLs follow the dialect default, and an exact filter narrows the walk. 100k rows: `LIMIT 10` 288.3 -> 2.076 ms (138.9x), `DESC LIMIT 10` 288.1 -> 2.367 ms, `LIMIT 100` 294.2 -> 3.077 ms, `OFFSET 5000` 313.7 -> 29.31 ms, filtered 11.49 -> 2.559 ms. Refuses a second key, an expression, the key/vector column, no LIMIT, a page covering the table, a folded text column, a mixed-type column, an inexact filter, and a transaction overlay. Tests `tests/test_sql_order_limit.py` (58); fuzz 1,350 statements, 0 differences; report `labs/reports/T309_SQL_ORDER_LIMIT.md`. |
| T307-SQL-K3Q7B | Key IN and NOT IN lists measured, both closed | done | A key `NOT IN` complement walk was implemented, measured, and reverted: it pays the same O(list) setup as the scan and the row work it saves is small, so 30-97% coverage all measure 0.99-1.05x (50k text keys, `SELECT id`, parse excluded). A key `IN` list sweep confirms the existing quarter-table rule: 6.34x at 5%, 1.64x at 25%, 1.04x at 33%, 0.97x at 50%, so the crossover is near 30% and the rule stands. The MySQL/SQLite text-key prefix stays refused because a case- and accent-insensitive match is not a contiguous byte range; a correct fast path needs a folded key column. Tests `tests/test_sql_in_list.py`; experiment `experiments/sql_key_lists.py`; receipt `labs/data/sql_key_lists_t307.json`; report `labs/reports/T307_SQL_KEY_LISTS.md`. |
| T306-SQL-Z8E5X | sum/avg/min/max in one index pass | done | A five-aggregate statement built every row once per aggregate. `_fast_aggregates` (which replaces `_fast_distinct_count`) reads the index once per column and answers `count(*)`, `count(col)`, `count(DISTINCT col)`, `sum(col)`, `avg(col)`, `min(col)`, and `max(col)` from posting lengths, `value x count`, `ordered_extreme`, and `_average_result` (so MySQL still rounds an integer average to four decimals, which the fuzz caught). Integer values only: a float sum depends on row order and keeps the row path. 100k rows: the five-item statement 696.5 -> 0.839 ms, `sum(n)` 382.1 -> 0.331 ms, `avg(n)` 391.4 -> 0.327 ms, filtered `sum(n)` 14.0 -> 3.76 ms. Tests `tests/test_sql_index_aggregates.py` (82); report `labs/reports/T306_SQL_INDEX_AGGREGATES.md`. |
| T305-SQL-WXK5N | GROUP BY counts and count(DISTINCT col) from the index | done | `SELECT s, count(*) FROM t GROUP BY s` built every row to bump a counter and `count(DISTINCT s)` built every row to fill a set. `_index_counts()` reads the index's posting lengths, `_fast_distinct_count` answers `count(DISTINCT col)`/`count(col)`, and `_fast_group_counts` answers a one-column count group, merging explicit nulls with rows that never carried the field and sorting groups by `min(posting)` so the row order matches the row path. A filtered group, `sum`/`avg`/`min`/`max`, `HAVING`, `ORDER BY`, a second group column, a key or vector group, and a transaction take the row path. 100k rows: `GROUP BY s` 251.6 -> 4.62 ms, `count(DISTINCT s)` 384.5 -> 0.047 ms, `count(s)` 374.5 -> 0.050 ms. Tests `tests/test_sql_group_counts.py` (78); experiment `experiments/sql_index_counts.py`; receipt `labs/data/sql_index_counts_t305.json`; report `labs/reports/T305_SQL_INDEX_COUNTS.md`. |
| T303-SQL-5S37M | Differential fuzz covers the min/max shortcuts | done | The fuzz toggled the key-range read, exact count, `count`, and `payload_plan`, but left `_fast_extreme` on for both databases, never built a payload index, and only projected `min(n)`/`max(n)`. `variants()` now toggles `_fast_extreme`, `build()` builds the payload index, and the projections add `min(id)`, `max(id)`, `min(s)`, `max(s)`, `max(b)`, `min(n) + 1`, and `max(n) AS top`. 6 seeds x 200 statements x 3 dialects: 3,600 statements, 0 differences; a mutation that returns `0` for every fast extreme is caught. Receipt `labs/data/sql_path_fuzz_t303.json`; report `labs/reports/T303_SQL_FUZZ_EXTREME.md`. |
| T302-SQL-5APA3 | Answer min/max from the key order and the index | done | `min(col)`/`max(col)` built every row to keep one value. `ordered_extreme()` reads the payload index's sorted `(value, key)` list, `MyceliumKV.payload_extreme()` answers from a loaded index only (an exact `payload_plan` for a filter), and `_extreme_value` answers the single key from `ordered_keys()` with `int` conversion for a `bigint` key. Refuses a mixed-type field, a conservative candidate set, a key prefix or multi-table store, a transaction overlay, and any statement with a group, order, limit, or two aggregates. 100k rows: `min(n)` 353.8 -> 0.035 ms, `max(id)` 358.1 -> 0.034 ms, `min(n) WHERE s = 's7'` 12.7 -> 0.107 ms, `max(n) WHERE n > 500` 337.1 -> 3.34 ms, all answers identical. Tests `tests/test_sql_minmax.py` (56); experiment `experiments/sql_minmax.py`; receipt `labs/data/sql_minmax_t302.json`; report `labs/reports/T302_SQL_MINMAX.md`. |
| T300-SQL-7BS87 | Read an omitted payload column as NULL | done | A declared column a row never carried read as NULL only in an unaliased scan. `x.n`, `t.n`, and `d.n` raised `column does not exist`, and so did `DELETE/UPDATE ... WHERE n IS NOT NULL` and `RETURNING n`. `_row_builder` now fills the alias-qualified name too, `_collection_rows` takes `fill_columns` (set by `_relation_rows`), and `_eval_row(table, row, alias)` fills both names for write predicates and `RETURNING` on a copy, so an update never materializes a field the row never had. Unknown columns still raise 42703. Tests `tests/test_sql_write_path.py` (17 across three dialects); report `labs/reports/T300_SQL_NULL_COLUMN_WRITE.md`. |
| T298-SQL-ZATFZ | Differential fuzz covers UPDATE and DELETE | done | The read-only fuzz could not see the write shortcuts. `make_write`/`make_statement` add UPDATE and DELETE from the same predicate pools; `run_seed` builds two databases from one seed and compares the result and the whole table (`store_state` reads the store directly) after every statement. 1,200 statements across PostgreSQL, MySQL, and SQLite plus the 2,700-statement pytest run show 0 differences; a deliberate one-row corruption proves the state check fails when it should. It found a real error on both paths: a write whose WHERE names a column some row never carried raised `column does not exist` instead of NULL. Fixed in T300-SQL-7BS87. Test `test_the_fuzz_covers_writes`; report `labs/reports/T298_SQL_WRITE_FUZZ.md`. |
| T297-SQL-PHASF | Stop the scan when a DISTINCT page is full | done | T294 made `SELECT DISTINCT ... LIMIT` correct by reading every match. `_scan_rows` now takes an optional `stop(row)` callback and reads in growing 256-row pages; `_distinct_stop` answers once `offset + limit` distinct projections are seen. The stop is only built when the projection is plain, a `LIMIT` exists, the order is absent or the key order, and the scan already applies the whole predicate; a descending key order walks the store from the end. 50,000 rows: `SELECT DISTINCT bucket FROM documents LIMIT 2` 167.49 -> 0.06 ms, the `<>`-filtered form 215.00 -> 15.33 ms. The differential fuzz caught two unsound first cuts (an unpushed predicate and a forward walk for `ORDER BY id DESC`); both are guarded and pinned. Tests `tests/test_sql_scan_limit.py` 60 -> 87; receipt `labs/data/sql_scan_limit_t297.json`; report `labs/reports/T297_SQL_DISTINCT_PAGE.md`; `docs/SQL.md`. |
| T295-SQL-N58QY | Read a descending key page from the end | done | T294 let an ascending `ORDER BY` on the single primary-key column stop the scan, but a descending order still read the whole table and sorted it. `_scan_rows` now takes the direction, treats `desc` like `asc` for the page size, continues the pagination with `before=` instead of `after=` (reusing `after=` would re-read the top keys), and walks `store.ordered_keys()` in reverse on the unfiltered fast branch. 50,000 rows: `ORDER BY id DESC LIMIT 10` 156.11 -> 0.19 ms, `WHERE bucket = 'b1' ORDER BY id DESC LIMIT 10` 140.87 -> 1.28 ms; multi-column, expression, and `NULLS FIRST/LAST` orders still read every match. Tests wrap the store's payload reads and assert a page reads at most `offset + limit + 1` payloads in both directions (`tests/test_sql_scan_limit.py` 39 -> 60); receipt `labs/data/sql_scan_limit_t295.json`; report `labs/reports/T295_SQL_REVERSE_PAGE.md`; `docs/SQL.md`. |
| T294-SQL-TSXRN | A LIMIT reaches the scan only when one row is one row | done | `_scan_rows` stopped after `offset + limit` rows whenever the predicate was pushed, but `DISTINCT`, `GROUP BY`, `HAVING`, a window frame, a set operation, and an aggregate decide the count after the scan, so `SELECT DISTINCT tenant FROM documents LIMIT 2` returned one row when the first two rows shared a tenant. One `row_per_row` predicate now gates both the scan limit and the `_primary_key_rows` key stop, and a second term lets an ascending `ORDER BY` on the single primary-key column skip the full read, because that order is the storage order. 50,000 rows: `ORDER BY id LIMIT 10` 140.78 -> 0.09 ms, `WHERE bucket = 'b1' ORDER BY id LIMIT 10` 131.97 -> 1.28 ms, residual-filtered ordered page 170.67 -> 14.92 ms; `DISTINCT bucket LIMIT 2` 0.05 ms with one wrong row -> 165.19 ms with the right two, because the scan cannot stop when the distinct set is full. Descending and multi-column orders still read every match. Corpora gain a `distinct-limit` case in all three dialects (PostgreSQL 90/90, MySQL 90/90, SQLite 59/59); a staged row inside `BEGIN` is visible in the page and `ROLLBACK` removes it; tests `tests/test_sql_scan_limit.py` (39); receipt `labs/data/sql_scan_limit_t294.json`; report `labs/reports/T294_SQL_SCAN_LIMIT.md`; `docs/SQL.md`. |
| T293-SQL-PPM6T | A pushed filter answers exactly what the SQL predicate answers | done | The differential fuzz `experiments/sql_path_fuzz.py` compares every shortcut with the plain row path on a table with nulls, absent payload fields, and duplicates, and found two disagreements. `to_json_filter` mapped `x IS NULL` to `{"x": null}`, which the payload filter reads as "present and null", so a payload that never carried the field was dropped before the predicate ran: `WHERE s IS NULL` lost that row on the plain row path, and the projection of the same row said NULL. It also mapped `<>`/`NOT IN` to `$ne`/`$nin` (which match a present null) and `x = NULL` to `{"x": null}`, so the count and page shortcuts overcounted: `count(*) WHERE id > ? AND s <> ''` reported 34 where the answer is 27, and the matching page returned no rows instead of `k0019`. The translation is now exact or absent: `<>` becomes `$and` of "not null" and "not equal", `IN` drops null entries, `IS NULL` matches present-null or absent, `= NULL`/`<> NULL` push nothing, and anything inexpressible still falls back to the row path. `SQLSyntaxError` is now an `SQLError` subclass with SQLSTATE `42601`, so the HTTP and D1 doors report a syntax error as `42601` instead of `22023`. Corpora gain a `null-comparison-semantics` case in all three dialects (PostgreSQL 89/89, MySQL 89/89, SQLite 58/58); `python -m experiments.sql_path_fuzz --seeds 1,2,3 --statements 300` compares 2,700 statements with 0 differences. Tests `tests/test_sql_path_fuzz.py` (26), `tests/test_sql_engine.py`, `tests/test_http_api.py`, `tests/test_sqlite_http.py`; receipt `labs/data/sql_path_fuzz.json`; report `labs/reports/T293_SQL_NULL_FILTER_FIDELITY.md`; `docs/SQL.md`. |
| T292-CORE-ZSCA2 | Decode default native codec batches into contiguous arrays | done | `D4Codec`, `E8BaseCodec`, and `E8Codec` gain `decode_into`; `decode` allocates and delegates, so arithmetic order and decoded bytes are unchanged, and each `decode_into` rejects an output slice of the wrong length. `NativeD4`, `NativeE8Base`, and `NativeE8` `decode_batch` take `Vec<Bound<PyBytes>>` (no input copy), allocate one contiguous `PyArray2<f64>`, and fill rows through `decode_into`. Wrapper batch decode is 1.09x-1.28x and direct decode 1.12x-1.43x on eight alternating pinned rounds at 1024 vectors, with matching code and decoded SHA-256; a reusable encode scratch measured 0.94x-1.03x and was dropped, so default encode is unchanged. In-tree callers are safe because `_validated_codes()` normalizes to `list[bytes]`; out-of-tree callers of the native extension must pass `bytes`. Merged from the core lane as PR #168 (`69d44ec`) without a task key in the title, recorded here as the alias. Report `labs/reports/NATIVE_DEFAULT_BATCH_CODEC.md`; receipts `labs/data/native_default_batch_speed*.json`; tests `crates/mycelium-core/tests/parity.rs` (decode parity, truncation, length). |
| T284-SQL-X99W5 | A comparison on a one-column text key is a key range | done | `_key_range_rows()` maps `>`, `>=`, `<`, `<=`, and `BETWEEN` on a one-column text key to `scan(start=..., end=...)`; `start` is inclusive and `end` exclusive, so an exclusive lower bound starts at the value followed by NUL, the smallest string greater than it, and an inclusive upper bound ends the same way. `_tighter_lower`/`_tighter_upper` intersect several bounds on one column (an exclusive tie wins), a reversed comparison flips through `_FLIPPED_COMPARISON`, and a tighter equality, `IN`, `LIKE`, or `GLOB` on the same column keeps its own path. A composite key encodes a typed JSON array and a non-text key is coerced to text, so neither preserves value order and both keep the scan (the earlier "a range cannot be a key bound" note named those two cases); a folding adapter also keeps the scan. A range walks the rows it returns, so `MAX_KEY_RANGE_FRACTION = 4` declines past a quarter of the table, counted exactly with `db.count(start=..., end=...)`. 12,000 rows: 8% range 39.96 -> 4.28 ms (9.3x), 100-row page 51.37 -> 0.75 ms (68.7x), 25% range 40.20 -> 12.28 ms (3.3x), 50% and full ranges 0.99x, composite `sku >` control 0.99x. Tests `tests/test_sql_key_range.py` (40); receipt `labs/data/sql_key_probe_t284.json`; report `labs/reports/T284_SQL_KEY_RANGE.md`; `docs/SQL.md`. |
| T283-SQL-G7FD3 | SQLite GLOB and its key range | done | `GLOB` is a keyword at comparison precedence with `supports_glob()` on the adapter (SQLite true; PostgreSQL and MySQL raise `GLOB is not supported by the <dialect> dialect`), so `NOT GLOB` and parameterized patterns parse. `_glob_tokens()`/`_glob_match_tokens()` implement `*`, `?`, and `[...]` with ranges, `^` negation, a leading `]` literal, and an unterminated class that matches nothing, using the same greedy backtracking shape as `LIKE`; `_compile_glob_match()` collapses `==` and `startswith`, and `_glob3()` ignores collations. `_glob_prefix_literal()` feeds the T282 range reader: `literal*` is a prefix, a wildcard-free pattern is an exact key, and `?`, `[`, or an inner `*` keep the scan. `_pattern_key_column(..., glob=True)` skips the `like_case_insensitive` gate, which is what makes SQLite eligible. 36k rows, composite `(sku, region)`: narrow prefix 153.67 -> 0.29 ms (528x), 28%-wide prefix 158.49 -> 51.39 ms (3.1x), wildcard-free 153.07 -> 0.29 ms (535x); class 189.04 vs 186.30 ms, table-covering 157.26 vs 158.18 ms, and trailing-column 156.97 vs 156.90 ms controls stay at scan cost. 12k single key: prefix 14.83 -> 0.33 ms (45.5x), exact 13.86 -> 0.11 ms (127x), covering control 15.02 vs 15.34 ms. SQLite corpus gains a five-step `glob-pattern` case (57/57, 169 steps); `implemented.json` records `glob-pattern` (22 implemented, 0 planned). Tests `tests/test_sqlite_glob.py` (41); receipt `labs/data/sql_key_probe_t283.json`; report `labs/reports/T283_SQLITE_GLOB_KEY_PREFIX.md`; `docs/SQL.md`. |
| T284-CORE-0G15F | WASM execution and high-recall conformance coverage | done | `experiments/rust_wasm_check.mjs` now executes every WASM export across 5 conformance lanes (30 vectors), both high-recall golden fixtures (18 cases / 36 vectors), the base fixture, non-golden round-trips, format helpers, and error paths; the Rust CI job installs pinned wasm-bindgen 0.2.130 and runs the script plus `tests/wasm_high_recall.test.mjs`. The cross-runtime conformance harness adds `e8_hp_6_10` (`e8-hp.v1.d64.b8.q6.r10`, 133 B) and `e8_e8_6_10` (`e8-e8.v1.d64.b8.q6.r10`, 134 B) golden snapshots; Python, Node, and browser lane receipts agree on 185/185 checks (golden files 32,457 B). `tests/test_format_freeze.py` pins both lane ids and spec hashes. Receipt `labs/data/wasm_conformance_t284_0g15f.json`; report `labs/reports/T284_CORE_0G15F_WASM_CONFORMANCE.md`. Existing lanes, defaults, and codec bytes are unchanged. |
| T285-CORE-HPDZ8 | Deduplicate kernel tables and validation | done | Python now has one `KERNEL_TABLE` in `mycelium/store/lane_spec.py` owning block, family, codec, base/residual bit ranges, high-recall flags, shared validation, canonical JSON, hashing, lane ids, and `lane_block()`; `receipt.py`, `lane_select.py`, and `cli.py` derive from it. Edge functions share one frozen table and validation/parser/hash helpers in `web/functions/api/lanes/_lane.js`, imported by `validate.js` and `receipts.js`; duplicate tables and hashing code are removed. Audit `experiments/lane_kernel_table_audit.py` found 0 mismatches across 282 valid specs/hashes and 290 lane ids, with 106 invalid specs and 92 invalid lane ids rejected identically in Python and edge JS. Existing lane ids, hashes, defaults, and snapshot formats are unchanged. Tests `tests/test_lane_kernel_tables.py`, `tests/lane_edge.test.mjs`; receipt `labs/data/lane_kernel_tables_t285_hpdz8.json`; report `labs/reports/T285_CORE_HPDZ8_LANE_TABLES.md`. |
| T286-CORE-75GS4 | Hard-query and high-recall speed regression checks | done | Added a deterministic near-tie set (16 clusters x 12 documents in 64D/128D, 64 queries, top-10 boundary gaps 4.0e-9-6.2e-9 squared L2) with Python, Node, and native parity. At 6+14 exact-order failures were 21 (`e8-hp`) / 27 (`e8-e8`) at 64D and 16 / 40 at 128D; at 6+16 both codecs had 0 failures and 0 missed queries. Added Python and native speed, memory, and snapshot-size regression checks for both codecs at 6+10/14/16 in 64D/128D: code widths stay 133/165/181 B and 134/166/182 B at 64D (262/326/358 B and 264/328/360 B at 128D), with exact raw code sections in `.npz`, MYCS3, and MYCS4 snapshots. `experiments/high_recall_perf.py`, `tests/test_high_recall_perf.py`; receipt `labs/data/hard_query_speed_t286_75gs4.json`; report `labs/reports/T286_CORE_75GS4_HARD_QUERY_SPEED.md`. Existing lanes, defaults, codecs, and snapshot formats are unchanged. |
| T287-CORE-E0Z1G | Faster native high-recall batch encode | done | Native high-recall batch encode was slower than pure Python because the PyO3 binding called scalar `E8HighCodec::encode` once per row, allocating fresh bit writers and scratch vectors every row, `BitWriter::write` looped bit by bit, and parity repair allocated and sorted a `Vec<usize>` for each E8 block. Added piecewise `BitWriter::write`/`BitReader::read`, single-pass stable tie-order parity repair, and a reusable batch scratch path used by `encode_batch`. All 12 T286 workload cases produce byte-identical codes (`codes_sha256` matches the T286 receipt) and native batch encode is 1.34x-1.86x faster than Python and 1.69x-2.75x faster than the old native path. Script `experiments/native_hp_encode_speed.py`; receipt `labs/data/native_hp_encode_speed_t287_e0z1g.json`; report `labs/reports/T287_CORE_E0Z1G_NATIVE_HP_ENCODE.md`. Existing lanes, defaults, codecs, and snapshot formats are unchanged. |
| T288-CORE-RGNC1 | Faster native high-recall batch decode | done | Native high-recall `decode_batch` decoded each code into a new `Vec<f64>`, copied every input `bytes` into `Vec<Vec<u8>>`, and copied all rows again through `PyArray2::from_vec2`. Added `E8HighCodec::decode_into`, allocated one contiguous NumPy matrix and filled rows in place, borrowed `PyBytes` without copying, and made `_validated_codes` one pass. All 12 T286 workload cases keep byte-identical decoded arrays (`shape`, `dtype`, C-contiguity, and `decoded_sha256` match Python and the T286 receipt). Alternating pinned median runs (six rounds) measured the native wrapper 1.01x-1.14x faster than staging (direct binding 1.02x-1.17x); the committed receipt shows 10 of 12 rows faster than staging (0.94x-1.39x, median 1.07x) and 3.57x-4.81x faster than Python, with the two receipt rows below 1.0x from shared-runner noise. Script `experiments/native_hp_decode_speed.py`; baseline `labs/data/native_hp_decode_baseline_t288_rgnc1.json`; receipt `labs/data/native_hp_decode_speed_t288_rgnc1.json`; report `labs/reports/T288_CORE_RGNC1_NATIVE_HP_DECODE.md`. Existing lanes, defaults, codecs, snapshot formats, and decoded values are unchanged. |
| T277-SQL-BNCFT | Primary-key `IN` lists and literal-heavy parsing | done | `_primary_key_rows()` now accepts `key IN (<list>)` and reads the named storage keys with one `get_many()`, deduplicated and in key order; a list over `MAX_IN_KEY_VALUES` (10,000), a `NULL` candidate, or a non-constant value falls back to the exact scan, and `UPDATE`/`DELETE` share the path. A constant `IN` list is folded once per statement into a `frozenset` lookup; mixed types, row-dependent candidates, and adapters that fold text (`SqlAdapter.plain_compare`, False for MySQL) keep the per-candidate comparison. `Parser._bare_literal()` reads a literal followed by `,` or `)` without the precedence ladder, and `_ast_is_immutable()` walks a stack with a per-type field cache. 12,000-row table, SQLite: `WHERE id IN (1,000 keys)` 41,993 -> 5.863 ms (7,163x); bulk 12k-row `INSERT` 860.653 -> 694.007 ms; parse only 473.968 -> 336.662 ms; 1,000 single-row inserts 1,380.206 -> 1,316.546 ms. Tests `tests/test_sql_in_list.py` (31); bench `experiments/sql_bulk_insert.py`; receipt `labs/data/sql_bulk_insert_t277.json`; report `labs/reports/T277_SQL_IN_LIST.md`. |
| T248 | Durability failure matrix | done | 23 scenarios, 0 failed; snapshot/backup `ENOSPC` at `fsync`, read-only media, shard manifest commit failure, reader/writer lock order, and failed-backup restore; `experiments/reliability.py`, `labs/data/t248_reliability.json`, `labs/reports/T248_DURABILITY.md` |
| S7a | Site runbook and pilot plan | done | `docs/SITE.md`: host profiles, install/init/serve/backup runbook, offline/restart/replica/backup pilot checks, and `mycelium-site-pilot@1` receipt shape; no durable-host run yet |
| T247-SITE | Local site/operations pre-pilot | done | `experiments/site_pilot.py` + `tests/test_site_pilot.py`; 100k x 128D flat, 255 QPS at p99 6.73 ms, 8 acknowledged writes survived `SIGKILL`, 10 s socket-blocked interval, read-only HTTP replica, 18.72 MB backup restored 100,219 records; receipt `labs/data/site_pilot_pre_t247.json`; report `labs/reports/T247_SITE_PREPILOT.md`; durable-host S7 remains open |
| S7 | Site/operations runtime pilot | todo | `labs/PRD_RUNTIMES.md`; depends on S3/S4/S5; runbook `docs/SITE.md`; local pre-pilot T247 passed; needs a durable host, 10-minute host-firewall outage, and a read-only replica from an immutable snapshot |
| T303-DOCS-CWBXW | Tenth docs and remaining site pages accuracy pass | done | Checked the remaining site pages against code, tests, and receipts. Release wording on Home, Install, Developer, and Releases separates the local version from published registry versions; Releases explains that `behind` means the registry serves an older version than the checkout. Bench states the page does not upload benchmark results in the background and ties the 512 MiB estimate to the 355 MiB 1M tier at 32D, matching `docs/BENCHMARK.md`. Agent scopes the one-writer lock to the Python DB and states that `--json` errors go to stdout in Python and stderr in Node. Community lists all four manifest sources. D4Store scopes early timings to Python/numpy and labels the packed E8 real LSA run (11,114 vectors, 200 queries in `labs/data/packed_e8_report.json`). `/releases` route metadata says published versions; the content pack guards the replaced false claims. Checks: `scripts/check_docs.py` (323 files, 0 missing, 0 drift), `scripts/task_ids.py check` (199 rows, max T303), `npm run build` (27/27 routes, 0 poststruct warnings), `npm run doctor` (40 gates, 1 skipped, 0 fail), `npm run lint:packs` (1 pack), `npm run content` (33 gates, 8 skipped). Soak check: 35,186.7 s cumulative, 1,175,540 cycles, 0 errors, peak RSS 109.3 MB. |
| T291-DOCS-D8DR8 | Ninth docs accuracy, coverage, and clarity pass | done | Corrected Node codec write support to all six registered codecs in `README.md`, `docs/API.md`, `docs/CLI.md`, `docs/LANES.md`, `docs/FORMAT.md`, `docs/NATIVE.md`, `docs/BATCHES.md`, `docs/UPDATES.md`, `docs/PREFIX_DELETE.md`, and `integrations/vant/README.md` (checked with Node create/save/load for all six). Added the high-recall `init --codec` options and `--residual-bits` to `docs/CLI.md`, documented `lane-recommend --high-recall/--near-exact`, added the high-recall `compact_codec` values and `select_lane()` to `docs/API.md`, added the high-recall codec ids to the `MYCS3` manifest field in `docs/FORMAT.md`, refreshed the open SQL work list in `docs/SQL.md`, linked high-recall lanes, site security, task IDs, and subagents from `docs/index.md`, updated the AGENTS current notes, and resumed the local soak in `.soak-24h/`. Site copy pass: Node read/write wording is consistent on Home, Hobbyist, Developer, and Install (all six codecs); opt-in high-recall lanes are covered on Home, Lanes, Lab, and route meta; the Lab evaluation count covers the high-recall set; the Lanes real-corpus note is labeled historical; the content pack guards the replaced read-only wording. Rebased onto `4417403` before push. Checks: `scripts/check_docs.py` (314 files, 0 missing, 0 drift), `scripts/task_ids.py check` (193 rows, max T294), `npm run build` (27 routes, poststruct 28 pages, 0 warnings), `npm run doctor` (40 gates, 1 skipped, 0 fail), `npm run lint:packs` (1 pack), `npm run content`. |
| T310-DOCS-QTW0X | Live docs lanes frame schema and generator | done | F1 from `labs/PRD_LIVE_DOCS.md`: `scripts/live_frame.py` builds `web/public/data/live-frame.json` from `labs/data/lane_default.json` and `labs/data/lane_real_report.json` with `--check`; generated frame has 1 stable and 21 frontier rows with receipt hashes; tests `tests/test_live_frame.py` (12 passed). Receipts and historical reports untouched. |
| T311-DOCS-327JK | Live docs F2 web pre-island frame | done | F2 from `labs/PRD_LIVE_DOCS.md`: `scripts/live_frame.py --check` now runs in the root `prebuild` and the web and Python CI jobs. `web/src/components/LiveFrame.jsx` renders the `lanes` frame and fetches `/data/live-frame.json`; `web/src/AppIslands.jsx` registers it as `live-frame`; `/lanes` renders the committed frame as static fallback in `<pre-island>` and keeps the existing receipt links. Checks: `npm run build` (27/27 routes, 0 warnings), `npm run content` (33 gates, 8 skipped), `npm run doctor` (40 gates, 1 skipped, 0 fail), `tests/test_live_frame.py` + `tests/test_web_contract.py` + `tests/test_web_marketing.py` (31 passed), `scripts/check_docs.py` (329 files, 0 drift), `scripts/task_ids.py check` (206 rows, max T311). Browser check: the island shows 22 rows, the stable row first, the scope line, and source links; `/data/live-frame.json` returns 200. `eyes:check` not run locally. |
| T312-DOCS-66JHQ | Live docs F3 docs Jekyll frame include | done | F3 from `labs/PRD_LIVE_DOCS.md`: `scripts/live_frame.py` now writes and checks both `web/public/data/live-frame.json` and the Jekyll copy `docs/_data/live_frame.json`. `docs/_includes/live-frame.html` renders the `lanes` frame from `site.data.live_frame` with docs theme tokens, status chips, and source links; `docs/LANES.md` includes it on `/mycelium/lanes`. The docs deploy `sync-check` job and the root `docs` script run `scripts/live_frame.py --check`. Checks: `tests/test_live_frame.py` (17 passed, including the rendered docs include HTML test) + `tests/test_docs_links.py` + `tests/test_web_contract.py` + `tests/test_web_marketing.py` (36 passed), `npm run content` (33 gates, 8 skipped), `npm run sync:check`, `scripts/check_docs.py` (330 files, 0 missing, 0 drift), `scripts/task_ids.py check`. Jekyll build not run locally because Ruby is absent; the docs deploy workflow runs it in CI. |
| T313-DOCS-3NDKS | Live docs F4 root docs and labs marker blocks | done | F4 from `labs/PRD_LIVE_DOCS.md`: `scripts/live_frame.py` renders and checks Markdown marker blocks between two standalone `<!-- live-frame:lanes -->` markers in `README.md` and `labs/README.md`, with relative source and raw-frame links; malformed, one-sided, and unknown-frame markers fail closed. `labs/LAWS.md` stays pinned and has no markers. The README Measured holdout manual table now uses the generated block. Checks: `tests/test_live_frame.py` (21 passed, including the rendered docs include HTML test and marker drift/malformed tests) + `tests/test_docs_links.py` + `tests/test_web_contract.py` + `tests/test_web_marketing.py` (41 passed), `scripts/live_frame.py --check` (web frame, docs data copy, 2 marker files), `npm run content` (33 gates, 8 skipped), `scripts/check_docs.py` (330 files, 0 missing, 0 drift), `scripts/task_ids.py check` (208 rows, max T313), `git diff --check`. |
| T314-DOCS-09T2C | Live docs F5 stale-copy removal and guards | done | F5 from `labs/PRD_LIVE_DOCS.md`: removed the typed holdout table and `93 B per 64D E8 code` chip from `web/src/pages/Home.jsx` and the legacy home copy in `experiments/web_marketing.py`; both link the live lane frame and raw frame JSON. Added the removed phrases to `packs/public/mycelium-content/index.mjs` `STALE` and the `tests/test_web_marketing.py` stale list, added `docs/LANES.md` to the root/docs stale paths, and added a pytest guard for the home and legacy sources. Fresh-eyes cleanup: the marker walk prunes skipped dirs, the frame check uses one file helper, the dead sources guard is gone from the docs include, and duplicate frame tests are merged or dropped. PRD notes now say F1-F5 are done, F6 waits on the community codec PRD, and the docs target `docs/LANES.md` is recorded. Checks: `tests/test_live_frame.py` + `tests/test_web_marketing.py` + `tests/test_docs_links.py` (28 passed), `npm run build` (28 pages, poststruct PASS), `npm run content` (33 gates, 8 skipped), `npm run docs` (Ruby 3.4.2, Jekyll 4.4.1: build passed; `docs/_site/lanes.html` has 22 rows, scope, status chips, source and raw-frame links, no leftover Liquid), `npm run sync:check`, `npm run doctor` (40 gates, 1 skipped, 0 fail), `scripts/live_frame.py --check`, `scripts/check_docs.py` (330 files, 0 missing, 0 drift), `scripts/task_ids.py check` (209 rows, max T314), `git diff --check`. Follow-up: `web/src/pages/Lanes.jsx` scrolls `#live-frame` into view on client-side hash navigation, guarded in `tests/test_web_marketing.py`; browser check passed (Home link scrolls to the 22-row frame, raw frame link returns 200 `application/json`), with `npm run build`, `npm run content`, 28 pytest, `scripts/check_docs.py`, and `git diff --check` green. |
| T315-DOCS-HDF1Q | Live docs follow-up frames, provenance, and badge | done | Added `sql` (10 rows), `durability` (3 rows), `scale` (7 rows), and `releases` (4 rows) frames to `web/public/data/live-frame.json` (5 frames, 46 rows) with source hashes and row-level `task` fields where receipts name a task; `scripts/live_frame.py` validates tasks, optional notes/status, and regenerates both JSON copies, `web/public/data/live-frame-lanes.svg`, and the two Markdown marker blocks. `docs/_includes/live-frame.html` renders generic frames; `docs/index.md` shows sql, durability, scale, and releases; stale T305 timings removed from `docs/SQL.md` and `AGENTS.md` and added to stale guards. README links the badge; prebuild runs `generate_releases.py` before the frame check; docs-deploy paths include the new sources. Checks: 35 pytest passed (`tests/test_live_frame.py`, `tests/test_web_marketing.py`, `tests/test_docs_links.py`), `scripts/live_frame.py --check`, `npm run build` (28 pages, poststruct PASS), `npm run content` (33 gates, 8 skipped), `npm run sync:check`, `npm run docs` (Jekyll build passed; `docs/_site/index.html` has 4 new frames and `lanes.html` has lanes, no leftover Liquid), `scripts/check_docs.py` (330 files, 0 missing, 0 drift), `scripts/task_ids.py check` (211 rows, max T316), `git diff --check`. Fresh-eyes review: moved the repeated live-frame styles from the include to `docs/assets/site.css`, scoped SQL first-column wrapping to the `sql` frame so other frame labels stay on one line, and checked all four docs index frames in the browser at 416px and 1280px. |
| T316-DOCS-7ANNH | Community codec status PRD split from F6 | done | Added proposed `labs/PRD_CODEC_STATUS.md` with the status tree (`frontier` measured; `frontrunner`/`stable`/`deprecated` declared), `mycelium-lane-status@1` receipt shape, multiple frontrunner profiles, committed decision records plus a public promotion page outside GitHub, additive frame `promotion`/`task` fields, C1-C6 work breakdown, and open review questions for dhaupin/tresridge. Moved F6 to it from `PRD_LIVE_DOCS.md`; linked from `PRD_INDEX.md`, `labs/README.md`, and `README.md`. No receipts, defaults, or history changed. |
| T329-SITE-QYDRZ | Community roster, ballot, and vote flow | done | Linked `/community` from the site nav; opened roster collection while keeping the T42/T52 maintainer decision and `binding` true; added CLI roster-add from the decided state, roster-fixed open, ballot add, and tally close transitions; rebuilt `/community` with four seat cards, a nomination form that opens a prefilled GitHub issue, a ballot form for confirmed voters that opens a prefilled GitHub issue, and a votes and tally section; added pure flow validation helpers and tests. No voters or votes were invented; the roster is 0 of 4 and ballots are closed. The hero and binding note follow the snapshot stage, and the 14 changed visual baselines were refreshed; the hardening pass refreshed the 4 `/community` slots again (`eyes:check` 24/24). Hardening: the packet validator enforces roster-role match, roster recusal, tally counts against votes, and sign-off shape; collection writes validate a copy first; `maintainer-decide` refuses open ballots, recorded ballots, or a full roster; `signoff` and `community-decide` close the community tally path; `/community` steps and validation treat inconsistent stages as not current, refuse overlong links, and enforce recused seats. Follow-up: the pin test added in `cce75d06` keeps the form role and ballot IDs matched to the packet; Node 23 passed and focused Python 75 passed; PR #225 merged into `staging` at `45cf6fc3` (`7b82d776`). Report: `labs/reports/T329_SITE_QYDRZ_COMMUNITY_FLOW.md`. |
| T333-DOCS-PXA48 | Community publish path, maintainer commands, and merged-tree accuracy | done | `docs/COMMUNITY.md` and `docs/VOTES.md` name the exact `roster-add`/`ballot-add` commands and flags, the hand-PR fields (`roster_status`, `vote_count`), the first-person nomination confirmations, and the rule that an issue or unmerged PR is not a record; both add the mandatory `python -m experiments.community_store` rebuild after any recorded change and the files to commit. The T52 four-seat vote wording now says this packet opens when four real seats are filled. `lane_vote_collect --help` lists `maintainer-decide` and the snapshot step. The T329 report records the pin test (`cce75d06`, Node 23 passed) and PR #225 merge (`45cf6fc3`, tree `7b82d776`); T332 corrects the T329-SITE eyes note; `AGENTS.md` and `labs/README.md` state the merged flow. Checks after rebase onto `8f087c32`: `scripts/check_docs.py` (396 files, 0 missing, 0 drift), `scripts/task_ids.py check` (235 rows, max T336), focused pytest 75 passed, Node 23 passed, `git diff --check`. |
| T337-DOCS-69K9G | Codec and lane submission intake, web and docs | done | `/lanes` and `/community` show both intake paths: a registered-codec lane result through `experiments.lane_worker` and `experiments.lane_submit`, and a new codec, kernel, transform, or fit through a data-only `mycelium-algo-submission@1` proposal. `experiments/algo_arena.py --check-submission PATH` validates the proposal shape without running corpora and reports whether `codec_id` is registered in-process; an unregistered id passes the shape check with a clear note. Added `labs/data/algo_submission_example.json` and its site copy, `.github/ISSUE_TEMPLATE/codec_proposal.md`, the submission track and pull request checklist in `docs/CODECS.md`, the two-schema comparison and concrete steps in `docs/ALGORITHMS.md`, pointers in `docs/LANES.md`, `docs/index.md`, `labs/LANE_DEFAULT.md`, and a Developer link. Tests `tests/test_algo_arena.py` and `tests/test_web_marketing.py`. Checks: focused pytest 80 passed, Node 23 passed, `npm run build` 27/27 pages with HEAD and SHIPPED PASS, `npm run doctor` 50 gates 0 fail, `npm run content` 40 gates 0 fail, `scripts/check_docs.py` (398 files, 0 missing, 0 drift), `scripts/task_ids.py check` (236 rows, max T337), `git diff --check`. Report `labs/reports/T337_DOCS_69K9G_CODEC_SUBMISSION.md`. |
| T338-DOCS-QDCWA | Codec and lane contributor path | done | Fresh-eyes pass on the contributor path. Added the canonical guide `docs/CODEC_PROPOSALS.md` (permalink `codec-proposals`): one question picks Track A (fixed-corpus lane result on a registered codec, `lane_worker` + `lane_submit`, `/tmp` output, no code execution) or Track B (data-only codec proposal, `algo_arena --check-submission`, issue, optional reviewed code with golden fixtures and Node parity). Added `.github/ISSUE_TEMPLATE/lane_result.md`; linked the guide and both templates from `AGENTS.md`, `HUMANS.md`, `CONTRIBUTING.md`, `README.md`, `labs/PRD_INDEX.md`, `labs/CODEC_SEARCH.md`, `labs/USER_FLOWS.md`, `labs/LANE_DEFAULT.md`, `docs/CODECS.md`, `docs/ALGORITHMS.md`, `docs/LANES.md`, `docs/PROMOTION.md`, `docs/COMMUNITY.md`, `docs/index.md`, `docs/_data/nav.yml`, `docs/SUBAGENTS.md`, `.agents/agents/mycelium-lane-scout.md`, `.github/ISSUE_TEMPLATE/codec_proposal.md`, and the legacy leaderboard section in `experiments/build_web.py`. `/lanes`, `/community`, and `/developer` now link the guide and templates and use `/tmp` worker commands. Outside contributors are told not to invent a task key; state `Task ID: none (external proposal)` and a maintainer assigns one. Fixed stale claims: coreforge pin 1.9.0 to 1.10.4 in `AGENTS.md`, `HUMANS.md`, `README.md`; replaced the old release-run status block in `HUMANS.md` with current status; `labs/CODEC_SEARCH.md` now names the arena and intake. Rebuilt the committed community snapshot after `docs/PROMOTION.md` changed (`python -m experiments.community_store`, 26 records, roster still 0/4, no ballots). Link fixes after review: the legacy leaderboard docs link uses the docs base URL `https://docs.creadev.org/mycelium/codec-proposals`, and the codec proposal template links the lane result template by full repo path `https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md`; tests pin both. GitHub template frontmatter and bodies checked locally (chooser needs sign-in and reads `main`, so new entries appear after promotion). Docs built locally with Ruby 3.2.3 and Jekyll 4.4.1: `codec-proposals.html`, 89 local links resolved. Tests: new `tests/test_codec_contribution_docs.py`, extended `tests/test_web_marketing.py` and `tests/test_algo_arena.py`. Checks: focused pytest 86 passed; Node 23 passed; `npm run build` 27/27 pages with HEAD PASS and SHIPPED PASS; `npm run doctor` 50 gates 0 fail; `npm run content` 40 gates 0 fail; `scripts/check_docs.py` 401 files 0 missing and 0 drift; `scripts/task_ids.py check` 237 rows max T338; `git diff --check` clean; CLI examples verified (`lane_worker` reproduced 101 B / MSE 0.00002096 for `e8.v1.d64.b8.q7.r5`, `lane_submit` valid true; new `e8-hp.v1.d64.b8.q6.r10` measured 133 B; `algo_arena --profile quick --corpora synthetic` on the example 42 ok / 0 error). Report `labs/reports/T338_DOCS_QDCWA_CODEC_CONTRIBUTOR_PATH.md`. |

## T5 - Real embeddings benchmark

Acceptance criteria:

- Load a real corpus and build dense embeddings without synthetic generators.
  First target: 20 Newsgroups, TF-IDF (20k features), TruncatedSVD to 64D.
- Report the 4D index on a PCA-4 projection (recall@10, candidates, latency).
- Report D4-PQ on 64D (recall@10, candidates, reconstruction MSE, compression).
- Hold out queries from the same distribution; record seed and parameters.
- Save `labs/data/d4_real_report.json` and add a site section.

Fallback if the download fails: `sklearn.datasets.load_digits` (64D) and
`fetch_olivetti_faces` (4096D), both real data. Say which one was used.

## T6 - Packed fixed-width codes

Acceptance criteria:

- `PackedD4Codec`: fit per-block center and scale, encode 4 coordinates at
  `bits` bits each, fixed bytes per vector, exact decode.
- Handle clipping and parity after clipping (keep the point in D4).
- Report bytes/vector and compression versus float32 and versus the
  variable-length integer keys.
- `PackedD4PQIndex` uses the codec, stores packed codes, and searches with ADC
  over decoded vectors plus exact rerank.
- Tests: pack/unpack, clipping, parity, round-trip error, compression ratio,
  and exact search with full candidates.

## T8 - E8 vs D4 for 8D product quantization

Acceptance criteria:

- Exact E8 decoder (D8 plus half-coset), batch quantizer, bijective point key.
- `E8ProductQuantizer` with 8D blocks and affine per-block center/scale.
- `E8PQIndex`: flat ADC plus exact rerank, same interface as `D4PQIndex`.
- Compare at the same cell scale and at matched density (E8 scale `2**(1/8)`).
- Report MSE, code bits (key and raw-coordinate metrics), and recall@10.
- Tests: lattice validity, brute-force nearest check, key round-trip, G,
  round-trip MSE, exact search with full candidates.

Results: G 0.0716 vs 0.0765 (6.4% lower). Synthetic 64D: MSE 6.44 vs 9.79
(-34%), recall@10 99.1% vs 96.8% at 300 candidates. Real LSA: MSE 0.066 vs
0.097, but recall at 300 is 97.1% for both. Code size needs a packed E8 codec.

## T9 - KV API and persistence

Acceptance criteria:

- `MyceliumKV`: `put`/`get`/`delete`/`nearest`/`put_many`, string keys,
  vectors plus JSON-serializable payloads.
- Backends: flat, D4, D4-PQ, E8-PQ, IVF, E8-IVF; deletes/updates rebuild
  lazily.
- Snapshot: one compressed `.npz` with float32 vectors and a JSON manifest;
  `save`/`load`/`auto_flush`.
- Benchmark: build, get, nearest, recall, snapshot size, load, cold query.
- Tests: CRUD, updates, exact flat search, ANN recall, persistence round-trip,
  auto-flush, validation.

Results: `get` ~0.5 us; flat 1.21 ms (100%), D4-PQ 1.37 ms (96.8%), E8-PQ
1.41 ms (99.1%), IVF/E8-IVF 0.27 ms (99.7%). Snapshot 2.27 MB, save ~110 ms,
load ~20 ms; first ANN query after load 1.3-1.8 s.

## T12 - Persist the ANN index and packed E8 codes

Acceptance criteria:

- Persist PQ centers/scales, IVF centroids, codes, and labels in the KV
  snapshot; restore them without refitting or re-encoding.
- Keep stale snapshots correct: if the index was never built, load rebuilds.
- Add a fixed-width packed E8 codec and compare with packed D4 at matched bytes.
- Tests: packed layout, round-trip, MSE versus D4, full-candidate rerank,
  warm-snapshot restore, stale-snapshot rebuild.

Results: warm snapshots cut the first query after load from 1.3-1.8 s to
4-6 ms, for a 10-20% size increase (2.27 -> 2.49-2.73 MB for 10k x 64D) and
0.23-0.59 s load. Packed E8 at 6 bits is 49 bytes versus D4's 48 and lowers MSE
30% on synthetic 64D (0.0417 vs 0.0599) and 21% on real LSA (0.0019 vs 0.0024);
at 8 bits it is 65 versus 64 bytes and 31% lower MSE. Naive packing of doubled
coordinates loses to D4; sharing one parity bit per 8D block is what makes E8
win. Not done: a code-only snapshot that drops exact vectors.

## T13 - WAL and incremental persistence

Acceptance criteria:

- Append put/put_many/delete records before mutating memory.
- Replay the log on load; stop at a truncated final line.
- Truncate the log only after a durable snapshot replace.
- Tests: unflushed replay, batch replay, truncated tail, compaction, disabled
  log, and WAL replay invalidating a warm index.

Results: 5,000 32D puts cost 77 us/put without fsync and 1.26 ms with fsync
(versus 8 us in memory), produce a 3.4 MB log, and replay in 88 ms. Flush
compacts to a 0.61 MB snapshot and truncates the log to zero. A truncated tail
loses only the incomplete record. Not done: a binary log format and group
commit; JSON lines are simple and inspectable but 3.4 MB is larger than needed.

## T14 - Code-only snapshot

Acceptance criteria:

- Snapshot below 1 MB for 10k x 64D at 6 bits.
- Recall@10 within 1 point of the exact-vector snapshot.
- A clear note on the accuracy and cold-start trade.

Design: a 6-bit E8 base plus a 5-bit packed residual per coordinate, with a
per-vector residual scale. The code is 93 bytes per 64D vector (0.953 MB
snapshot for 10k), MSE 8.3e-05, and code-only recall 99.0% on clustered 64D.

Results (10k x 64D, 200 queries):

| mode | MB | B/vec | recall@10 | first query | save |
| --- | --- | --- | --- | --- | --- |
| exact flat | 2.378 | 237.8 | 100.0% | 5.2 ms | 0.11 s |
| exact E8-PQ | 2.759 | 275.9 | 99.1% | 4.1 ms | 0.23 s |
| compact flat, 6+5 | 0.953 | 95.3 | 99.0% | 5.8 ms | 4.98 s |
| compact E8-PQ, 6+5 | 0.953 | 95.3 | 98.1% | 1345 ms | 4.98 s |
| compact flat, 6+4 | 0.863 | 86.3 | 98.8% | 6.4 ms | 4.95 s |

Compact flat is the sweet spot: 2.5x smaller than exact flat, recall 1.0
point lower, and the same first-query latency. Compact E8-PQ is cold because
compact snapshots skip index state. Per-vector residual scales improved 4-bit
too: 0.863 MB at 98.8%, only 0.2 points below 5-bit, but 5 bits stays the
default for the 1-point target. Saving 10k takes ~5 s because encoding is
per-vector; T15 makes it incremental, and compact mode disables auto-flush when
a path is set.

## T15 - Incremental compact persistence

Acceptance criteria:

- A 1k-put batch on a 9k store encodes only 1k vectors.
- Crash replay restores the codes without a full re-encode.
- The snapshot stays below 1 MB.

Design: keep the fitted base codec and one code per vector. After the first
compact save, `put`/`put_many` encode once, append `put_code` /
`put_many_code` records to the WAL, and `flush` encodes only missing codes.
`wal_limit_bytes` compacts when the log grows. The residual scale is per-vector,
so new vectors do not depend on the original fit.

Results (9k initial + 1k new = 10k x 64D):

| operation | time |
| --- | --- |
| initial 9k save | 4.58 s |
| full 10k save | 4.95 s |
| 1k incremental put | 0.51 s |
| incremental flush | 35 ms |
| crash replay (1k codes) | 0.54 s |

The batch encoded 1,000 vectors on put and 0 on flush; existing codes were
reused. WAL 0.165 MB, snapshot 0.953 MB, recall 99.4% after incremental load
and after crash replay. Speedup 9.2x versus a full save. Not done: refitting
the base after drift; a `recompact()` operation would rebuild all codes.

## T16 - Binary WAL and group commit

Acceptance criteria:

- 5k 64D compact code WAL below 1 MB.
- Framing parse/replay under 100 ms.
- A batch fsync cheaper than per-record fsync.

Design: magic `MYCW1\n`, uint32 length-prefixed frames, one frame per
`put_many` batch, one write and one fsync per append call. Legacy JSON WALs are
detected, read, and appended in JSON until the next flush.

Results (5k vectors):

| metric | value |
| --- | --- |
| 32D raw WAL | 0.749 MB (was 3.4 MB JSON) |
| 32D replay | 43 ms (was 88 ms) |
| 32D parse only | 18.6 ms |
| 64D compact code WAL | 0.549 MB |
| 64D code parse | 15.6 ms |
| 64D code load (decode) | 277 ms |
| 5k batch, one fsync | 62-64 ms |
| 5k individual fsync | ~6.6 s |

Per-put framing costs ~98 us; batch `put_many` is 12.5 us/vector. Codec decode,
not framing, dominates compact replay. 98 tests pass.

## T17 - Vant sidecar prototype

Acceptance criteria:

- A Python HTTP sidecar with `/health`, `/index`, `/search`.
- A Vant connector/adapter that indexes brain chunks and searches them.
- An end-to-end demo over the cloned Vant corpus.
- A documented sidecar contract for `/srv`, `/connectors`, `/adapters`.

Design: keep Vant's brain/git files as the source of truth and attach Mycelium
through Vant's existing `VectorStorage({ connector })` boundary. The sidecar is
stdlib HTTP in the Synmergia `/srv/<bridge>` shape; the connector is async and
refuses Vant's sync surfaces rather than silently using local memory.

Results (Vant `docs/`, 120 Markdown files, 918 chunks, 384D hash embeddings):

| metric | value |
| --- | --- |
| batch index (connector `addBulk`) | 287 ms |
| per-document Vant `addBulk` | 19.9 s |
| compact snapshot | 0.746 MB |
| exact-chunk self-hit | true |
| average search | 26.6 ms |
| first / warm search | 43 ms / 3 ms |
| sidecar tests | 6 pass |

The adapter chunks Markdown, the connector embeds via Vant's `HashEmbedder`, and
the sidecar stores `{text, metadata}` payloads. The batch path is 69x faster than
Vant's per-document loop. The hash embedder is lexical, so relevance is modest;
the geometry query ("icosahedral geometry addressing") does return
`memory/geometry.md` first. The Python-free reader landed in T18.

## T18 - Portable JS snapshot

Acceptance criteria:

- Node loads the 918-chunk Vant index without a Python process.
- The exact-chunk self-hit still passes.
- Load under 100 ms.

Format: `MYCS1`, a manifest JSON (codec parameters, fitted base center/scale,
keys, payloads) and a raw code blob. `mycelium.portable` writes it from a compact
`.npz`; `lib/mycelium-snapshot.js` decodes the E8 base plus residual in Node and
searches over the decoded matrix. The read-only connector plugs into Vant's
`VectorStorage` and refuses writes.

Results (918 chunks, 384D):

| metric | value |
| --- | --- |
| portable file | 1.315 MB |
| manifest / codes | 0.821 MB / 0.494 MB |
| Node load | 16.8 ms |
| exact-chunk self-hit | true |
| average search | 0.4 ms |
| search range | 0-1 ms |

The export is a one-time Python step; reads and searches are Python-free.
Manifest payload text is 62% of the file, so T19 targets compression.

## T19 - Compressed portable snapshot

Acceptance criteria:

- File under 0.8 MB.
- Node load under 50 ms.
- Exact-chunk self-hit stays true.

Design: `MYCS2` zlib-compresses the JSON manifest (payload text dominates) and
keeps the code blob raw for random access. `MYCS1` remains readable. The Node
reader uses synchronous file I/O to avoid waiting behind Vant's startup work,
and a direct two-byte bit reader cuts decode time.

Results (918 chunks, 384D):

| metric | value |
| --- | --- |
| portable file | 0.747 MB (was 1.315 MB) |
| compressed manifest | 0.253 MB (raw 0.821 MB) |
| raw codes | 0.494 MB |
| Node load | 21.5 ms |
| exact-chunk self-hit | true |
| average search | 0.8 ms |
| search range | 0-1 ms |

The file is 43% smaller. The code blob is the floor at 0.494 MB; the manifest
compressed by 69%. `MYCS1` still loads. Next is a Node encoder so writes stop
needing Python.

## T20 - Writable JS snapshot

Acceptance criteria:

- Node adds a vector without Python.
- Node writes a valid `MYCS2` file.
- Reloading returns the added vector on an exact self-hit.

Design: port `nearest_e8` (D8 plus half-coset), the parity fix, base packing,
residual quantization, and per-vector float32 scale to JS. `MyceliumSnapshot`
appends codes/payloads and writes a zlib manifest plus raw codes. The Vant
connector gains `write: true`; writes go through `VectorStorage.addAsync`.

Results (918 -> 919 vectors, 384D):

| metric | value |
| --- | --- |
| add (embed + encode + save) | 58 ms |
| save | 30.5 ms |
| live self-hit | true |
| reload load | 14 ms |
| reload self-hit | true |
| file | 0.748 MB |
| encoder | Node, no Python |

Python still reads the Node-written manifest. The next gap is batch writes:
`addBulk` currently saves once per document.

## T21 - Batch Node writes

Acceptance criteria:

- 100 vectors in one save.
- All 100 self-hit after reload.
- Save under 100 ms.

`MyceliumSnapshot.addMany` encodes everything first, allocates codes/matrices
once, and appends payloads in one pass. The connector's `addBulk` embeds in
parallel and calls `save` once. Vant's `VectorStorage.addBulk` did not delegate
to connectors, so `patches/0001-addbulk-connector.patch` adds that capability
and is reported upstream in https://github.com/dhaupin/vant/issues/708.

Results (918 -> 1018 vectors, 384D):

| metric | value |
| --- | --- |
| batch | 100 vectors |
| surface | `VectorStorage.addBulk` (patched Vant) |
| batch time | 75 ms |
| save | 32.4 ms |
| per vector | 0.75 ms |
| reload load | 16.6 ms |
| self-hits | 100 / 100 |
| file | 0.803 MB |

One save covers the whole batch. The Vant patch is the difference between
N connector round-trips (or N saves) and one.

## T22 - Node delete/tombstone

Acceptance criteria:

- Delete a vector.
- Count drops.
- Search no longer returns it.
- Remaining self-hits stay true.

`MyceliumSnapshot.delete`/`deleteMany` build a keep-list, then rewrite the code
blob, matrix, norms, keys, and payloads without the removed rows. The writable
connector exposes sync `delete` (for Vant's `VectorStorage.delete`), plus
`deleteAsync` and `deleteBulk`.

Results (918 -> 917 vectors, 384D):

| metric | value |
| --- | --- |
| deleted id | `advanced/audit.md#1` |
| delete including save | 55 ms |
| save | 29.9 ms |
| reload load | 20.8 ms |
| deleted still present | false |
| deleted query top | `advanced/audit.md#0` (sibling chunk) |
| remaining self-hits | 50 / 50 |
| file | 0.747 MB |

The deleted ID is gone from keys and search results; the nearest remaining
sibling still answers. Next is batch deletion.

## T23 - Batch Node deletes

Acceptance criteria:

- Remove 100 IDs in one rebuild/save.
- Count drops by 100.
- Deleted IDs are absent and not searchable.
- Remaining self-hits stay true.
- Save under 100 ms.

`MyceliumSnapshot.deleteMany` already keeps a keep-list and rebuilds once. The
connector's `deleteBulk` adds a single save around it; Vant has no batch-delete
surface, so the demo calls the connector directly.

Results (918 -> 818 vectors, 384D):

| metric | value |
| --- | --- |
| batch | 100 IDs |
| surface | `connector.deleteBulk` |
| batch time | 30 ms |
| save | 27.5 ms |
| per ID | 0.3 ms |
| reload load | 15.1 ms |
| removed | 100 |
| still present | 0 |
| deleted IDs in top-5 | 0 |
| remaining self-hits | 50 / 50 |
| file | 0.664 MB |

One rebuild and one save removed all 100. The file shrank because the codes and
payloads are physically gone.

## T24 - Durable snapshot saves

Acceptance criteria:

- Save/reload works.
- A truncated or bit-flipped snapshot is rejected.
- The save overhead is measured.

`MYCS3` appends a SHA-256 over the manifest-length prefix, compressed manifest,
codes-length prefix, and raw codes. Save writes to a temp file, fsyncs it,
renames it, then fsyncs the directory. `MYCS1`/`MYCS2` remain readable. Python
export uses the same checksum and atomic write.

Results (918 vectors, 384D, source `MYCS2` -> target `MYCS3`):

| metric | value |
| --- | --- |
| save with fsync | 38.6 ms |
| save without fsync | 31.9 ms |
| fsync overhead | 6.7 ms |
| reload load | 12.4 ms |
| truncated snapshot | rejected |
| bit-flipped snapshot | rejected |
| file | 0.747 MB |
| checksum | SHA-256 |

Python reads the Node-written `MYCS3`; Node reads the Python-written `MYCS3`.
A one-byte truncation fails with "truncated"; a one-byte code flip fails with
"checksum mismatch".

## T25 - Vertical-slice DB

Acceptance criteria:

- Open, batch put, exact get, and vector search.
- Delete and make unsaved changes.
- Reopen with WAL replay.
- Flush, export `MYCS3`, and read it in Node.
- Exact get matches; the query self-hits; replay restores the count.

Added `mycelium/db.py` (`MyceliumDB`) over `MyceliumKV`, plus
`experiments/vertical_slice.py` and `tests/test_db.py`.

Results (64D, 500 initial vectors):

| metric | value |
| --- | --- |
| batch put 500 | 14.6 ms |
| single put | 2.02 ms (WAL fsync) |
| get | 0.004 ms |
| search | 0.557 ms |
| delete | 1.37 ms each |
| initial flush | 253 ms |
| reopen + replay | 30.0 ms |
| WAL before reopen | 3.2 KB |
| count after replay | 515 |
| replay flush | 5.8 ms |
| export | 37.6 ms |
| portable file | 0.051 MB |
| Node load | 8 ms |
| Node search | 2 ms |
| Node top-1 | `doc-500` |

The WAL replayed 25 adds and 10 deletes; the deleted key raised `KeyError`; the
search self-hit; Python and Node both read 515 vectors. `get` is exact before
flush; after compact save it returns the quantized vector.

## T26 - Codec/lane registry

Acceptance criteria:

- Create two DBs in different lanes.
- Export both and read both by lane.
- Keep E8 as the default.

Added `mycelium/store/codecs.py` with `packed-residual-e8` and `packed-d4`.
`MyceliumKV` accepts `compact_codec`; `MYCS3` manifests now carry `codec` plus
codec parameters. Node dispatches E8 and D4 decoders, rejects unknown codecs,
and refuses to write non-E8 lanes.

Results (64D, 256 vectors):

| lane | code bytes | file | build + export | Node load | Node search | top |
| --- | --- | --- | --- | --- | --- | --- |
| E8 residual | 93 | 0.026 MB | 180.4 ms | 9 ms | 2 ms | `lane-000` |
| D4 | 48 | 0.015 MB | 85.5 ms | 2 ms | 0 ms | `lane-000` |

Both Python and Node returned `lane-000`; unknown codec construction was
rejected. E8 remains the default. D4 halves the code size and is faster, but E8
keeps the lower-error default.

## T27 - Incremental snapshot persistence

Acceptance criteria:

- Append 100 vectors without a full rewrite.
- Reload and see the count.
- Measure the write saving.
- Keep the full-snapshot fallback.

Added a Node `MYCD1` delta journal beside the base snapshot. `append()` writes
raw float32 vectors plus payloads, fsyncs, and updates memory; `load()`
auto-applies the delta; `save()` still writes the full `MYCS3` and removes the
delta.

Results (918 -> 1018 vectors, 384D):

| metric | value |
| --- | --- |
| append 100 | 30.3 ms |
| delta file | 0.160 MB |
| reload count | 1018 |
| reload with delta | 35.9 ms |
| self-hits | 100 / 100 |
| full save (compaction) | 40.1 ms |
| compacted file | 0.802 MB |
| compacted reload | 18.0 ms |

The delta write is 5x smaller than the full snapshot and about 24% faster than
the full save in this run. Full save removes the delta and remains the fallback.

The demo also exposed and fixed a Node E8 decoder bug: residual bits started at
0 instead of `base_nbytes * 8`, so residuals were garbage. With the offset fixed,
the delta self-hit rate is 100/100.

## T28 - Delta integrity and compaction policy

Acceptance criteria:

- Corrupt a delta byte and get a clear error.
- Append past the threshold and observe a full compaction.
- Keep manual `save()` working.

`MYCD2` introduced a CRC32 per record; T29 carries it into `MYCD3`. Legacy
`MYCD1` journals still load, but appending to one is refused until `save()`
compacts it. Auto-compaction defaults to 256
records or 1 MB; `append()` accepts `compact_records`, `compact_bytes`, and
`auto_compact`.

Results (918 base, 384D):

| metric | value |
| --- | --- |
| 40 appends | 18.0 ms |
| delta | 0.064 MB |
| corrupt byte | rejected: checksum mismatch |
| truncated delta | rejected: truncated |
| auto-compaction | 80 records, 42.7 ms |
| count after auto | 998 |
| manual save | 38.8 ms, 1008 vectors |

`MYCD3` carries the CRC32 plus the T29 op byte; the manual full save still
compacts and removes the delta. Auto-compaction triggers when the record or byte
threshold is crossed.

## T29 - Delta delete tombstones

Acceptance criteria:

- Append then delete in the delta.
- Reload with the ID absent.
- Measure the delete write.
- Keep the full-save fallback.

`MYCD3` adds an operation byte: `1` put, `2` tombstone. `deleteBulk(file, ids)`
writes tombstones, removes in memory, and shares auto-compaction. Legacy
`MYCD2`/`MYCD1` journals load, but must be compacted before further appends.

Results (918 base, 384D):

| metric | value |
| --- | --- |
| append 40 | 17.2 ms |
| delete 20 | 5.3 ms |
| delta records | 60 (20 tombstones) |
| delta file | 0.065 MB |
| reload count | 938 |
| reload time | 21.7 ms |
| deleted absent | true |
| deleted search hits | 0 |
| survivor self-hits | 20 / 20 |
| auto-compaction | 70 records, 38.1 ms |
| count after auto | 928 |
| manual save | 37.3 ms |
| final count | 933 |

## T30 - Batched tombstone replay

Acceptance criteria:

- Replay 100 tombstones.
- Get the same final keys.
- Measure the load saving.
- Keep the full-save fallback.

`_applyDelta()` computes the last tombstone per ID, keeps base rows with no
later tombstone, keeps put rows after their last tombstone, and materializes the
final codes, matrix, norms, keys, and payloads in one allocation.

Results (918 base, 384D):

| metric | value |
| --- | --- |
| records | 200 (100 puts, 100 tombstones) |
| delta | 0.163 MB |
| count | 918 |
| same keys as sequential | true |
| batched load | 26.3 ms |
| sequential total | 145.6 ms |
| speedup | 5.5x |
| manual save | 38.6 ms |
| final count | 918 |

The batch path preserves put/delete order and leaves the manual full-save path
unchanged.

## T31 - Python delta replay

Acceptance criteria:

- Load a Node snapshot with a mixed delta in Python.
- Match keys/count.
- Keep full-save compaction.

Added `mycelium/store/delta.py`, `mycelium/portable_reader.py`,
`MyceliumKV.from_portable()`, and `MyceliumDB.open_portable()`. Python validates
the delta CRC, applies puts/tombstones in one rebuild, and decodes the portable
codec.

Results (Node fixture, 918 base + 40 puts - 20 deletes):

| metric | value |
| --- | --- |
| Node count | 938 |
| Python count | 938 |
| keys match | true |
| delta records | 60 (20 tombstones) |
| delta file | 0.065 MB |
| tombstone absent | true |
| Python load | 409.9 ms |
| Python full save | 133.5 ms |
| saved file | 0.751 MB |
| save reload | 334.5 ms |
| DB facade count | 938 |

The reader accepts `MYCS1`/`MYCS2`/`MYCS3` and `MYCD1`/`MYCD2`/`MYCD3`.
`MyceliumDB.open_portable()` is read-through; use `store.save(path)` for a full
Python snapshot.

## T32 - Python delta writes

Acceptance criteria:

- Python appends and tombstones.
- Node reloads the same count/keys.
- Manual compaction still works.

Added `append_delta()` and `PortableSnapshot.append()`/`delete_bulk()`. Python
writes `MYCD3` with CRC32; Node reads and compacts the base. Python never
rewrites the Node `MYCS3` base.

Results (918 base, 384D):

| metric | value |
| --- | --- |
| append 20 | 74.8 ms |
| delete 20 | 5.2 ms |
| delta records | 40 (20 tombstones) |
| delta file | 0.033 MB |
| Python count | 918 |
| Node count | 918 |
| keys match | true |
| deleted absent | true |
| appended survivors | 10 / 10 |
| Node read | 31.8 ms |
| Node compaction | 38.8 ms |
| final count | 918 |
| delta after compaction | removed |
| Python reload | 918, 0 delta records |

Python append is slower because it encodes each vector in Python; the format and
keys match Node exactly.

## T33 - Lane search harness

Acceptance criteria:

- Generate a deduplicated candidate set.
- Run the funnel on fixed seeds.
- Cache by spec/corpus hash.
- Expose the Pareto frontier.
- No new kernel.

Added `LaneSpec`, `generate_specs()`, conformance checks, `run_spec()`, a JSONL
score cache, and `labs/data/lane_sweep_report.json`.

Results (64D, 128 samples, 8 clusters, seed 33):

| metric | value |
| --- | --- |
| candidates | 56 |
| conformance passed | 56 |
| failed | 0 |
| Pareto lanes | 15 |
| smallest frontier lane | D4 q2, 16 B, MSE 44.319 |
| mid frontier lane | E8 q6+r5, 93 B, MSE 0.000081 |
| lowest MSE | E8 q8+r8, 133 B, MSE 7e-08 |
| cache reuse | 56 / 56 on second run |

`self_hit` was 1.000 for every frontier lane on this clustered corpus, so the
first frontier is bytes-vs-MSE. Layout, transform, and permutation axes are not
in this sweep yet. That is deliberate.

## T34 - Lane leaderboard and promotion

Acceptance criteria:

- One command validates a result.
- The site shows the frontier.
- Promotion updates the documented default through a release.
- No community code execution.

Added `experiments/lane_submit.py`, the submission schema/example, `web/lanes.html`,
and `labs/LANE_DEFAULT.md` plus `labs/data/lane_default.json`.

Results:

| metric | value |
| --- | --- |
| leaderboard rows | 15 Pareto lanes |
| reference submission | valid, `reproduced` |
| tampered metrics | valid, `measured` |
| bad spec/hash/non-finite metrics | rejected |
| default | `packed-residual-e8`, 6+5, since 0.1.0 |
| validator execution | none; command is data only |

The site now has a dedicated `lanes.html` page with the frontier, links to the
JSONL scores, raw report, schema, and example submission. Promotion remains a
release action, never a silent rewrite.

## T35 - Community benchmark worker

Acceptance criteria:

- One command produces a submission.
- The validator reproduces it.
- The worker does not execute arbitrary code or require a network by default.
- Edge validation and heavy execution are separate.

Added `experiments/lane_worker.py`, the `LaneSpec.from_lane_id()` parser, and
`functions/api/lanes/validate.js` (a bounded Pages Function).

Results:

| metric | value |
| --- | --- |
| worker command | `python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5` |
| worker output | `labs/data/lane_worker_submission.json` |
| lane | E8 6+5, 93 B/code, MSE 0.00008066 |
| Python validator | **reproduced** |
| edge route | `/api/lanes/validate` |
| edge body cap | 64 KiB |
| edge status | `measured`, no command execution |
| Node edge tests | 4 passed |
| network | none |

The edge function validates schema, canonical `LaneSpec` hash, metrics, and the
command label. Reproduction stays in the Python batch validator. The Pages
Function is deployed in production; T36 records the production/preview binding
state.

## T36 - Pages Function preview + deploy

Status: **done for production** (2026-12-10). The edge function and guards are
live at `https://mycelium.creadev.org/api/lanes/validate` and
`https://mycelium-pub.pages.dev/api/lanes/validate`.

Verified readiness:

- production: `GET /api/lanes/receipts` -> `status: "ready"`, `kv_bound: true`
- staging preview: `GET /api/lanes/receipts` -> `status: "degraded"`,
  `kv_bound: false`

The current Pages project UI does not expose a Preview binding, so `staging`
runs with the isolate-local limiter. Preview is optional; production does not
depend on it. The production `MYCELIUM_LANE_EDGE_KV` binding is dashboard-managed.
Dashboard rate limiting / Bot Fight Mode remain optional hardening.

Local preview is also proven: `npm ci && npm run smoke:edge` boots
`wrangler pages dev web` and exercises GET/POST/429/415/413 against the real
Pages runtime; `npm run smoke:edge:full` also walks the 403 denylist path.
Transcript and caveats: `labs/reports/T36_LOCAL_PREVIEW.md`.

Free-tier guards:

- 64 KiB body cap, JSON only, no command execution
- 60s per-client cooldown, 3 failures -> 10-minute denylist
- `MYCELIUM_LANE_EDGE_KV` binding for cross-isolate counters; isolate-local fallback
- dashboard rate limit + Bot Fight Mode; optional Turnstile
- heavy sweeps stay in `experiments/lane_worker.py`

## T37 - Local shard contract

Acceptance criteria:

- Stable key routing.
- Per-shard files and a top-level manifest.
- Global top-k fanout.
- Persistence, reload, delete, and checksum verification.

Added `mycelium/store/sharding.py` and `experiments/sharded_db.py`.

Results (512 x 64D, 4 shards, flat per shard):

| metric | value |
| --- | --- |
| distribution | [137, 117, 136, 122] |
| put | 20.55 ms |
| flush | 20.66 ms |
| reload | 3.89 ms |
| search (24 queries) | 4.12 ms vs 2.30 ms flat |
| recall@10 | **1.0** |
| size | 0.116 MB |
| delete/reload | 20 deleted, 492 remain, all absent |
| manifest | checksummed per shard |

The first win is the contract, not latency: one fanout plus merge costs about
1.8x flat at four shards. No cross-shard transactions, replication, rebalancing,
or network calls yet.

## T38 - Shard-aware portable export

Export a `ShardedDB` as a top-level shard manifest plus per-shard `MYCS3`
snapshots, then read/fanout in Node. The manifest is deterministic; the `MYCS3`
files retain their created timestamp.

Results (512 x 64D, 4 compact shards):

| metric | value |
| --- | --- |
| code size | 93 B/code |
| portable size | 0.0506 MB |
| export | 322 ms |
| Node load | 10.3 ms |
| Node search (24 queries) | 8.8 ms |
| Python search | 4.2 ms |
| top-1 | **exact** |
| recall@10 | 0.9958 vs source vectors |
| checksums | per-shard `MYCS3` + manifest SHA-256 |
| tests | 4 portable/Node tests |

The tiny recall gap is quantization plus tie-breaking: the source vectors and
the decoded portable codes are not the same integers. Top-1 is exact on all 24
queries. Node verifies every shard hash before loading; no network shards.

## T39 - Real-corpus lane sweep

Ran the T33/T35 lane space against 20 Newsgroups LSA with held-out queries.
No new kernel; 56/56 candidates passed; 22 are Pareto.

| metric | value |
| --- | --- |
| source | 20newsgroups-lsa |
| fit / holdout | 2000 / 300 |
| corpus hash | `3ce3c1fe703ff6a8...` |
| D4 6-bit | 48 B, MSE 0.00232, recall@10 **92.9%** |
| E8 6+5 | 93 B, MSE 5.1e-06, recall@10 **96.8%** |
| E8 7+5 | 101 B, MSE 1.2e-06, recall@10 **97.4%** |
| Pareto | 22 lanes |

The report and every lane row are in `labs/data/lane_real_report.json` and
`labs/data/lane_real_scores.jsonl`. The recall is against exact brute force on
the source vectors, not self-hit.

## T40 - Real-corpus leaderboard

The generated `web/lanes.html` now has two frontiers: the T33 synthetic corpus
and the T39 real-corpus holdout. The page includes source, fit/holdout counts,
corpus hash, per-lane bytes/MSE/recall/search, and links to the real report and
scores. `web/d4-store.html` carries a one-line real-holdout pointer.

## T41 - Promotion dry run

Built the first proposal/evidence/ballot/quorum mechanism and ran a synthetic
role panel. This is a dogfood, not a community mandate.

| signal | value |
| --- | --- |
| proposal | 6+5 → 7+5 |
| real recall delta | +0.6 points |
| real MSE | 5.13e-06 → 1.24e-06 |
| size delta | +8 B/code (+8.6%) |
| simulated ballot | 13 keep / 11 promote / 0 abstain |
| recommendation | keep 6+5 |
| binding | **false** |
| default changed | **no** |

Role split: hobbyist 4-0 keep, edge 4-0 keep, release 4-0 keep, accuracy 0-4
promote, agent 0-4 promote, community 1-3 promote. The useful output is the
objection set: one real corpus is not enough, Node conformance for 7+5 is
missing, and a synthetic panel cannot authorize a default migration.

## T42 - Binding promotion gates

Clear the T41 blockers before any binding vote: Node conformance on the 7+5
bytes, a second real corpus or larger holdout, real role votes with
conflict-of-interest disclosure, and a migration note. Acceptance: quorum +
maintainer/release sign-off + all evidence gates; old collections remain readable.

**T42a cleared:** `python -m experiments.lane_node_conformance` creates a
256-vector E8 7+5 snapshot at **101 B/code**, exports `MYCS3`, and Node loads it
with matching top-1 (`node-000`), checksum, and codec. See
`labs/data/lane_node_conformance.json`.

T42b cleared the second-corpus/larger-holdout gate on sklearn digits
(1197 fit / 600 holdout, seeds 7/11/23, 168/168 pass, 24 Pareto lanes).
Remaining T42 gates: real role votes with COI disclosure and sign-off. The
migration note is drafted. Evidence: `labs/reports/T42B_SECOND_CORPUS.md`. Gate
summary: `python -m experiments.lane_promotion_gate` writes
`labs/data/lane_gate.json`; evidence gates pass, binding remains false until real
votes and sign-off. The T52 packet below is where those votes are collected.

## T52 - Real-vote packet

Created the real-vote scaffold for the 7+5 decision without casting a vote.

| item | value |
| --- | --- |
| packet | `labs/data/lane_vote_packet.json` |
| docs | `docs/VOTES.md` |
| status | `awaiting-votes` |
| voting roles | hobbyist, edge-maintainer, release-maintainer, accuracy-reviewer |
| ballot | keep 6+5 / promote 7+5 / abstain |
| roster | empty on purpose |
| votes | 0 |
| binding | **false** |
| default changed | **no** |

The packet defines the four role questions, a mandatory conflict-of-interest
declaration (proposal and evidence authors are ineligible; recusals are excluded
from the denominator), quorum (75% of the fixed roster non-abstaining, at least
one per role), tally rules (simple majority, a tie keeps the status quo, a
blocking objection stops promotion), and the authority boundary. The
`experiments.lane_promotion_gate` real-vote and sign-off gates now read this
packet; the T41 panel stays a labeled simulation.
`python -m experiments.lane_vote_packet --validate` checks structure only. No
names, no aliases, no generated voters.

## C1 - Community vertical slice on MyceliumDB

C1 shipped; T225 records a maintainer decision on this slice. The default stays
6+5; no community roster or ballot exists.

Store the community objects in MyceliumDB:

- roster, roles, and conflict-of-interest declarations;
- proposals, evidence links, and status;
- ballots, tally, and sign-off records;
- lane submissions and receipt metadata.

The first slice is local/embedded. A generator writes the DB and exports a
read-only `MYCS3` snapshot into `web/dist/data/community/`; the static page reads
that snapshot. GitHub pull requests can remain the write/review path. The edge
stays validation only. No second database, no writable edge, no arbitrary code.

Acceptance:

- records round-trip through `MyceliumDB` with keys and payload filters;
- the generated `MYCS3` snapshot powers a static community page;
- a tampered or stale snapshot fails closed;
- a reproduce command and receipt are committed;
- T42/T52 can then use the same store without a second source of truth.

**Shipped 2026-12-12; regenerated 2026-12-16.** `experiments/community_store.py`
writes 26 records to MyceliumDB and exports
`labs/data/community/community.mycs` with a pointer and receipt.
`experiments/build_web.py` copies them to `web/dist/data/community/` and
generates `/community`; `web/dist/js/community-reader.mjs` verifies the pointer,
checksum, public lane, and record envelopes. Receipt:
`labs/reports/C1_COMMUNITY_STORE.md`. The roster and vote records are empty; the
`decision` record carries the T225 maintainer decision.

## B1 - Browser benchmark arena

A `/bench` page for users to run fixed workloads on their own hardware and see
how the browser-local path behaves. It is a field-data surface, not a
controlled benchmark.

First slice:

- Web Worker; no network after load; tab close stops the work;
- fixed workloads and seeds: build, batch put, search, mixed read/write,
  delete/compact, reload;
- row tiers 1k / 10k / 100k / 1M, gated by a memory budget;
- p50/p95/p99, QPS, heap/RSS where available, bytes per code, build time, errors;
- local results and JSON export by default;
- explicit opt-in submit, aggregate-only, no vectors, keys, payloads,
  identifiers, IPs, or full UA.

The first slice uses the browser codec/index path. Full MyceliumDB browser mode
waits for a browser write path; the page must name the path it exercised.

Acceptance:

- a fixed seed produces the same work every run;
- 1M rows either completes within the memory budget or fails closed with a typed
  message;
- no upload happens without consent;
- a committed example report and a reproduce command exist;
- results are labeled `field`, never used as a scale claim.

**Shipped 2026-12-12.** `web/dist/js/bench-core.mjs` and `bench-worker.mjs` run
the six workloads at 1k/10k/100k/1M rows. `web/dist/bench.html` is `/bench`.
`labs/data/browser_bench_example.json` is the committed 1k example, generated
by `node experiments/bench_example.mjs`. The 1M tier fails closed with
`memory_budget_exceeded` above the 512 MiB estimate. Receipt:
`labs/reports/B1_BROWSER_BENCH.md`.

## T53 - Canonical host and origin fallback

The site has one canonical name, `https://mycelium.creadev.org`, and one direct
Cloudflare Pages origin, `https://mycelium-pub.pages.dev`. Both serve the same
committed `web/` tree. Canonical metadata is for crawlers and stable links; there
is no host redirect, so the direct origin remains usable for security-centric
users and as a fallback if the custom domain is down.

`web/host-policy.json` is the machine-readable policy. `/data/*` is public and
allows `GET`/`HEAD`/`OPTIONS` from any origin; the CSP `connect-src` names both
hosts; the edge API returns `Access-Control-Allow-Origin: *` and handles
`OPTIONS`. Portable shard manifests keep relative filenames, so they work from
either host. Details: `docs/HOSTS.md`.

## T43 - Local browser lab

Added a static `web/lab.html` plus `web/js/lane-codec.mjs` and
`web/js/lane-lab-worker.mjs`. It is local-only and starts only after an explicit
consent checkbox.

| metric | value |
| --- | --- |
| lanes | 56 E8/D4 |
| corpus | deterministic synthetic 192 fit / 64 queries |
| runs | selectable 1-1000; each gets a new seed |
| one run | 394 ms, 20 Pareto |
| five runs | 1,849 ms, 29 aggregate Pareto |
| 100 runs | 5,600 lane evaluations |
| bytes | D4 16..64 B; E8 37..133 B |
| cross-language | browser D4/E8 bytes match Python golden vectors |
| network | none; no fetch, form, service worker, or submission endpoint |
| badges | session-only: first sweep, pareto hunter, byte forager, full grid |

A 100% recall here is possible on the easy synthetic corpus; it is not a
real-corpus claim. The worker terminates when stopped, when you leave the page,
or when the tab closes. This is a lab, not a grid yet.

## T44a - Browser receipt contract

The browser export now carries `schema: mycelium-browser-job@1`, `task_id`,
`codec_version`, `network: false`, `verification: false`, `runs`, and aggregate
`pareto_runs`. `experiments/browser_receipt.py` validates structure and accepts
the first device export's legacy `{type: "done"}` shape as
`legacy-browser-job@0`.

This is **structure validation, not verification**. The receipt explicitly says
`verification: false`; T44 must still recompute lanes in a trusted job.

## T44b - Trusted browser receipt recompute

`experiments/browser_verify.mjs` reruns every submitted lane on the same
deterministic corpus with the same browser codec. It checks bytes exactly, MSE
within 0.1%, recall within 0.002, and runs/Pareto counts exactly, then emits
`mycelium-browser-verification@1`. It rejects `network: true`, unknown or
duplicate lanes, and more than 10 runs. The committed example verifies with
coverage 2/56; the full 56-lane test verifies with coverage 1. Report:
`labs/reports/T44B_VERIFIER.md`.

This is recomputation, not the edge grid. Receipt storage, task manifest, kill
switch, and the Cloudflare binding remain T44/T36 work.

## T45 - Package vertical slice

The installed package is now the first-class surface:

- `from mycelium import MyceliumDB, MyceliumKV, LaneSpec`
- `examples/quickstart.py` uses no `experiments` imports
- `experiments/package_vslice.py` measures the base install path

| metric | value |
| --- | ---: |
| import in a fresh process | 121.2 ms |
| optional/research modules loaded | false |
| open | 0.35 ms |
| batch put 512 x 64D | 12.0 ms |
| search avg | 0.092 ms |
| first compact flush | 265.9 ms |
| export after flush | 37.3 ms |
| portable | 0.051 MB |
| top-3 self-hit | true |

The first flush is fitting + encoding; export is reported separately. `docs/PACKAGE.md`
is the quality bar: clean import, competitive default, no research code in the
runtime.

## T46 - DB contract

The package now behaves like a local database, not just a vector demo:

- exclusive `<path>.lock` per database; second writer raises `DatabaseLockedError`
- `with MyceliumDB.open(...) as db:` flushes and releases on exit
- `keys`, `__iter__`, `__contains__`, `__len__`, `items`, `__getitem__`
- reads/writes after `close()` raise
- WAL replay and atomic snapshot replace remain the durability path

This is deliberately a **one-local-writer** contract. Read replicas,
transactions, range queries, and distributed locking are not claimed. The full
scope is in `docs/DB.md`.

## T44 - Opt-in verified grid

Turn the local lab into a voluntary grid only after T36 is bound and T43 stays
byte-exact. Clients fetch data-only tasks, opt in per run, and submit a bounded
JSON receipt. The edge stores receipts; CI or a trusted batch job recomputes top
candidates. No browser result is a vote. No service worker, no hidden compute,
no crypto, no arbitrary code.

**Code done (T44b-T44f):** the trusted recompute, a local receipt store, an
explicit submit CLI, the edge receipt store, and a versioned content-addressed
task manifest with a kill switch exist. `python -m experiments.lane_grid`
serves the data-only task and rejects writes when started with `--disabled`;
the edge rejects writes when `LANE_GRID_ENABLED=false`. The public manifest is
`web/task-manifest.json`. The production receipt store is verified by
`npm run smoke:edge:prod`. The disabled-state drill (`T44h`) passed with
`LANE_GRID_ENABLED=false`; after restoring the variable, readiness returned
`ready` and the production smoke passed again. T44 is done.

## T54 - Storage succession proof

**Status:** done, 2026-12-09 (synthetic, cross-language, and two real corpora).

Prove the corpus survives the mechanism, not just one benchmark run. A
generation is data: codec, bits, shard count, format version, and index. The
proof must show keys and payloads exact, bounded loss for compact generations,
portable readback, rollback, post-migration writes, and tamper rejection.

Acceptance:

- `python -m experiments.succession_proof` writes
  `labs/data/succession_report.json` with `status: proven`;
- `python -m experiments.succession_real` repeats the transitions on real
  embeddings and writes `labs/data/succession_real_report.json` with
  `status: proven` on the bundled digits corpus;
- exact -> D4, exact -> E8, D4 -> E8 chained, E8 -> 4 shards, and E8 -> portable
  all preserve the key set and payloads;
- compact generations report MSE, max error, and recall@10;
- a wrong generation label or on-disk metadata is rejected;
- rollback to the untouched exact generation is byte-exact;
- add/delete after migration survives reopen;
- an empty corpus survives exact -> E8;
- truncated snapshots and tampered portable checksums are rejected;
- the least-volatile policy prefers the fewest changed fields, then loss, then
  bytes;
- tests cover the proof and the policy.

Evidence: `docs/SUCCESSION.md`, `labs/data/succession_report.json`.

## Handoff checklist

- [x] `python -m pytest -q` passes (144 tests).
- [x] `python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py` passes (6 tests).
- [x] `python -m experiments.build_web` rebuilds `web/`.
- [x] `labs/data/d4_real_report.json` is committed.
- [x] `labs/data/e8_report.json` is committed.
- [x] `labs/data/kv_report.json` is committed.
- [x] `labs/data/packed_e8_report.json` is committed.
- [x] `labs/data/wal_report.json` is committed (binary WAL).
- [x] `labs/data/compact_report.json` is committed.
- [x] `labs/data/incremental_compact_report.json` is committed.
- [x] `labs/data/vant_sidecar_report.json` is committed.
- [x] `labs/data/vant_snapshot_report.json` is committed.
- [x] `labs/data/vant_writable_report.json` is committed.
- [x] `labs/data/vant_batch_report.json` is committed.
- [x] `labs/data/vant_delete_report.json` is committed.
- [x] `labs/data/vant_batch_delete_report.json` is committed.
- [x] `labs/data/durable_report.json` is committed.
- [x] `labs/data/vertical_slice_report.json` is committed.
- [x] `labs/data/lane_report.json` is committed.
- [x] `labs/data/delta_report.json` is committed.
- [x] `labs/data/delta_integrity_report.json` is committed.
- [x] `labs/data/delta_delete_report.json` is committed.
- [x] `labs/data/delta_replay_report.json` is committed.
- [x] `labs/data/python_delta_report.json` and fixture are committed.
- [x] `labs/data/python_delta_write_report.json` is committed.
- [x] `labs/data/lane_sweep_report.json` and `lane_scores.jsonl` are committed.
- [x] `labs/data/lane_submission.schema.json`, example, and `lane_default.json` are committed.
- [x] `labs/data/lane_worker_submission.json` is committed.
- [x] `labs/data/shard_report.json` is committed.
- [x] `labs/data/shard_portable_report.json` is committed.
- [x] `labs/data/lane_real_report.json` and `lane_real_scores.jsonl` are committed.
- [x] `labs/data/lane_promotion_vote.json` is committed (simulated, non-binding).
- [x] `web/lab.html`, `web/js/lane-codec.mjs`, and `web/js/lane-lab-worker.mjs` are committed.
- [x] `node --test tests/lane_edge.test.mjs` passes (6 tests).
- [x] `node --test tests/lane_lab.test.mjs` passes (3 tests).
- [x] `labs/data/browser_receipt_example.json` and legacy receipt fixture are committed.
- [x] `examples/quickstart.py`, `experiments/package_vslice.py`, and `labs/data/package_vslice_report.json` are committed.
- [x] `docs/DB.md`, `mycelium/store/locking.py`, and `tests/test_db_contract.py` are committed.
- [x] `labs/data/lane_node_conformance.json` is committed.
- [x] `TASKS.md` statuses and "Next action" are current.
- [x] Pushed T8/T9/T12/T13/T14/T15/T16/T17/T18/T19/T20/T21/T22/T23/T24/T25/T26/T27/T28/T29/T30/T31/T32/T33/T34/T35/T37/T38/T39/T40/T41/T43/T44a/T45/T46 to `staging`; `main` is fast-forwarded to match, so CF
      Pages serves the new sections. Pretty URLs strip `.html`.

## Next action

The S5 24-hour soak gate is complete (T228, run `49800274737`; `complete=true`,
86,400.048 s, 4,182,770 cycles, 403,635,305 operations, 0 soak errors; receipt
`labs/data/t228_soak_24h.json`). T248 extends the bounded slice to 23 durability
scenarios, and T247 passes the local site pre-pilot on 100k x 128D. The next
product gate is the S7 site/operations pilot on a durable host: repeat T247 with
`--offline-seconds 600`, a host firewall or loopback-only namespace, and a
read-only replica from an immutable snapshot. T42b/T52
remain on the T225 maintainer decision to keep 6+5; no community roster or
ballot exists, and issue #119 remains the future four-seat path. T44's
production receipt store, smoke, and kill-switch drill (T44g/T44h) are done.
T36 production deploy is live; staging preview is degraded and optional. PR #121
merged at `6d86106`; the follow-up docs, web, and labs refresh is on
`freebuff/docs-refresh-pass3`.

## Session log

- 2026-12-08: T3/T4 committed (`0458e0f`); T5/T6 implemented with real 20
  Newsgroups embeddings and fixed-width packed codes; 48 tests pass. Site
  rebuilt with a real-data section. Cloudflare deploy verified (`/d4`,
  `/d4-store`; `.html` is stripped by pretty URLs).
- 2026-12-08: T7 IVF coarse quantizer. First version encoded raw vectors and
  failed on separated blobs (20% recall); residual encoding fixed it. Synthetic
  IVF: 99.9% recall@10 at 5.9% scanned (4.3x). Real IVF: 96.9% at 28% scanned
  (2.1x faster than flat ADC). 53 tests pass.
- 2026-12-08: T8 E8 vs D4. Exact E8 decoder (D8 + half-coset), E8-PQ, flat
  ADC index. G is 6.4% lower than D4; same-scale MSE -34%; synthetic recall
  99.1% vs 96.8% at 300. Real LSA recall saturates (97.1% both). 59 tests.
  Code size caveat: Cantor pairing is unusable for 8 coordinates (1856 bits),
  so E8 uses a raw doubled-coordinate code; a packed codec is next.
- 2026-12-08: T9 KV API + persistence. `MyceliumKV` with flat, D4, D4-PQ,
  E8-PQ, IVF, and E8-IVF backends; single-NPZ snapshots; lazy index rebuild.
  10k x 64D: get ~0.5 us, IVF 0.27 ms at 99.7%, E8-PQ 99.1% flat, snapshot
  2.27 MB, load ~20 ms. 68 tests pass.
- 2026-12-08: T12 index state + packed E8. PQ/IVF snapshots now include
  centers, centroids, codes, and labels; first query after load 4-6 ms (was
  1.3-1.8 s), snapshot 2.49-2.73 MB. Packed E8 stores the D8 floor plus one
  parity bit: 49 bytes vs D4's 48 at 6 bits, MSE -30% synthetic and -21% real.
  Naive doubled-coordinate packing loses to D4. 75 tests pass.
- 2026-12-08: T13 WAL. Put/put_many/delete append JSON lines before mutating;
  load replays and stops at a truncated tail; flush fsyncs the snapshot then
  truncates the log. 5k 32D puts: 77 us/put (1.26 ms fsync), 3.4 MB log,
  88 ms replay, 0.61 MB compacted snapshot. 81 tests pass.
- 2026-12-08: T14 compact snapshot. E8 6-bit base + 5-bit packed residual = 93
  bytes/vector. 10k x 64D: 0.953 MB vs 2.378 MB exact flat, recall 99.0% vs
  100%, first query 5.8 ms. Compact E8-PQ is 98.1% but cold (1.35 s) because
  index state is skipped. Per-vector residual scales lift 4-bit to 98.8%.
  93 tests pass.
- 2026-12-08: T15 incremental compact. Fitted codec and per-vector codes stay
  in memory; new puts log base64 codes. 9k + 1k x 64D: 1k put 0.51 s, flush
  35 ms, 9.2x faster than a 4.95 s full save; 0.165 MB WAL, 0.953 MB snapshot,
  99.4% recall after crash replay. 94 tests pass.
- 2026-12-08: T16 binary WAL. Magic + length-prefixed frames, one frame per
  batch, one fsync per call. 5k 32D WAL 0.749 MB (was 3.4 MB), replay 43 ms
  (was 88 ms); 5k 64D codes 0.549 MB, parse 15.6 ms, load 277 ms. Group
  commit 62-64 ms vs ~6.6 s for 5k fsyncs. 98 tests pass.
- 2026-12-08: T17 Vant sidecar. Cloned Vant/Synmergia; built a stdlib HTTP
  sidecar in `integrations/vant/srv/mycelium-sidecar`, a Vant VectorStorage
  connector/adapter, and a real demo. 120 doc files -> 918 chunks at 384D:
  batch index 287 ms, compact snapshot 0.746 MB, self-hit true, search avg
  26.6 ms. Vant's per-document path was 19.9 s. Sidecar 6 tests pass.
- 2026-12-08: T18 portable snapshot. `mycelium.portable` writes MYCS1
  (manifest + codes); Node decodes E8 base/residual and searches. 918 chunks at
  384D: 1.315 MB file, 16.8 ms load, 0.4 ms average search, self-hit true.
  Read-only Vant snapshot connector added. 99 tests + 6 sidecar tests.
- 2026-12-08: T19 compressed portable snapshot. MYCS2 zlib-compresses the
  manifest (0.821 -> 0.253 MB) and keeps codes raw (0.494 MB). File 1.315 ->
  0.747 MB; Node load 21.5 ms; search 0.8 ms; self-hit true. MYCS1 still reads.
  Sync read and a direct bit reader keep load under the 50 ms target. 100 tests.
- 2026-12-08: T20 writable JS snapshot. Ported nearest-E8, parity fix, base
  packing, and residual quantization to Node. Vant `VectorStorage.addAsync`
  added one vector: 918 -> 919, 58 ms include embed/save, 30.5 ms save. Reload
  load 14 ms; live and reload self-hits true; file 0.748 MB. Python reads the
  Node-written manifest. 100 tests + 6 sidecar tests.
- 2026-12-08: T21 batch Node writes. `addMany` + connector `addBulk`; Vant
  `VectorStorage.addBulk` patched to delegate. 100 vectors: 75 ms batch, 32.4
  ms save, 0.75 ms/vector, reload 16.6 ms, 100/100 self-hits, file 0.803 MB.
  Vant issue filed: https://github.com/dhaupin/vant/issues/708. 100 tests + 6 sidecar tests.
- 2026-12-08: T22 Node delete/tombstone. Snapshot deletion rewrites codes,
  matrix, norms, keys, and payloads. Vant `VectorStorage.delete`: 918 -> 917;
  55 ms including save; 29.9 ms save; reload 20.8 ms; deleted id absent;
  remaining 50/50 self-hits; file 0.747 MB. 100 tests + 6 sidecar tests.
- 2026-12-08: T23 batch Node deletes. `deleteBulk` rebuilds once and saves once.
  100 IDs: 918 -> 818; 30 ms batch; 27.5 ms save; 0.3 ms/ID; reload 15.1 ms;
  0 still present; 0 deleted IDs in top-5; remaining 50/50 self-hits; file 0.664
  MB. 100 tests + 6 sidecar tests.
- 2026-12-08: T24 durable snapshot saves. `MYCS3` adds SHA-256; save fsyncs the
  file and directory before rename. fsync save 38.6 ms vs 31.9 ms without;
  overhead 6.7 ms. Reload 12.4 ms; truncation and bit-flips rejected;
  cross-language Python/Node reads work. 102 tests + 6 sidecar tests.
- 2026-12-08: T25 vertical-slice DB. `MyceliumDB` facade + end-to-end run: 500
  batch puts (14.6 ms), get 0.004 ms, search 0.557 ms, initial flush 253 ms;
  reopen/replay 30.0 ms restored 515 vectors; export 37.6 ms to 0.051 MB MYCS3;
  Node load 8 ms, search 2 ms, top-1 doc-500. 104 tests + 6 sidecar tests.
- 2026-12-08: T27 delta journal. 918 -> 1018; append 100 in 30.3 ms, 0.160 MB
  delta, reload 35.9 ms, 100/100 self-hits; full save 40.1 ms compacts to
  0.802 MB, reload 18.0 ms. Fixed Node E8 residual offset (was 0, now
  base_nbytes * 8).
- 2026-12-08: T28 delta integrity. `MYCD2` CRC32; corrupt and truncated
  deltas rejected. Auto-compaction at 80 records (42.7 ms), manual save 38.8 ms;
  final 1008 vectors. Vant #708 verified fixed on axolotl `20e9a6b` and closed.
- 2026-12-08: T29 delta deletes. `MYCD3` op byte; 40 appends + 20 tombstones = 60
  records / 0.065 MB; reload 938 with deleted absent and 20/20 survivor self-hits;
  delete auto-compaction 38.1 ms, manual save 37.3 ms, final 933.
- 2026-12-08: T30 batched replay. 200 records (100 puts, 100 tombstones); batch
  load 26.3 ms vs 145.6 ms sequential (5.5x), same keys, final 918.
- 2026-12-08: T32 Python delta writer. 20 puts/20 tombstones = 40 records /
  0.033 MB; Node count 918, keys match, deleted absent, 10/10 survivors; Node
  read 31.8 ms, compaction 38.8 ms; reload 918 with 0 delta records.
- 2026-12-08: T33 lane sweep. 56 candidates, 56 passed, 15 Pareto lanes;
  16 B to 133 B, MSE 44.319 to 7e-08; 56/56 cache reuse.
- 2026-12-08: T34 lane leaderboard. 15 frontier rows on the site; validator
  reproduces the reference submission; default/promotion docs published.
- 2026-12-08: T35 community worker. One command emits a submission; validator
  reproduces E8 6+5 at 93 B; Pages Function edge validator passes 4 Node tests.
- 2026-12-08: T36 edge guards. 60s cooldown, 3-failure 10-minute denylist,
  64 KiB cap, KV binding path; 6 Node tests. Preview/deploy blocked.
- 2026-12-08: T37 shard contract. 4 shards, 512 x 64D, distribution
  [137,117,136,122], recall@10 1.0, reload 3.89 ms, 0.116 MB; checksummed
  manifest and delete/reload verified.
- 2026-12-08: T38 portable shards. 4 x MYCS3, 93 B/code, 0.0506 MB; Node
  load 10.3 ms, top-1 exact, recall@10 0.9958; shard SHA-256 verified.
- 2026-12-08: T39 real holdout. 56/56 lanes, 22 Pareto on 20 Newsgroups LSA
  (2000 fit / 300 held out); D4 6 92.9%, E8 6+5 96.8%, E8 7+5 97.4%.
- 2026-12-08: T40 leaderboard. Real-corpus holdout table + report links shipped
  to `web/lanes.html`; no synthetic-only claim.
- 2026-12-08: T41 promotion dry run. 24 synthetic role votes, 13 keep / 11
  promote; binding false; objections and T42 gates recorded.
- 2026-12-08: T31 Python delta replay. Node fixture 938; Python count/keys match,
  60 records/20 tombstones; Python load 409.9 ms, full save 133.5 ms, reload
  334.5 ms. `MyceliumKV.from_portable` + `MyceliumDB.open_portable`.
- 2026-12-08: T26 codec/lane registry. E8 and D4 manifests carry codec ids;
  Node dispatches both. 256 x 64D: E8 93 B/code, 0.026 MB, 180 ms; D4 48 B/code,
  0.015 MB, 85 ms. Both top-1 lane-000; unknown codec rejected; E8 default.
  107 tests + 6 sidecar tests.
- 2026-12-08: T43 browser lab. Local opt-in worker swept 56 lanes in 394 ms,
  20 Pareto; browser D4/E8 bytes match Python; no upload path.
- 2026-12-08: T44a browser receipt. Versioned receipt + legacy export accepted;
  structure only, verification false.
- 2026-12-08: T42a Node 7+5 conformance. 101 B/code, Node top-1 matches Python.
- 2026-12-08: T45 package vertical slice. Public API + quickstart; 512 x 64D
  put 11.8 ms, search 0.086 ms, flush 261.5 ms, export 40.1 ms.
- 2026-12-08: T46 DB contract. One writer lock, context close, iteration/items,
  closed-state errors; tests 144.
- 2026-12-09: web contract pass (the "make it a coreforge experience" step).
  Started from the live site: `/nope-xyz`, `/sitemap.xml`, and `/robots.txt`
  all returned 200 with the home document (no 404.html exists -> Pages serves
  the root document), and the only security headers were Cloudflare's defaults.
  coreforge's audit over the committed tree found 28 warnings + ~30 fails
  (13 pages with no skip link, 13 with no JSON-LD, unlabelled range inputs, no
  viewport on viewers, no og/twitter). After: `check-head` PASS on 15 pages,
  `check-shipped` PASS with 0 findings, and two builds are byte-identical.
  The build was nondeterministic because `d4-store.html` baked wall-clock
  timings; it now reads `labs/data/d4_store_bench.json`, a committed receipt.
  New: 404/robots/sitemap/_headers, the document contract, `og.png` rendered
  from the tiling, `tests/test_web_contract.py`, and the repo's first CI
  (pytest + node + a drift gate that rebuilds and diffs `web/`). No shell adoption: the site
  keeps its own markup, which is ADR-36's call. Next if wanted: the 6 content
  pages (`_page()` string templates) -> shell routes with a mycelium theme
  pack, leaving the 8 viewers as generated static artifacts. That is a
  PRD-sized task, and ADR-36 is the decision it would have to overturn.
- 2026-12-09: T49 break-hunter probe (branch `hunter/wal-residual-20261209`).
  After PR #1's WAL-only recovery, a torn frame left on disk was never removed,
  so the next append was absorbed into it: replay resurrected a record with a
  garbage vector and the reader stopped mid-frame, losing every later fsynced
  write on the next crash. Repro and numbers in
  `labs/reports/WAL_TORN_TAIL_2026-12-09.md`. Fix: `wal.read_records(repair=)`
  truncates the unreadable tail at the last valid boundary; `_replay_log` uses
  it. Review added `repair_wal=not readonly` so read-only opens never truncate,
  plus a no-truncate regression test. 3 WAL tests; suite 185 passed.
- 2026-12-09: T52 real-vote packet. `labs/data/lane_vote_packet.json` defines
  four voting roles, a mandatory COI declaration, a keep/promote/abstain ballot,
  quorum and tally rules, and the authority boundary; status `awaiting-votes`
  with an empty roster and votes. `docs/VOTES.md` is linked from PROMOTION.
  The gate reads real votes from the packet; the T41 panel remains a labeled
  simulation. No default change.
- 2026-12-09: T50 read-only shared readers, T51 Vant mixed-lane shard guard,
  and T52 real-vote packet. Shared readers coexist, never repair a torn WAL,
  and open the sidecar read-only; Vant rejects a mixed-lane shard before
  search; the packet is awaiting a real roster. Suite 204 passed; default 6+5.
- 2026-12-09: T36 local preview proven on `scout/t36-local-preview-20261209`.
  Added a pinned `wrangler` dev dependency, `wrangler.jsonc`, and
  `scripts/edge_preview_smoke.sh`. The config was later made local-preview only
  so Pages dashboard bindings stay editable.
  `npm run smoke:edge` boots the real local Pages runtime and passes GET/POST/
  429/415/413 plus static `/` and `/lanes`; `smoke:edge:full` adds the 403
  denylist. No edge-contract change. Production deploy still blocked on
  Cloudflare access/KV. Suite 208 passed; Node edge tests 6/6.
- 2026-12-09: T44b trusted browser receipt recompute. `node experiments/browser_verify.mjs`
  rebuilds the deterministic corpus, reruns all 56 lanes, and checks bytes,
  MSE, recall, runs, and Pareto counts; 5 tests pass. T44 edge storage remains
  blocked on T36/KV.
- 2026-12-09: T44c local verified grid. `python -m experiments.lane_grid` serves
  the 56-lane data-only task, stores a bounded receipt, and runs the Node
  recompute; 4 tests pass. Cloudflare storage remains blocked on T36.
- 2026-12-09: T44e edge receipt store. `functions/api/lanes/receipts.js` accepts
  one `mycelium-browser-job@1` receipt (256 KiB, streamed cap), rejects
  `network: true`, bad lane ids, and `runs > 10`, stores the normalized form at
  `lane:receipt:v1:<id>` with a 30-day TTL, is idempotent, and returns 503 when
  `MYCELIUM_LANE_EDGE_KV` is absent; new writes are gated to one per hashed client per 60s.
  19 Node receipt tests; `npm run smoke:edge` and
  `smoke:edge:kv` pass on the real local Pages runtime. No deploy; `web/`
  untouched.
- 2026-12-09: T53 canonical host and origin fallback. Canonical remains
  `mycelium.creadev.org`; `mycelium-pub.pages.dev` stays a direct, no-redirect
  origin. Added `web/host-policy.json`, `docs/HOSTS.md`, `/data/*` and `/api/*`
  CORS, CSP `connect-src` for both hosts, and edge `OPTIONS` handling. Shard
  manifests stay relative. Suite 227 passed; Node 40 passed.
- 2026-12-09: T44 grid binding probe merged (#13). The local grid now rejects
  mismatched `task_id`, corpus `dim/train/queries/seed`, `corpus.runs`, missing
  `network: false`, and runs above 10; `best_bytes.bytes` is checked by the
  verifier. Malformed `Content-Length` and non-object JSON are 400s. 216 Python,
  21 Node tests on the PR; 39 Node after the edge store merge.
- 2026-12-09: T44f task manifest and kill switch. `experiments/task_manifest.py`
  builds a versioned, content-addressed manifest (`manifest_sha256`); the build
  writes `web/task-manifest.json`; the local grid serves it and `--disabled`
  returns `503` for receipts; the edge honors `LANE_GRID_ENABLED=false`.
- 2026-12-09: T54 storage succession proof. `mycelium/store/succession.py` adds
  generations, migration, evidence, and the least-volatile policy;
  `experiments/succession_proof.py` proves exact -> D4 -> E8 -> chained -> 4
  shards -> portable, plus rollback, post-migration mutation, truncation, and
  tamper rejection. 13 checks pass; report committed.
- 2026-12-09: T54 cross-language succession verifier
  (`hunter/succession-node-20261209`). `experiments/succession_node_fixture.py`
  writes a Python compact E8 `MYCS3` plus a 4-shard portable set and a
  reference `fixture.json`; `tests/succession_portable.test.mjs` reads them with
  the existing Node readers and checks lane, checksums, keys, payloads, raw
  codes, decoded float32 bytes, and global top-k, and rejects truncated and
  tampered files. Fixture committed under `labs/data/succession_node/`.
- 2026-12-09: T54 break hunt (branch `hunter/succession-break-20261209`).
  `tests/test_succession_break.py` adds 19 adversarial tests; the report is
  `labs/reports/T54_BREAK_HUNT.md`. Fixed duplicate-key acceptance, empty and
  one-record corpora, portable trailing bytes, ignored generation declarations,
  write-on-read shard access, and unvalidated shard manifest entries (duplicate
  files, storage codec, routing). Suite 250 passed; proof 13/13; Node 50.
- 2026-12-09: T54b real-corpus succession (branch
  `scout/succession-real-20261209`). `experiments/succession_real.py` repeats
  the same transitions on 1500 sklearn digits and 1500 20 Newsgroups LSA
  records at 64 dimensions. Both report `proven` in
  `labs/data/succession_real_report.json`; writeup in
  `labs/reports/T54_REAL_CORPUS.md`. E8 stayed near-lossless (relative MSE
  1.6e-4 / 4.9e-6, recall 0.985 / 0.9983). D4@6 was rejected by the default
  policy on standardized pixels (recall 0.825, MSE above budget); the 4-shard
  refit was rejected on LSA (recall 0.8817 despite 9.7e-6 relative MSE). The
  merged base's stable tie-break is now public as `recall_at_k` (behavior
  unchanged) so the experiment can score merged shard portable output. Suite
  250 passed; Node 50. No default lane change.
- 2026-12-09: T54c portable shard readback. `ShardedDB.load_portable` now
  verifies the `mycelium-shard-portable@1` manifest in Python: schema, version,
  spec hash, shard ids/files/counts, per-shard SHA-256, dimension, compact lane,
  codec/code width, and key routing. The committed Node fixture and tampered
  copies are covered by `tests/test_portable_shards.py`. Suite 260 passed;
  Node 50.

## T55 - Full DB vertical slice

Status: in_progress (2026-12-09 night shift).

Turn the installed package into one end-to-end database surface: create, write,
read, query, inspect, export/import, back up, restore, and verify a collection
without importing `experiments/`. Keep the existing one-writer, context-managed,
WAL-backed contract; do not claim SQL, distributed transactions, or online
rebalancing.

Acceptance:

- `python -m mycelium` and the `mycelium` console script expose `init`, `put`,
  `get`, `delete`, `search`, `stats`, `export`, `import`, `backup`, `restore`,
  and `verify`, with `--json` output and stable nonzero exit codes;
- `MyceliumDB` gains backup, restore, portable import, and verify operations;
- a subprocess CLI round trip covers create -> batch write -> get -> search ->
  delete -> export -> import -> verify -> backup -> restore;
- a Node read-only DB CLI inspects, searches, and verifies a portable snapshot
  and a portable shard set with `--json`;
- corrupt, truncated, locked, missing, and read-only cases fail closed with
  actionable errors;
- docs, changelog, tests, and the full Python/Node suite stay green.

Lane split:

- `scout/db-cli-20261209`: Python CLI, `__main__`, packaging entry point, CLI
  tests, `docs/CLI.md`. Use the existing `MyceliumDB` surface; do not edit
  `mycelium/db.py` except for a narrow compatibility shim if required.
- `hunter/db-lifecycle-20261209`: `MyceliumDB` backup/restore/import/verify and
  crash/edge tests. Do not build the CLI.
- `vant/db-readonly-cli-20261209`: Node read-only CLI over `MYCS3` and portable
  shard exports, tests, and a short README section.

Vant lane delivery: `integrations/vant/bin/mycelium-db.js` implements
`inspect`, `search`, `verify`, and `inspect-shards` with `--json` and exit
codes 0/2/3/5. `tests/db_cli_node.test.mjs` covers JSON output, a truncated and
corrupt snapshot, a tampered shard and manifest, missing arguments and files,
and the ranked top hit. The Python package is untouched.

Hunter progress (2026-12-09): `mycelium/db.py` now provides `backup`,
`restore`, `import_portable`, and `verify` with atomic writes, target
validation, stale-WAL removal, and fail-closed checks. `tests/test_db_lifecycle.py`
adds 16 tests (round trip, point-in-time backup, refusal/overwrite, corrupt and
truncated backups, Python and Node `MYCS3` import, bad checksum/delta,
wrong dimension, readonly restrictions, locked target, subprocess crash after
import). `docs/DB.md` and `CHANGELOG.md` are updated. The CLI remains the
other lane's scope.

Scout lane delivery: `python -m mycelium` and the `mycelium` console script
provide `init`, `put`, `put-many`, `get`, `delete`, `search`, `stats`, `export`,
`import`, `backup`, `restore`, and `verify` with `--json`, `mycelium-cli@1`,
and exit codes 0/2/3/4/5. `tests/test_cli.py` covers the full subprocess round
trip, validation, locked DB, corrupt/truncated portable files, conflicts,
JSONL/JSON batches, D4 import, and no research imports. `docs/CLI.md` is the
command contract.

Integration delivery (2026-12-09): T55 is one installed-package surface.
`python -m experiments.db_vslice` crosses create, batch write, get, search,
delete, portable export/import, backup/restore, verify, Python CLI, and Node
CLI on 128x64D records; the receipt is `labs/data/db_vslice_report.json`.
Python suite: 308 passed. Node suite: 75 passed. One-writer, context-managed,
WAL-backed semantics remain the contract; SQL, distributed transactions, and
online rebalancing are still not claimed.

## T56 - Payload-filtered search

Status: done (2026-12-09 night shift).

Make the DB query surface useful for real collections: rank only records whose
payload matches a small JSON predicate. This is a filter, not SQL and not
full-text search; no index pushdown is claimed yet.

Acceptance:

- `MyceliumDB.search(vector, k=..., where=...)` applies the payload predicate
  before returning the top `k` matches; `where=None` keeps today's behavior.
- Supported predicates: scalar equality, `$eq`, `$ne`, `$in`, `$nin`, `$gt`,
  `$gte`, `$lt`, `$lte`, `$exists`, and top-level `$and`/`$or`. Missing fields
  and non-object payloads fail closed; invalid operators raise `ValueError`.
- `python -m mycelium search ... --where JSON` and the installed `mycelium`
  command expose the same filter; invalid JSON or operators exit 2.
- The Node read-only CLI exposes `search --where JSON` for `MYCS3` snapshots and
  portable shards, with the same semantics.
- Tests cover filtering, empty matches, missing fields, malformed filters, and
  the no-filter compatibility path. Docs and the T56 receipt stay honest about
  candidate scanning and approximate-index limits.

Contract landing: `mycelium/filters.py` and `MyceliumDB.search(where=...)` are
on `staging`; `docs/FILTERS.md` is the predicate contract. The lanes below
extend, harden, and port that contract.

Lane split:

- `scout/db-filter-20261209`: Python `MyceliumDB` filter, CLI `--where`, tests,
  docs, and a small filter receipt. Do not touch Node.
- `hunter/db-filter-edge-20261209`: adversarial Python filter cases, malformed
  predicates, missing/non-object payloads, k/filter interactions, and a
  regression report. Do not change the public filter syntax without proposing
  it first.
- `vant/db-filter-node-20261209`: Node `search --where` over `MYCS3` and sharded
  snapshots, JS filter parity tests, and README updates. Do not change Python.

Cloud subagent start tasks hit the workspace usage limit, so the main thread
executed the three lanes sequentially and kept their branch scopes separate.

Do not claim SQL, full-text search, distributed execution, or index pushdown.

Delivery (2026-12-09): payload filters are on `staging`/`main`. Python has
`mycelium/filters.py`, `MyceliumDB.search(where=...)`, and
`search --where` in the CLI. Node has `integrations/vant/lib/payload-filter.js`
and `search FILE|DIR --where` for snapshots and shards. The break hunt fixed an
empty-database crash, Node object identity equality, and Python bool/int
equality. `python -m experiments.filter_receipt` writes
`labs/data/filter_receipt.json`; `labs/reports/T56_FILTER_EDGE.md` records the
attack surface and remaining candidate-scan limits. Python suite 308 passed;
Node 75 passed.

## T57 - Payload-index acceleration

Status: done (2026-12-10).

T56 filters scan every record. Add a local, rebuildable payload index that
turns equality, `$in`, `$exists`, and compatible `$and`/`$or` predicates into a
candidate set, then ranks that set exactly. Unsupported operators keep the
full-scan path.

Acceptance:

- `MyceliumDB.search(..., where=...)` uses the payload index automatically when
  the predicate is supported; results stay identical to the full-scan
  reference.
- `MyceliumDB.plan_filter(where)` reports `index` or `scan`, the candidate
  count, and whether the index was used. `payload_index_stats()` reports the
  built index size.
- The index is rebuilt lazily after puts, deletes, replay, or reopen; it is not
  persisted in the snapshot.
- `python -m mycelium search ... --explain` returns the same plan in JSON and a
  one-line plan in human output.
- Supported: literal equality, `$eq`, `$in`, `$exists`, and `$and`/`$or` whose
  branches are supported. `$ne`, `$nin`, and ordered comparisons fall back to a
  scan. A conservative candidate set is ranked in full before the final
  predicate, so an unsupported sibling condition cannot hide a match.
- Tests cover planner supersets, index/scan parity, mutation invalidation,
  reopen, empty matches, approximate-index databases, and the CLI plan.
- At T57 the index was in-memory and Python-only. T127/T128 added persisted,
  incrementally maintained state; T129 added the binary state and T130 the
  Node index.

Do not claim SQL, full-text search, or distributed execution.

Delivery (2026-12-10): `mycelium/payload_index.py` builds the in-memory index
and conservative planner. `MyceliumKV.payload_candidates`, `nearest(keys=...)`,
`MyceliumDB.plan_filter`, and `payload_index_stats` integrate it. The Python CLI
adds `search --explain`. `tests/test_payload_index.py` covers planner supersets,
index/scan parity, mutation handling, reopen, empty matches, and an `e8ivf`
database. T127 adds persistence and T128 replaces mutation invalidation with
incremental maintenance. `python -m experiments.filter_index_receipt` writes
`labs/data/filter_index_receipt.json`; `labs/reports/T57_INDEX_EDGE.md` records
the conservative-plan bug found and fixed. Python suite 319 passed; Node 75
passed.

## T58 - Keyspace scan and pagination

Status: done (2026-12-10).

The DB can search by vector and filter payloads, but it cannot enumerate a
keyspace. Add a stable key-ordered scan so an operator can list a collection,
page through it, and combine prefix and payload filters without inventing a
vector query.

Acceptance:

- `MyceliumDB.scan(prefix=None, where=None, limit=100, after=None,
  reverse=False, include_vectors=False)` returns a `ScanPage` with `items`,
  `next_after`, and `has_more`.
- Items are sorted by key. `after` is an exclusive key cursor; `reverse=True`
  reverses the order. `prefix` filters by string prefix. `where` uses the
  existing predicate contract and payload-index planner.
- `limit` must be positive. An empty result has `next_after=None` and
  `has_more=False`. `include_vectors=False` leaves `vector` as `None`.
- `python -m mycelium scan PATH [--prefix P] [--where JSON] [--limit N]
  [--after KEY] [--reverse] [--vectors] [--json]` exposes the same scan.
  Invalid JSON or predicates exit 2.
- The Node read-only CLI adds `scan FILE|DIR` with the same prefix, filter,
  limit, after, and reverse semantics for `MYCS3` snapshots and portable shards.
- Tests cover prefix boundaries, pagination, reverse order, empty pages,
  filtered pages, mutation between pages, vectors on/off, and Node parity.
- Docs and a small receipt stay honest about the scan cost and cursor
  semantics; this is not a consistent snapshot or a transaction.

Lane split:

- `scout/t58-scan-20261210`: Python API, CLI, tests, docs, and receipt. Do not
  touch Node.
- `hunter/t58-scan-edge-20261210`: adversarial scan/pagination cases, cursor
  behavior under mutation, and a regression report. Do not change the public
  scan syntax without proposing it first.
- `vant/t58-scan-node-20261210`: Node read-only `scan` over `MYCS3` snapshots
  and portable shards, JS tests, and README updates. Do not change Python.

Do not claim snapshot isolation, transactions, SQL, or a persisted index.


Delivery (2026-12-10): `MyceliumDB.scan` returns `ScanPage` with key-ordered
items, an exclusive `after` cursor, prefix and payload filters, reverse order,
and optional vectors. The Python CLI adds `scan`; the Node CLI adds
`scan FILE|DIR` for `MYCS3` and portable shards. `docs/SCAN.md` records the
cursor and cost contract. `python -m experiments.scan_receipt` writes
`labs/data/scan_receipt.json` and checks Python/Node single and sharded parity.
Python suite 330 passed; Node 81 passed.

## T59 - Ordered and negative payload-index candidates

Status: done (2026-12-10).

T57 accelerated equality, `$in`, and `$exists`, but `$ne`, `$nin`, and ordered
comparisons still scanned. Extend the Python payload index so scalar ordered
and negative predicates narrow candidates before ranking.

Acceptance:

- `PayloadIndex` keeps sorted per-field numeric and string values.
- `candidate_keys` supports `$ne`, `$nin`, `$gt`, `$gte`, `$lt`, and `$lte` on
  scalar operands, composing with equality, membership, existence, and
  `$and`/`$or`.
- Candidate sets remain a superset of real matches; the full predicate is still
  applied before top-k. Non-indexable operands fall back to a scan without
  building the index.
- Tests cover numeric and string ranges, negative operators, missing fields,
  mixed operand kinds, and index/full-scan parity.
- `python -m experiments.range_index_receipt` writes
  `labs/data/range_index_receipt.json`.

Do not add persistence or claim sublinear scan.

Delivery (2026-12-10): `mycelium/payload_index.py` now indexes sorted numeric
and string values and plans `$ne`, `$nin`, `$gt`, `$gte`, `$lt`, and `$lte`.
Non-scalar operands return `mode: "scan"` without building the index.
`docs/FILTERS.md` and the T57 receipt were updated for the new planner.

## T60 - Conditional writes and batch delete

Status: done (2026-12-10).

Add compare-and-set and conditional delete without a separate version column,
plus a one-frame batch delete.

Acceptance:

- `compare_and_set(key, vector, payload=None, *, expected_payload=...,
  expected_vector=..., create=False)` writes only on a match and returns
  whether it wrote. Missing keys require `create=True` and no expected state.
- `delete_if(key, *, expected_payload=..., expected_vector=...)` deletes only
  on a match. Payload equality is JSON-aware; vectors compare exactly against
  decoded storage.
- `delete_many(keys)` deduplicates, ignores missing keys, returns the number
  removed, and writes one `delete_many` WAL frame.
- The Python CLI adds `compare-and-set`, `delete-if`, and `delete-many`. A
  conditional miss is `updated: false` or `deleted: false`, not an error.
- Tests cover create/mismatch, JSON equality, exact vectors, WAL replay,
  read-only rejection, and CLI validation.
- `python -m experiments.conditional_write_receipt` writes
  `labs/data/conditional_write_receipt.json`.

Do not claim multi-key transactions or MVCC.

Delivery (2026-12-10): `mycelium/db.py` adds the three operations;
`mycelium/store/wal.py` adds the `delete_many` frame and replay;
`mycelium/cli.py` exposes them. `docs/CONDITIONAL_WRITES.md` records the
semantics and limits.

## T61 - Node write parity

Status: done (2026-12-10).

The Node CLI could read and search `MYCS3` but not write it. Add single-snapshot
write parity for the Python write surface.

Acceptance:

- `mycelium-db put FILE --key KEY --vector JSON [--payload JSON]` creates or
  replaces a key with a full durable save. `put-many` accepts JSON/JSONL
  batches in one save.
- `delete`, `delete-many`, `compare-and-set`, and `delete-if` mirror the Python
  semantics for single `MYCS3` snapshots.
- A conditional miss leaves the snapshot unchanged and returns `updated: false`
  or `deleted: false`.
- Shard directories stay read-only. Writes require packed-residual-e8.
- E8 base packing pads the final byte when the base bit count is not
  byte-aligned, so dimensions such as 8 write correctly.
- Node tests cover create/replace, delete, batch delete, CAS, delete-if, and
  validation. `python -m experiments.node_write_receipt` writes
  `labs/data/node_write_receipt.json` and verifies Python imports of Node
  writes.

Do not add multi-writer locking or sharded writes.

Delivery (2026-12-10): `integrations/vant/bin/mycelium-db.js` adds the write
commands and full-save path. `encodeVector` pads the E8 base byte. The Node
writer is single-process; shard directories remain read-only.

## T62 - Partial updates and payload merges

Status: done (2026-12-10).

Add a narrow update path for changing part of an existing record without a
caller-side read-modify-write.

Acceptance:

- `MyceliumDB.update(key, vector=..., payload=..., merge_payload=...,
  create=False)` replaces the vector and/or payload.
- `merge_payload` shallow-merges an object; nested objects are replaced.
- A missing key returns `False` unless `create=True`; creating requires a
  vector.
- `payload` and `merge_payload` are mutually exclusive; merging into a
  non-object payload raises `TypeError`.
- The write is a normal `put` WAL record and survives reopen.
- Python CLI `update` supports the same options and reports `updated`.
- Node CLI `update` follows the same merge/create/miss rules for single
  packed-residual-e8 files.
- Receipt `python -m experiments.update_receipt` writes
  `labs/data/update_receipt.json` and checks Node parity.

Delivery (2026-12-10): `MyceliumDB.update` and `_merge_only`; Python and Node
`update`; `docs/UPDATES.md`; tests `tests/test_update.py`,
`tests/test_update_receipt.py`, and Node CLI tests.

## T63 - Prefix deletion and clear

Status: done (2026-12-10).

Add key-range deletion for collection cleanup.

Acceptance:

- `delete_prefix(prefix, limit=None)` deletes matching keys in key order.
- `limit` is a positive integer and selects the smallest keys first.
- `clear()` deletes every key through the same path.
- The selected keys use one `delete_many` WAL frame; no matches write no frame.
- Python and Node CLIs add `delete-prefix` and `clear`.
- Node writes stay single-file, packed-residual-e8, full-save.
- Receipt `python -m experiments.prefix_delete_receipt` writes
  `labs/data/prefix_delete_receipt.json` and checks Python WAL replay plus Node
  parity.

Delivery (2026-12-10): `MyceliumDB.delete_prefix`/`clear`; Python and Node
commands; `docs/PREFIX_DELETE.md`; tests `tests/test_prefix_delete.py`,
`tests/test_prefix_delete_receipt.py`, and Node CLI tests.

## T64 - Batch reads

Status: done (2026-12-10).

Add point-read batching without changing single-key miss behavior.

Acceptance:

- `get_many(keys)` returns `GetItem(key, vector, payload, found)` in input
  order, preserving duplicates.
- Missing keys return `found=False` with null vector and payload.
- Present keys with null payloads return `found=True`.
- Bare strings, bytes, and non-string keys raise `TypeError`.
- Vectors are caller-owned copies; read-only handles are supported.
- Python and Node CLIs add `get-many`; Node adds `get` with exit `3` on a
  missing key.
- Receipt `python -m experiments.get_many_receipt` writes
  `labs/data/get_many_receipt.json` and checks Python/Node vector and payload
  parity.

Delivery (2026-12-10): `GetItem`, `MyceliumDB.get_many`; Python and Node
commands; `docs/READS.md`; tests `tests/test_get_many.py`,
`tests/test_get_many_receipt.py`, and Node CLI tests.


## T65 - Atomic mixed write batches

Status: done (2026-12-10).

Add a single-call batch that can mix puts and deletes without partial state.

Acceptance:

- `MyceliumDB.write_batch(operations)` applies ordered `put` and `delete`
  operations and returns `BatchResult(written, deleted, count)`.
- Puts validate key, vector dimension, and JSON payload before any state
  changes; unknown operations, non-mappings, and bad keys raise before the WAL
  or memory changes.
- A delete of a missing key is a no-op and is not counted. An empty list writes
  no WAL frame.
- The whole batch is one `batch` WAL frame. Replay applies operations in order,
  including compact `put_code` records after the codec is fitted.
- Python CLI `batch` accepts `--file` or `--ops`; Node CLI `batch` accepts
  `--file` and one full-save snapshot write.
- Receipt `python -m experiments.write_batch_receipt` writes
  `labs/data/write_batch_receipt.json` and checks Python replay, Node parity,
  and Python import of the Node result.

Do not claim cross-process transactions or rollback of a committed batch.

Delivery (2026-12-10): `MyceliumKV.write_batch`, `BatchResult`, `MyceliumDB`
facade, Python and Node `batch` commands, `docs/BATCHES.md`, tests
`tests/test_write_batch.py` and `tests/test_write_batch_receipt.py`.


## T66 - Filtered counts and deletion

Status: done (2026-12-10).

Let callers count and clean up a collection by payload without loading every
record into application code.

Acceptance:

- `MyceliumDB.count(where=None)` returns the total or the matching count. It
  validates the filter, uses the payload index when available, and applies the
  full predicate to the candidate set.
- `MyceliumDB.delete_where(where)` deletes matching keys in key order through
  one `delete_many` WAL frame. `where=None` is rejected; no matches write no
  frame.
- Reads work on read-only handles; deletion rejects read-only handles.
- Python CLI adds `count` and `delete-where`; Node adds both for single
  `MYCS3` snapshots with a full save.
- Receipt `python -m experiments.count_delete_where_receipt` writes
  `labs/data/count_delete_where_receipt.json` and checks Python WAL replay,
  Node parity, and Python import of the Node result.

Do not add a persisted secondary index or SQL.

Delivery (2026-12-10): `count`, `delete_where`, `iter_payloads`, Python and
Node commands, `docs/FILTERS.md`, tests
`tests/test_count_delete_where.py` and
`tests/test_count_delete_where_receipt.py`.


## T67 - Filtered payload updates

Status: done (2026-12-10).

Let callers change metadata on a collection without loading every matching
record into application code.

Acceptance:

- `MyceliumDB.update_where(where, payload=...)` replaces payloads and
  `merge_payload=...` shallow-merges them on every match.
- Vectors are preserved. Matching keys are written through one `batch` WAL
  frame.
- `where=None`, both payload options, neither option, a non-object merge, and
  merging into a non-object payload raise before any frame is written.
- No matches write no frame. Read-only handles reject the operation.
- Python CLI adds `update-where`; Node adds `update-where` for single `MYCS3`
  snapshots and replaces payloads in place.
- Receipt `python -m experiments.update_where_receipt` writes
  `labs/data/update_where_receipt.json` and checks Python WAL frames, Node
  parity, and Python import of the Node result.

Do not add vector changes, conditional matching, or cross-process transactions
to this operation.

Delivery (2026-12-10): `update_where`, Python and Node commands,
`MyceliumSnapshot.setPayloadAt`, `docs/UPDATES.md`, tests
`tests/test_update_where.py` and `tests/test_update_where_receipt.py`.


## T68 - Node snapshot creation

Status: done (2026-12-10).

Remove the need for Python to create the first portable snapshot.

Acceptance:

- `mycelium-db init FILE --dim N` creates an empty packed-residual-e8 `MYCS3`
  snapshot and refuses an existing path.
- `--dim` must be a positive multiple of 8.
- `--file BATCH` seeds the snapshot from the existing batch format and fits the
  base center/scale from those vectors.
- The empty form uses unit base scale so later writes still work; a seeded form
  is preferred when representative vectors are available.
- Python `import` and search read the Node-created file; the Node CLI can then
  write to it without Python.
- Receipt `python -m experiments.node_init_receipt` writes
  `labs/data/node_init_receipt.json` and checks Node creation, search, Python
  import of seeded and empty snapshots, and payloads.

Do not add packed-d4 creation to Node or overwrite an existing path.

Delivery (2026-12-10): `MyceliumSnapshot.create`, Node `init`, docs,
`tests/db_cli_node.test.mjs` cases, and
`tests/test_node_init_receipt.py`.


## T69 - Explicit compaction

Status: done (2026-12-10).

Give operators a direct way to fold a WAL into the snapshot and report the
space involved, instead of relying on close or backup.

Acceptance:

- `MyceliumDB.compact()` records WAL bytes, flushes the snapshot, and returns
  `path`, `dim`, `count`, `wal_bytes`, `snapshot_bytes`, and `compacted`.
- A second call reports zero WAL bytes and `compacted: false`.
- Read-only handles reject compaction.
- Python CLI adds `compact`; Node adds `compact` for a single `MYCS3` snapshot,
  which rewrites it with a full durable save and removes any delta sidecar.
- Receipt `python -m experiments.compact_receipt` writes
  `labs/data/compact_receipt.json` and checks WAL removal, Node rewrite, and
  Python import.

Do not add background compaction, WAL truncation policies, or shard-directory
compaction to this operation.

Delivery (2026-12-10): `compact`, Python and Node commands, docs,
`tests/test_compact_command.py`, and `tests/test_compact_receipt.py`.


## T70 - Key-range reads and deletes

Status: done (2026-12-10).

Give ordered keyspace operations an explicit half-open range instead of asking
callers to page or list keys.

Acceptance:

- `MyceliumDB.scan(..., before=...)` applies an exclusive upper key bound in
  both directions; `after` and `before` compose as `(after, before)`.
- `MyceliumDB.delete_range(start=None, end=None)` deletes `[start, end)` in key
  order through one `delete_many` WAL frame. Either bound may be omitted; both
  omitted is an error.
- Non-string bounds, read-only handles, and invalid scans raise before any
  mutation.
- Python CLI adds `delete-range` and `scan --before`; Node mirrors both for
  single `MYCS3` snapshots.
- Receipt `python -m experiments.range_receipt` writes
  `labs/data/range_receipt.json` and checks Python WAL order, Node range
  operations, and Python import.

Do not add range compaction, cross-process locks, or a range-scoped search to
this operation.

Delivery (2026-12-10): `delete_range`, `scan(before=...)`, Python and Node
commands, docs, `tests/test_ranges.py`, and `tests/test_range_receipt.py`.


## T71 - Key-range payload updates

Status: done (2026-12-10).

Apply the existing payload replacement and shallow-merge semantics to a
half-open key interval without listing keys.

Acceptance:

- `MyceliumDB.update_range(start=None, end=None, payload=... |
  merge_payload=...)` updates keys in `[start, end)` and preserves vectors.
- Matching keys commit through one `batch` WAL frame; no matches writes no
  frame. Both bounds omitted is an error.
- The same payload/merge validation as `update_where` applies, including
  non-object merges.
- Python CLI adds `update-range`; Node mirrors it for single `MYCS3` snapshots.
- Receipt `python -m experiments.update_range_receipt` writes
  `labs/data/update_range_receipt.json` and checks Python WAL order, Node
  updates, and Python import.

Do not add range-wide vector replacement, partial payload key deletion, or
background batching to this operation.

Delivery (2026-12-10): `update_range`, Python and Node commands, docs,
`tests/test_update_range.py`, and `tests/test_update_range_receipt.py`.


## T72 - Bounded counts

Status: done (2026-12-10).

Count a keyspace slice without materializing records or adding a scan page.

Acceptance:

- `MyceliumDB.count(where=None, *, prefix=None, after=None, before=None)`
  counts keys matching all supplied bounds. `after` is exclusive lower,
  `before` exclusive upper, `prefix` is a string prefix.
- Key bounds compose with a payload filter using AND.
- Non-string bounds raise before counting.
- Python CLI adds `count --prefix --after --before`; Node mirrors it for single
  `MYCS3` snapshots.
- Receipt `python -m experiments.count_bounds_receipt` writes
  `labs/data/count_bounds_receipt.json` and checks Python, Node, and import
  counts.

Do not add approximate counts, counts across shards, or cursor state.

Delivery (2026-12-10): bounded `count`, Python and Node commands, docs,
`tests/test_count_bounds.py`, and `tests/test_count_bounds_receipt.py`.


## T73 - Sharded bounded counts

Status: done (2026-12-10).

Apply the bounded count contract to the local shard layer without pretending
shards share a query snapshot.

Acceptance:

- `ShardedDB.count(where=None, *, prefix=None, after=None, before=None)`
  counts across every shard with the same bound semantics as `MyceliumDB`.
- Bounds and payload filters compose with AND; non-string bounds raise.
- Node `count` accepts a portable shard directory, returns `kind: "sharded"`
  and `shard_count`, and reports the same counts.
- Portable shards reload through `ShardedDB.load_portable` and keep counts.
- Receipt `python -m experiments.sharded_count_receipt` writes
  `labs/data/sharded_count_receipt.json` and checks Python, Node, and portable
  counts.

Do not add a cross-shard snapshot, approximate counts, or per-shard count
caching.

Delivery (2026-12-10): `ShardedDB.count`, Node shard counting, docs,
`tests/test_sharded_count.py`, and `tests/test_sharded_count_receipt.py`.

- 2026-12-10: T36 production live. `mycelium.creadev.org/api/lanes/receipts`
  and `mycelium-pub.pages.dev/api/lanes/receipts` return `status: "ready"`,
  `kv_bound: true`. `staging.mycelium-pub.pages.dev/api/lanes/receipts` returns
  `status: "degraded"`, `kv_bound: false`; the current Pages UI exposes no
  Preview binding, so staging is isolate-local. Preview is optional. Production
  binding is dashboard-managed under `MYCELIUM_LANE_EDGE_KV`; `wrangler.jsonc`
  is local-preview only. T44 production receipt store is therefore live; the
  remaining item is the real production kill-switch drill.

- 2026-12-10: T44g production receipt smoke. `npm run smoke:edge:prod` passed
  readiness, write, idempotent duplicate, readback, and unknown-id 404 against
  `mycelium.creadev.org`. Baseline kill switch is enabled; `T44h` is the
  disabled-state drill. Report: `labs/reports/T44G_PRODUCTION_RECEIPT_SMOKE.md`.

- 2026-12-10: T44h disabled-state drill. With `LANE_GRID_ENABLED=false` in
  production, readiness returned `disabled`, receipt writes returned `503`,
  and existing receipt reads still returned `200`. The script now polls through
  Pages' brief old-isolate window after a redeploy. Restore the variable and
  rerun with `EXPECT=enabled`.

- 2026-12-10: T44h restore check. After removing the production override,
  `EXPECT=enabled npm run drill:edge:kill` passed (`status: ready`) and
  `npm run smoke:edge:prod` passed write/idempotency/readback/404. T44 closes.

- 2026-12-10: Planning docs added. `PRD_ENGINE.md` defines the shared Rust core
  and phased migration; `PRD_RUNTIMES.md` covers packaging, local/server/
  serverless, and sharding; `PRD_FEATURES.md` covers differentiated features.
  No implementation started. Phase 0 is the next engine step.

- 2026-12-10: Compatibility and serverless-write PRDs added.
  `PRD_COMPATIBILITY.md` defines SQL/dialect levels and the AWS target order;
  `PRD_SERVERLESS_WRITES.md` lays out the managed single-writer decision table.
  No implementation started.

- 2026-12-10: PRDs made agent-ready. Added `PRD_INDEX.md` (order, gates, first
  action) and `PRD_TEMPLATE.md` (required structure). Added `PRD_SQLITE.md` as a
  separate lane; ADR-49 records that Supabase-style HTTP is stage 2 and SQLite
  is not a phase of Postgres compatibility. No implementation started.

- 2026-12-10: Repo layout PRD added. `PRD_REPO.md` defines the monorepo target:
  `crates/` for the Rust engine and bindings, `js/` for npm packages, `web/` as
  the Cloudflare Pages root with `web/dist` output and `web/functions`, `sql/`
  for dialect corpora, and OSS readiness. No files moved yet; the web cutover
  needs a Pages dashboard window.

## T74 - Base-E8 snapshots across runtimes

`PackedE8Codec` already beat D4 at equal bytes, but it could not appear in a
portable snapshot and Node could not read it. This task closes that gap without
changing the default lane.

- `mycelium/store/codecs.py` registers `packed-e8`; `make_codec` and
  `codec_from_metadata` rebuild its 8D center/scale layout.
- `MyceliumKV.flush`/`load` and `export_snapshot` write and restore the base-E8
  manifest shape, including the empty-snapshot path.
- `shared/codec-core.js` adds `e8BaseCodecFromManifest`, `encodeE8Base`,
  `decodeE8Base`, and `decodeE8BaseInto`.
- Node `mycelium-snapshot.js` dispatches `packed-e8` for reads. Writes stay
  `packed-residual-e8`.
- `crates/mycelium-core/src/wasm.rs` adds `WasmE8Base`, `encode_e8_base`, and
  `decode_e8_base`.
- Golden fixtures: `packed_e8_base.json` and `packed_e8_base.mycs`; Node tests
  compare exact code bytes and decoded float32 bytes against Python.
- Verification: 493 Python native / 484 fallback, 151 Node, Rust workspace
  tests, and the WASM check all pass.


## T75 - Release version gate and PyPI OIDC workflow

The release surfaces could drift independently: `pyproject.toml`,
`mycelium/__init__.py`, the Cargo workspace, and `package.json` all carry
`0.1.0`, and a tag had no machine check. This task adds the missing gate and the
publish lane without a long-lived registry token.

- `scripts/check_release.py` compares all four version surfaces and rejects a
  `v*` tag that does not equal the packaged version.
- `test.yml` runs the gate on every Python job.
- `.github/workflows/release.yml` builds the `mycelium-db` sdist/wheel with
  `build` + `twine check`, builds `mycelium-db-native` abi3 wheels on Linux,
  macOS, and Windows with `maturin-action`, and publishes both through
  `pypa/gh-action-pypi-publish` with `id-token: write` and the `pypi`
  environment.
- A `workflow_dispatch` defaults to `dry_run: true`, which builds and uploads
  workflow artifacts but does not publish. A `v*` tag or `dry_run: false`
  publishes.
- The first PyPI upload stays manual: create both projects and register the
  Trusted Publisher before the OIDC lane can run.

Verification: `python scripts/check_release.py`, `python -m build` +
`twine check`, and a local `maturin build` all pass. The workflow YAML parses;
the registry publish itself is not exercised without the PyPI bootstrap.

## 2026-12-12 - 0.2.0 release prep (T119)

- Bumped `pyproject.toml`, `mycelium/__init__.py`, `Cargo.toml`,
  `crates/mycelium-core/pyproject.toml`, `package.json`, and
  `package-lock.json` to `0.2.0`.
- Moved `[Unreleased]` to `[0.2.0] - 2026-12-12` and added T115-T118.
- Updated the PRD, README, HUMANS, DEPLOY, AGENTS, marketing copy, and the
  generated site to the 0.2.0 release.
- Local gates: 759 Python passed, 9 skipped; 238 Node passed; sidecar 27
  passed; conformance 123/123; docs links clean; `git diff --check` clean.
- `scripts/check_published.py --expected 0.1.0` confirmed all four registries
  were at the 0.1.0 bootstrap before the bump.
- Dry run `48934381562` was green. Tag `v0.2.0` was pushed at commit `74b6e31`.
- Release run `48934572916`: the first attempt published native PyPI and
  crates.io, then failed pure PyPI (`403`) and npm (`404`) because their
  trusted publishers were not active. After the `mycelium-db` settings were
  fixed, `gh run rerun 48934572916 --failed` published both. All four public
  projects now report 0.2.0; npm and both PyPI projects carry provenance.
- Report: `labs/reports/T119_RELEASE.md`.
- Vant `axolotl` `4aa02c1` is installed at `/workspace/project/vant` (not
  `/tmp`). The Hypha brain was restored from the committed stone (22/22 files)
  and updated for 0.2.0. The refreshed stone is
  `horcrux/hypha-p_mycelium-lattice-2026.svg`, SHA-256
  `053717928c4c754e4e5ada6d5c5255c350952291ed93842f7dd892ff60b1a10e`.

## 2026-12-12 - Format and API hardening (T118)

- Format readers now raise `ValueError` for malformed input instead of leaking
  `zlib.error`, `struct.error`, `UnicodeDecodeError`, or `IndexError`.
- `MYCS3` and `MYCS4` validate manifest ranges, key/payload lengths, unique
  keys, and code width before decoding. `MYCD3` validates op, lengths, CRC,
  UTF-8, and JSON per record.
- Node `parseMycs4()` matches the manifest range and duplicate-key checks.
- HTTP rejects negative/non-integer/oversized `Content-Length`, caps `k`,
  `limit`, `max_rows`, and transaction operations at 1000, and rejects unknown
  boolean query values.
- New `tests/test_format_hardening.py`: negative corpus plus 120 seeded
  mutations per format (seed `20261212`). New HTTP limit and scope tests.
- `labs/reports/conformance_phase0.json` regenerated for the normalized zlib
  error message.
- Suite: 759 Python passed, 9 skipped; 238 Node passed; conformance 123/123.
- Report: `labs/reports/T118_HARDENING.md`.

## 2026-12-12 - MYCS4 generic codec descriptor (T117)

- `MYCS4` manifests now carry an optional `codec_descriptor`:
  `{id, version, params, digest}`. `params` holds decode parameters without the
  fit arrays; `digest` is SHA-256 over the same canonical JSON as
  `content_hash`.
- `codec_registry.codec_descriptor()` builds the object;
  `validate_codec_descriptor()` rejects an unknown id, unsupported version, bad
  digest, or a mismatch with `codec`, `dim`, `code_nbytes`, `n_blocks`, `bits`,
  `base_bits`, or `residual_bits`.
- `MYCS3` is unchanged. Legacy `MYCS4` files without the descriptor still read
  through the string `codec` field.
- Node `validateCodecDescriptor()` and `normalizeCodecId()` validate the same
  shape; `parseMycs4()` and the browser range reader call them.
- Tests: 7 new Python cases cover descriptor round-trips for all four codecs,
  unknown id, digest mismatch, dim mismatch, scalar-int8 MYCS4, and the frozen
  MYCS3 manifest; 1 new Node test covers the validation matrix.
- Suite: 747 Python passed, 9 skipped; 238 Node passed.

## 2026-12-12 - Change-feed checkpoints and rotation (T116)

- `ChangeFeed` now rotates into `<feed>.NNNNNN` segments with a SHA-256
  `<feed>.manifest.json`, verifies segment checksums and sequence continuity,
  rebuilds a manifest after a crash, and prunes the oldest segments.
- Per-consumer checkpoints live under `<feed>.checkpoints/<consumer>.json` and
  are written atomically. `read_new()` advances after a successful read;
  `follow()` yields bounded batches and can skip advancement for at-least-once
  processing.
- CLI: `changes --consumer NAME --checkpoint`, `--follow --max-polls/--interval`,
  `--no-save`, `--verify`, and `--prune-keep N`.
- `MyceliumDB.open(change_log=feed)` accepts a configured `ChangeFeed` instance,
  so rotation is set once at open.
- Tests: 9 new in `tests/test_changefeed.py` cover checkpoint resume, at-least-
  once replay, rotation by records and bytes, orphan recovery, tamper detection,
  prune, manifest rebuild, bounded follow, configured feeds, and the CLI.

## 2026-12-12 - Remote replication over HTTP (T115)

- `HttpReplicationTarget` in `mycelium/replication.py` targets the JSON HTTP API:
  it reads records with `vectors=1`, compares in memory, and applies bounded
  batches through `POST /v1/collections/{name}/transaction`.
- `replicate()` gains `start_after`, `expected_count`, and
  `expected_fit_sha256`. Operations apply in key order; `ReplicationError`
  carries `resume_after`, and `ReplicationConflict` reports a changed target.
- CLI `replicate --target-url` reads the token from `--target-token-file` or
  `--target-token-env` (default `MYCELIUM_REPLICATION_TOKEN`); `--after`
  resumes. The source must be local; the target may be local or HTTP.
- Tests: `tests/test_replication_http.py` (5 tests) covers round-trip,
  idempotence, dry-run, keep-extra, scoped-token 403, dimension mismatch,
  guards, resume, interruption recovery, and the CLI.
- Suite: 731 Python passed, 9 skipped.

## 2026-12-12 - Session rehydration and brain refresh

- A new Cloud Canvas session absorbed `staging` at `8f124eb` after the previous
  workspace crashed. The environment was rebuilt with
  `pip install -e ".[dev,experiments]"`, `npm ci`, and Debian's Rust 1.85.1.
  Verified: 726 Python passed / 9 skipped, 237 Node passed, 18 Rust passed,
  and `check_release`, `check_docs`, `check:package`, and `check_published`
  all green.
- Vant was installed from `dhaupin/vant` (`axolotl`) at
  `/workspace/project/vant`; the Hypha brain was restored from the committed
  stone and updated for T106-T114.
- The horcrux was re-cut on 2026-12-12. `horcrux/README.md` carries the new
  SHA-256 and the 726 / 237 / 18 counts. Restore round-trip: 22/22 brain files
  landed, 0 refused.
- crates.io: the 0.1.0 bootstrap token was revoked and the crate now requires
  Trusted Publishing for all new versions. The release lane already exchanges a
  short-lived token with `rust-lang/crates-io-auth-action`; confirm the
  repository/workflow/environment triple before tagging 0.2.0.
- No product code changed in this pass.

## 2026-12-12 - Community store and browser arena (C1/B1)

- C1: `experiments/community_store.py` writes 25 community records to
  MyceliumDB, exports a public `MYCS3` snapshot, and writes a checksummed
  pointer and receipt. `web/dist/community.html` reads it through
  `community-reader.mjs`; stale pointers, tampered bytes, and non-public lanes
  fail closed. Roster and vote records are empty.
- B1: `web/dist/bench.html` runs six fixed workloads at 1k/10k/100k/1M rows in
  a Web Worker. Results are `field`, p50/p95/p99 and QPS are reported, and the
  1M tier fails closed above a 512 MiB estimate with
  `memory_budget_exceeded`.
- `labs/data/browser_bench_example.json` is the committed 1k example.
  `export_snapshot` and `export_portable` accept `created` so regenerated
  snapshots are byte-stable.
- Receipts: `labs/reports/C1_COMMUNITY_STORE.md` and
  `labs/reports/B1_BROWSER_BENCH.md`.
- Full suite after merging the T80 visibility fixes: 578 Python passed, 9
  skipped; 216 Node passed.

## 2026-12-12 - Lane-level public/private scope (T80)

- Visibility is lane-level: `LaneSpec` now carries `SearchSpec` (policy,
  candidate budget, nprobe, rerank) and `visibility`. Default flat search and
  public scope are omitted from canonical JSON, so existing public codec-only
  hashes do not move. Private lane ids end in `.private`; non-default search
  adds `.search-v1-<policy>-c<budget>-n<nprobe>-r<rerank>`.
- Store, `MYCS3`, reader, DB stats, CLI, and sharding use `lane_visibility` and
  `--lane-visibility` / `--release-lane`. A private lane is readable and
  writable locally but portable export fails closed until release.
- Python and `web/functions/api/lanes/validate.js` now canonicalize nested
  `search` objects recursively and agree on hashes and lane ids. Tests:
  `tests/test_lane_visibility.py`, `tests/test_lane_spec.py`,
  `tests/lane_edge.test.mjs`.
- Full suite: 559 Python passed, 9 skipped; 198 Node passed; conformance
  `parity` 123/123. Golden corpus regenerated for the `lane_visibility` field.

## 2026-12-12 - Docs/root truth sweep (T81)

- Lane visibility is now documented as lane-level across `PRD.md`,
  `PRD_FEATURES.md`, `PRD_INDEX.md`, `PRD_ENGINE.md`, `PRD_RUNTIMES.md`,
  `PRD_SCALE.md`, `USER_FLOWS.md`, `GLOSSARY.md`, `DECISIONS.md` (ADR-54),
  `docs/LANES.md`, `docs/PROMOTION.md`, `docs/MIGRATION.md`,
  `docs/SUCCESSION.md`, `docs/CLI.md`, and `docs/PACKAGE.md`.
- Removed unsupported claims: user-authored lanes default to private, a released
  export carries a released `LaneSpec` hash, and `SearchSpec` drives runtime
  search. The truth is public-by-default, release is per export, and
  `SearchSpec` is identity/validation metadata until a query planner lands.
- Root docs now list `SearchSpec` as part of the public package surface and use
  the current 559 Python / 198 Node test counts and T80 task range.

## 2026-12-11 - Publishing and browser benchmark design

- Phone npm lane: `scripts/ship-from-download.cjs` stages a GitHub zip download
  in Termux, installs runtime deps only, and publishes `mycelium-db`. The
  `prepublishOnly` gate is `scripts/check-npm-package.cjs`. Tests cover token
  handling, refusals, staging, and cleanup.
- Publishing guide: `docs/PUBLISHING.md` covers npm, PyPI, crates, token scopes,
  Trusted Publishers, and first uploads. `labs/reports/first-publish.md` links
  it.
- Name check: `mycelium-db` is available on npm, PyPI, and crates.io, so the
  Cargo package now uses that name too. PyPI `mycelium-core` belongs to
  `giskard09` and is not ours; the native wheel is `mycelium-db-native`.
  crates.io `mycelium-core` is taken by an unrelated 2019 crate. The library
  crate remains `mycelium_core`.
- Browser benchmark arena: B1 is design-only. Fixed local workloads, Web
  Worker, opt-in aggregate field reports, no raw vectors or identifiers, and no
  automatic upload. Controlled scale evidence remains S1/S2.

## 2026-12-11 - WAL repair is reported (issue #41)

- `read_records(repair=True, report=...)` reports `truncated_bytes`,
  `dropped_frames`, and the affected `keys`; `MyceliumKV.load` exposes it as
  `store.wal_repair`.
- `MyceliumDB.stats()` and `verify()` carry `wal.repaired`; `verify()` returns
  `ok: false` and `degraded: true` until `acknowledge_repair()`. A clean log
  reports `repaired: null`.
- Pin: `tests/test_wal.py::test_corrupt_middle_frame_reports_repair` corrupts
  frame 3 of six, asserts `truncated_bytes: 120` / `dropped_frames: 3`, and
  fails on `staging`. Report: `labs/reports/WAL_REPAIR_VISIBLE_2026-12-11.md`.

## 2026-12-12 - Public release surface (T120)

- Added `/releases` with 0.2.0 registry links, provenance, 0.1.0 bootstrap
  history, and the verify commands. Linked it from the nav and footer.
- Replaced the homepage "Not yet" line that still called replication a future
  feature. It now names the shipped HTTP API, SQL, branches, backups,
  transactions, replication, and vector shards.
- Labeled the lane leaderboard's evidence as measured with code 0.1.0, so the
  old measurement is not read as a 0.2.0 result.
- Rebuilt `web/dist`; sitemap now includes `/releases`. Web contract tests:
  42 passed.

## 2026-12-12 - Session recovery from the crashed workspace

- The repo was intact at `86dc1cc`; the crashed session's uncommitted S2, S5,
  and query-path work was replayed from the conversation event log and
  re-verified here.
- S2 service baselines were regenerated on the same host and corpus
  (`sha256 dd6f0a6e...ca5984`): pgvector 1.0.0 IVFFlat 0.9728 at 4.53 ms,
  pgvector HNSW 0.9752 at 5.39 ms, Qdrant 1.20.3 0.9668 at 1.14 ms.
- S5 was rerun: 11/11 scenarios, 600 fuzz cases, 546 cycles / 41,770
  operations, 0 errors.
- The SIFT1M warm run that killed the prior sandbox was at 9.0 GB RSS on a
  15 GB host when the session died; `/tmp` had 41 GB free at the time. Cause is
  not confirmed, but memory pressure is the leading suspect, not disk. Treat
  1M E8-IVF as memory-bound: cap the process, sample RSS, and run it outside
  the agent sandbox.

## 2026-12-12 - Query path: persist the index and warm it at open

- `MyceliumKV.flush()` now persists index arrays for compact snapshots too, and
  `load()` reuses them instead of paying a lazy first-search build.
- `MyceliumDB.warm_index()` and `MyceliumDB(..., warm_index=True)` build the
  configured index, flush it, and `stats()["index_ready"]` reports the state.
- CLI `mycelium warm-index PATH`; `experiments.scale_run --warm-index --reopen`
  records `index_warm_s`, `index_ready`, `reopen_s`, and
  `reopen_first_search_ms`.
- 100k x 64D synthetic E8-IVF, pure Python: build 56.6 s, warm 20.5 s, reopen
  7.56 s, first search 3.97 ms with no lazy build, p50 3.63 ms, 274 QPS.
  5k x 16D smoke: warm 0.72 s, reopen 0.13 s, first search 0.38 ms.
- Tests: `tests/test_index_persistence.py` and the CLI warm-index test. The
  SIFT1M E8-IVF warm run remains open; the crashed session reached ~9 GB RSS.

## 2026-12-12 - S5 reliability slice: fault injection, fuzz, 60 s soak

- Added `experiments/reliability.py` and `labs/reports/S5_RELIABILITY.md`.
  11/11 fault scenarios passed: crash replay, torn WAL repair, snapshot
  truncation/bitflip, MYCS3 truncation/checksum, MYCS4 CRC, atomic backup
  replace failure, second writer, stale-WAL restore, and corrupt restore.
- Fuzzed 200 cases each for MYCS3, MYCS4, and WAL with 0 non-`ValueError`
  outcomes. MYCS3 rejected 200/200; MYCS4 rejected 199/200 (one mutation landed
  in unchecksummed reserved header padding); WAL opened 200/200 because frames
  have no checksum. That is recorded as a limitation.
- Ran a 60 s soak: 546 cycles, 41,770 operations, 0 errors, `verify()` true,
  p50 14.61 ms, p99 650.72 ms, RSS 47.1 -> 75.0 MB. The 24 h soak remains.
- Found and fixed a real break: a bit-flipped compressed `.npz` leaked
  `zlib.error` from `MyceliumDB.open()`. `mycelium/store/kv.py` now wraps
  `zlib.error` as `ValueError`; regression test added.
- Added `tests/test_reliability.py` for the bounded slice.

## 2026-12-12 - S2 first slice: external baselines on SIFT1M

- Added `experiments/baselines.py` with a disjoint tuning/evaluation split and
  published all tuning trials in `labs/data/s2_baselines.json`.
- Ran FAISS 1.16.1 flat, IVF-Flat, IVF-PQ at 16/64/128 bytes, and HNSW on
  1M x 128D SIFT1M. FAISS flat is 6.7x faster than Mycelium flat at the same
  recall; Mycelium's snapshot is 3.4x smaller.
- Mycelium E8-IVF at nprobe 8 reaches 0.9962 recall but p50 156 ms, a 224 s
  cold first build, and 7.7 GB RSS. Chunked decoded storage cut RSS from
  9.9 GB. The query path is the gap, not the codec.
- Added `/scale` with the table, method, negative results, and reproduce
  commands; linked it from the lane page and footer.
- `experiments/scale_run.py` now warms one query and records `warmup_ms`.
  `D4IVFPQIndex` stores decoded vectors in chunks instead of one object per
  row; E8-IVF RSS fell from 9.9 GB to 7.7 GB. The 224 s lazy first build
  remains.
- Started the Docker daemon (`sudo dockerd`) and ran pgvector 1.0.0 IVFFlat/HNSW
  and Qdrant 1.20.3 HNSW in local containers. Qdrant reaches 0.9668 recall at
  1.14 ms p50 and 880 QPS; pgvector reaches 0.973-0.975 at 4.53-5.39 ms; both
  are 29-137x faster than Mycelium E8-IVF. S2 is done.
- pgvector HNSW needs `--shm-size=4g`; the default 64 MiB `/dev/shm` fails with
  `DiskFull`. The harness and report record the command.

## 2026-12-12 - T121: 1M memory, reopen, S3/S5 slices

- Fixed the 1M crash path. `experiments/scale_run.py` deletes the build database
  and runs `gc.collect()` before `--reopen`; `close()` alone does not free index
  arrays. The observed RSS drops from 10.4 GB to 2.68 GB at reopen.
- `D4IVFPQIndex` decodes in bounded chunks, gathers candidate rows only, and
  stores E8 codes as `int32`; decoded chunks are `float32`.
  `MyceliumKV._ensure_index` uses a no-copy matrix path. `scale_run` adds
  `--max-rss-mb` and `code_scan_bytes`.
- SIFT1M 1M x 128D, `e8ivf`, `nprobe=8`, `--warm-index --reopen`: recall
  0.99799, p50 87.87 ms, p99 146.04 ms, 9.98 QPS, 10,415.8 MB peak RSS,
  241.8 MB snapshot, 105.6 s reopen. Report: `labs/reports/T121_MEMORY.md`.
- S3 bounded slice: 200k SIFT1M subset, 4 key-hash shards, recall 1.0000,
  p50 17.32 ms, 58.91 QPS, 2.12 GB RSS. Bytes/query equals the full snapshot
  because key-hash fanout reads every shard and `MYCS3` packs keys/payloads into
  the manifest. Report: `labs/reports/S3_SHARDS.md`.
- S5: the soak runner samples RSS, emits window summaries, and aborts at
  `--max-rss-mb`. 60 s slice: 546 cycles, 41,770 operations, `verify()` true,
  RSS 46.4 -> 77.6 MB, 0 soak errors. MYCS4 fuzz is 200/200 rejected after
  reserved header bytes became a validated zero field (ADR-55).
- Added `experiments/range_read_receipt.py`: a 2,000-record MYCS4 read fetches
  2,022 of 128,856 bytes (1.57%) in 8 range requests.
- The 24-hour soak and 10M run still need a durable host. The Python compact
  codec is the build bottleneck without the native wheel (~1.07 ms/vector).

## 2026-12-12 - S3a/S3b: streaming loader and MYCS4 vector fanout

- Added `experiments/stream_scale.py`: fixed 4,096-row synthetic blocks, HDF5
  chunk reads, one shard built and closed at a time, chunked exact top-k, and
  a `mycelium-scale-run@1` receipt that `experiments/scale_contract.py`
  validates. `--max-rss-mb` writes a failure receipt instead of being OOM-killed.
- 20k SIFT1M subset, 4 shards, `e8ivf`, `nprobe=8`, compact, warm: recall
  0.9970, p50 1.75 ms, 568.4 QPS, 127.1 MB RSS, 5.0 MB snapshot. This is a
  bounded smoke, not the 10M gate. Receipt: `labs/data/stream_scale_smoke.json`.
- Added MYCS4 shard export to `ShardedDB` and `VectorShardedDB`, plus
  `VectorShardedRemote`: open reads headers/manifests only; a query probes
  `nprobe` shards, reads each probed shard's code section once, and fetches
  keys/payloads only for the local top-k.
- 2,000 x 64D, 4 shards, compact, 100 queries: nprobe 1/2/4 reads
  18.1/36.1/71.9% of snapshot bytes at 0.396/0.672/0.996 recall. Receipt:
  `labs/data/vector_fanout_receipt.json`; report: `labs/reports/S3_STREAM.md`.
- Node parity: `VectorShardedRemote`/`routeVectorShards` in
  `integrations/vant/lib/mycelium-range.js`; `tests/vector_fanout_node.test.mjs`
  serves the Python export over HTTP and matches the Python top-k.
- The 10M run still needs a host with enough RAM and a native wheel. The
  streaming path bounds the working set to one shard plus one batch; it does
  not make the 10M build fast without the native codec.

## 2026-12-12 - Token-scoped remote MYCS4 access (T122)

- Added `mycelium/snapshot_server.py`: `SnapshotServer` serves named `MYCS4`
  files read-only with `HEAD`, single `Range`, `ETag`/`If-Match`, `416`, and
  CORS `Content-Range`/`ETag`/`Accept-Ranges` exposure. No database is opened.
- Auth reuses the JSON API model: `token` is admin; `api_keys` carry
  `read|write|admin` scopes. `snapshot_acl` restricts a non-admin token to
  named snapshots; an unlisted non-admin token gets `403`, admin bypasses. An
  open server (no token/key) acts as admin.
- Client: `HttpRangeSource`/`RemoteSnapshot.open` accept `token=`. CLI
  `remote-info`/`remote-record` add `--token-file` and `--token-env`
  (default `MYCELIUM_REMOTE_TOKEN`). Node `HttpRangeSource`, `RemoteMycs4`, and
  `VectorShardedRemote` accept `token`; an explicit header wins.
- CLI: `serve-snapshots --snapshot NAME=PATH [--snapshot-dir DIR]
  [--snapshot-allow TOKEN=NAME,...] [--api-key TOKEN:scope] [--token ADMIN]`.
- Tests: `tests/test_snapshot_server.py` (8 cases) plus a Node bearer-token
  case in `tests/mycelium_range_node.test.mjs`. Docs: `docs/REMOTE.md` and a
  pointer in `docs/HTTP_API.md`. Report: `labs/reports/T122_REMOTE_TOKENS.md`.
- Receipt: `python -m experiments.remote_token_receipt --count 2000` reads
  2,022 of 128,856 bytes (1.57%) in 8 requests with `401`/`403`/`200` auth
  checks; `labs/data/remote_token_receipt.json`.
- Limits: one range per request, no TLS/expiry/per-record ACLs, ETag is
  size+mtime not a content digest.

## 2026-12-12 - Resumable long soak (S5b)

- `experiments.reliability` adds `--soak-dir` (persistent `soak.npz`,
  `soak-state.json`, `soak-latencies.npy`), `--resume`, `--checkpoint-interval`,
  `--segment-seconds`, and `--retain-cycles`.
- `--soak-seconds` is the cumulative active target; `cumulative_seconds` excludes
  inter-segment gaps and `wall_seconds` includes them. A killed segment is
  recorded as `unclean`; a torn WAL tail is recorded in `wal_repairs` and
  acknowledged before the final verify.
- `--retain-cycles N` deletes cycle `current - N - 1` after each cycle. The soak
  adds 15 net keys per cycle, so an unbounded 24 h run would exhaust memory.
  The 24 h command uses `--retain-cycles 100` (about 1,500 keys).
- `--segment-seconds` stops one CI invocation cleanly with
  `complete=false, reason=segment`; the next `--resume` continues.
- Tests: `tests/test_reliability.py` now has 9 cases, including clean resume,
  crash/unclean resume, segment stop, bounded retention, and the missing
  `--soak-dir` error. Manual `kill -9` test: 83-cycle unclean segment + 157-cycle
  resume, 0 errors, `verify_ok` true.
- Runbook: `docs/SOAK.md`. Host facts: GitHub-hosted jobs cap at 6 h;
  self-hosted jobs cap at 5 days. Free Oracle A1 is the Ampere Altra Arm shape
  (up to 4 OCPU / 24 GB). Public-repo standard runners do not charge minutes.
- Limits: a hard kill loses at most one checkpoint interval of active time; a
  crash may leave no torn WAL, so `wal_repairs` can be empty. The 24 h gate
  still needs a 24+ GB host; this sandbox is not it.

## 2026-12-12 - T123: query-path v1 native f32 IVF scan

- `nearest_l2_f32` and `nearest_l2_subset_f32` in the PyO3 binding scan
  `float32` rows without upcasting or gathering. The subset call returns
  positions into `ids`, so the IVF path reads only the probed lists.
- The x86_64 kernel uses AVX2/FMA when the CPU reports both; otherwise the
  scalar kernel is used. Rayon parallelizes rows, and `select_nth_unstable_by`
  keeps top-k selection bounded. Python remains the fallback when native is
  absent.
- `D4IVFPQIndex` caches per-cell `int64` id arrays, invalidates them on
  `add`/`fit`/`load_state`, scans decoded chunks chunk by chunk, and records
  `last_timing` (`scan_ms`, `rerank_ms`, `total_ms`). `scale_run` records the
  mean breakdown as `query_breakdown_ms`.
- SIFT1M 1M x 128D, `e8ivf`, `nprobe=8`, `candidates=300`, compact,
  `--warm-index --reopen`, 200 queries: recall@10 0.99849, p50 13.48 ms,
  p95 20.25 ms, p99 23.00 ms, 65.7 QPS, 9,622.9 MB peak. Baseline T121 was
  87.87 ms p50 and 9.98 QPS.
- Reproduce:
  `python3 experiments/scale_run.py --corpus sift1m --data-dir /workspace/data/sift-128-euclidean.hdf5 --queries 200 --index e8ivf --nprobe 8 --compact --warm-index --reopen --max-rss-mb 12288 --path /tmp/t123_1m.db --out labs/data/t123_1m.json`
  with `MYCELIUM_NATIVE=on`.
- Receipt: `labs/data/t123_1m.json`; report:
  `labs/reports/T123_QUERY_FAST_PATH.md`.
- Limits: the measured host is 4-core x86_64; aarch64 uses the scalar fallback
  until a NEON kernel exists. p99 missed the PRD 20 ms gate by 3 ms at T123; T164 later measured 6.65 ms on 0.3.0.
- T124 fixes the shadow mismatch: Python's parity repair now uses stable
  coordinate order, matching native and Node. Full `MYCELIUM_NATIVE=shadow` is
  green (831 passed).

## 2026-12-12 - T124: E8 parity-tie shadow fix

- The shadow failure was a deterministic tie, not numeric drift. The soak
  vector clipped two coordinates to `-31`; parity repair must adjust one. Python
  used an unstable `np.argsort`, while native and Node choose the lower
  coordinate index.
- `PackedE8Codec._quantize_block` now calls
  `np.argsort(-np.abs(units), kind="stable")`, so Python, native, and Node
  produce the same bytes for this vector.
- Regression tests: `tests/test_native_bridge.py` pins the Python bytes and
  checks native equality; `tests/codec_golden.test.mjs` pins Node bytes.
- Full `MYCELIUM_NATIVE=shadow`: 831 passed.

## 2026-12-12 - T125: AArch64 NEON f32 scan

- Added `l2_f32_neon` for `target_arch = "aarch64"` with four-lane
  `vsubq_f32`/`vmlaq_f32` accumulation and a scalar tail.
- `l2_kernel()` selects NEON on AArch64, AVX2/FMA on x86_64, and the scalar
  fallback elsewhere.
- Evidence: `cargo check --target aarch64-unknown-linux-gnu --features python`
  clean; `cargo test --workspace` pass; ARM CI run `49024576161` passed
  `native-python` and the aarch64 wheel.
- No aarch64 latency claim yet. Report: `labs/reports/T125_AARCH64_NEON.md`.

## 2026-12-12 - S4e: shared read-only replica snapshots

- `HttpReplicaCluster(preload=True)` is the default on POSIX with `fork`: the
  parent opens and optionally warms one read-only database, then forks workers
  that inherit the arrays. `preload=False` / `--no-preload` keeps the older
  per-worker open path. `--warm-index` warms the parent before fork.
- Memory evidence: 100k x 64D, four workers, warmed index, total PSS 286.4 MB
  preloaded versus 916.6 MB per-worker (630.2 MB, 68.8% saved). RSS is not used
  because shared pages appear in every process. Receipt:
  `labs/data/s4_replica_memory.json`; report: `labs/reports/S4_REPLICAS.md`.
- Tests: `tests/test_http_replicas.py` covers preload and per-worker modes.
  The preload path is POSIX/fork-only; other platforms fall back to per-worker
  opens.
## 2026-12-12 - T133: native int8 quantizer

- `quantize_i8_f32` in `crates/mycelium-core/src/python.rs` computes the
  per-dimension max in a Rayon reduction and quantizes in a second parallel
  pass. It writes the int8 output directly and uses round-ties-to-even, so the
  bytes and scales match `np.rint`.
- `native.supports_i8_quantize()` / `native.quantize_i8()` expose the kernel;
  `shadow` compares q8 bytes and scales, `off` falls back to NumPy.
  `D4IVFPQIndex._ensure_q8()` uses it when present.
- 1M x 128: native 0.256 s / 122.2 MB transient RSS; NumPy 0.323 s / 976.4 MB.
  `reopen_first_search_ms` falls from 466.9 ms to 392.0 ms. The full run stays
  at recall 0.998492, p50 5.14 ms, p99 9.23 ms, 179.2 QPS, 9,734 MB peak RSS.
- Reproduce: `python experiments/q8_quantize.py --path /tmp/t133_q8.db
  --mode native --out labs/data/t133_quantize_native.json` and the same with
  `--mode numpy`.
- Tests: `tests/test_native_bridge.py` checks exact q8/scale parity, a zero
  column, and mode behavior; `tests/test_ivf.py` keeps the q8-vs-f32 scan test.
- Limit: the q8 view is still derived and not persisted; a cold reopen pays the
  build. Persisting it adds 128 MB to the snapshot and needs a format decision.

## 2026-12-12 - T134: SQL aggregates and grouping surface

- The recovered single-table SQL executor supports `count`, `sum`, `avg`,
  `min`, `max`, `count(*)`, `DISTINCT` aggregate arguments, `GROUP BY`, and
  `HAVING` (including select aliases). Non-aggregate columns must appear in
  `GROUP BY` (SQLSTATE `42803`); aggregate queries cannot use vector ordering;
  empty input gives `count = 0` and `NULL` for the other aggregates.
- `docs/SQL.md` now lists the grammar and grouped example instead of claiming
  aggregates are unsupported. `labs/PRD_COMPATIBILITY.md` marks the L1
  aggregate/group-by slice done for the single-table surface; online schema
  migration remains.
- `version()` now reports `MyceliumDB 0.2.0` from the package version instead
  of the stale 0.1.0 string.
- Tests: `tests/test_sql_engine.py` covers grouping, HAVING, alias ordering,
  empty-input aggregates, and grouping errors; `tests/test_sql_pgwire.py`
  covers the wire path.

## 2026-12-12 - T137: share exact vectors with the IVF index

- The IVF index now reranks from the store's existing vector row list instead
  of keeping a second exact float64 matrix. On 1M x 128, steady RSS falls from
  3,316,708 KiB to 2,316,744 KiB, about 976 MiB.
- Incremental adds append to the store list; the index sees the new row and
  invalidates its cell-order and q8 caches. Warm-snapshot load reattaches the
  rows after `load_state()`.
- Evidence: `labs/data/t137_memory.json`,
  `labs/reports/T137_VECTOR_ROW_SHARING.md`; tests:
  `tests/test_kv.py`, `tests/test_ivf_memory.py`.

## 2026-12-12 - T136: release the decoded IVF matrix after q8

- After the q8 candidate matrix is built, the index drops the decoded float32
  code matrix and rebuilds it from stored codes on demand. Steady RSS on the
  1M x 128 database falls from 3,691,568 KiB to 3,316,708 KiB (about 366 MiB).
- `source='codes'` and the pre-q8 fallback rebuild correctly; adding rows after
  a release rebuilds the old decoded matrix in original order before appending.
- Evidence: `labs/data/t136_memory.json`,
  `labs/reports/T136_DECODED_RELEASE.md`; full suite `897 passed`.

## 2026-12-12 - T135: SELECT DISTINCT

- The parser records a `distinct` flag instead of rejecting `SELECT DISTINCT`.
  The executor projects rows, deduplicates with type-aware keys (including
  ndarray and JSON values), then applies `OFFSET`/`LIMIT`, so a duplicate does
  not consume a limit slot.
- `SELECT DISTINCT` with a vector `ORDER BY ... LIMIT` plan is rejected with
  SQLSTATE `0A000`; the vector path already returns a bounded candidate set.
- Tests: ordered distinct, distinct plus `LIMIT`, `NULL` ordering,
  `SELECT DISTINCT *`, and the vector-order rejection. Docs: `docs/SQL.md`.

## 2026-12-12 - T132: int8 candidate scan and GIL-free concurrent search

- `D4IVFPQIndex` builds a per-dimension int8 view (`_decoded_q8`,
  `_decoded_scale`) after the decoded rows are ordered by cell. The candidate
  scan reads 1 byte per coordinate; the exact float32 vectors still rerank the
  top `candidates` rows. The view is built by `warm()` / `warm_index()` and
  lazily on a cold read-only search; it is not persisted.
- `nearest_l2_subset_i8_f32` is the native subset scan. x86_64 uses AVX2/FMA;
  other targets use the scalar fallback. The q8 path is enabled only when the
  native kernel is available and the index has at least 4,096 rows.
- `nearest_l2`, `nearest_l2_f32`, `nearest_l2_subset_f32`, and the int8 subset
  scan now run under `Python::allow_threads`. Concurrent HTTP searches no
  longer serialize on the GIL inside the extension.
- `experiments/query_slo.py` adds `--nprobe`, `--workers`, `--rayon-threads`,
  `--max-concurrent`, and `--request-timeout`, and freezes the GC after warmup.
- 1M SIFT1M, `e8ivf`, nprobe 8, compact, warm/reopen, 200 queries: recall@10
  0.998492, p50 4.91 ms, p95 7.55 ms, p99 7.81 ms, 182.2 QPS, 9,734 MB peak.
  T123 was recall 0.998492, p50 13.48 ms, p99 23.00 ms, 65.7 QPS.
- HTTP 1M, 1,000 requests, 50 warmups: c1/nprobe 8 p99 9.79 ms (151 QPS),
  c4/nprobe 2 p99 14.85 ms (516 QPS), c8/nprobe 1 p99 17.83 ms (393 QPS);
  zero errors. The nprobe 8 control at c4 is p99 27.35 ms, so the service
  setting is explicit. Local 1,000-query recall is 1.0000 at nprobe 2 and
  0.9993 at nprobe 1.
- Reproduce: `python experiments/scale_run.py --corpus sift1m
  --data-dir /workspace/data/sift-128-euclidean.hdf5 --queries 200 --index
  e8ivf --nprobe 8 --compact --warm-index --reopen --path /tmp/t132_q8.db
  --out labs/data/t132_q8.json`; service runs use
  `python experiments/query_slo.py --path /tmp/t132_q8.db ...`.
- Tests: q8-vs-f32 and warm-idempotence in `tests/test_ivf.py`; int8 native
  parity in `tests/test_native_bridge.py`. Full suite: 894 passed native on;
  892 passed and 2 skipped native off. Node 247 passed; Rust workspace passed.
- Limits: int8 is a candidate filter, not a final distance; the view is not
  persisted, so a cold reopen pays a one-time 467 ms quantization cost; aarch64
  int8 is scalar. The concurrency-8 tail is host-sensitive.

## 2026-12-12 - T126: WAL frame checksums

- `mycelium/store/wal.py` writes `MYCW2` frames:
  `u32 body_length + u32 crc32(body) + body`. The body format is unchanged.
- Replay verifies the CRC before decoding. A mismatch is a damaged tail: a
  writable open truncates from that frame, does not apply it or later frames,
  and records `reason: "checksum"` in the existing `wal_repair` report.
- `MYCW1` logs remain readable. The first append rewrites the whole log as
  `MYCW2`, so existing records gain checksums without a manual migration.
  Legacy JSON-lines WALs still append as JSON.
- `tests/test_wal.py` covers CRC layout, body mutation, dropped later frames,
  repair reporting, post-repair appends, and `MYCW1` read/upgrade.
- `labs/data/compact_receipt.json` was refreshed because the three compact
  frames now include four checksum bytes each (`wal_bytes_before` 169).
- Limits: CRC-32 detects corruption, not malicious forgery. A legacy `MYCW1`
  log is vulnerable until its next append or flush.

## 2026-12-12 - T127: persisted payload index

- `PayloadIndex.to_state()` / `from_state()` serialize canonical postings and
  rebuild existence and ordered views on load.
- `MyceliumKV.build_payload_index()` and `MyceliumDB.build_payload_index()` build
  the index; the DB method flushes it when writable.
- The snapshot stores an optional `payload_index` JSON array with a SHA-256 of
  the snapshot keys and payloads. A stale digest ignores the state and falls
  back to lazy rebuild.
- `stats()["payload_index"]` exposes the loaded or built index. CLI:
  `build-payload-index`.
- T128 updates a loaded index in place on writes, deletes, batches, and WAL
  replay; a flush without a built index omits the stored state.
- Tests: `tests/test_payload_index.py` (round-trip, nested values, reopen,
  incremental maintenance, stale digest), `tests/test_cli.py` (build, search,
  stats).
- Limits at T127: JSON state grows with distinct values and postings; Node
  remained full-scan. T129 replaces the JSON state; T130 adds the Node index.

## 2026-12-12 - T128: incremental payload index maintenance
- `PayloadIndex.add`, `replace`, and `remove` update canonical postings,
  existence sets, and bisect-ordered numeric/string entries in place.
- `MyceliumKV._put_array` calls `add`/`replace`; `_delete` calls `remove`.
  `put`, `put_many`, `write_batch`, updates, deletes, and WAL replay share the
  path. No index is built when none was loaded.
- Equal ordered values are sorted by key so removing one key cannot miss a
  duplicate value.
- `experiments/filter_index_receipt.py` now records `mutation_updates_index`
  and `mutation_candidates`; receipt regenerated.
- Tests: incremental-vs-rebuild checks after put, delete, update, write_batch,
  and reopen; WAL replay with put and delete.
- Limits: one writer; list insertion cost grows with distinct ordered values.
  T129 addresses JSON state size; T130 adds the Node index.

## 2026-12-12 - T129-T131: index state, Node filters, scan views
- T129: `PayloadIndex.to_binary`/`from_binary` use `MYPI` version 1 with
  varints, snapshot key indexes, canonical value tags, and a 32-byte payload
  digest. `MyceliumKV` writes `uint8` state and reads both binary and legacy
  JSON. Receipt `labs/data/payload_index_state.json`: 101,465 B binary versus
  619,379 B JSON on 10k records (83.62% saved before compression).
- T130: `integrations/vant/lib/payload-index.js` mirrors the Python candidate
  planner. Node `search`, `scan`, and `count` use candidate keys; the compiled
  predicate remains the final filter. `MyceliumSnapshot.search` accepts an
  optional row subset. The Node index is rebuilt per CLI invocation and is not
  persisted.
- T131: `MyceliumDB.scan_view()` captures sorted keys, deep-copied payloads,
  optional vectors, prefix, and `where` at creation. `ScanView.page()` accepts
  `limit`/`after`/`before` with the live `scan` cursor rules. Live `scan()`
  remains a current-store cursor.
- Verification: 888 Python, 246 Node, 144 docs. Reports:
  `labs/reports/T129_PAYLOAD_INDEX_STATE.md`,
  `labs/reports/T130_NODE_PAYLOAD_INDEX.md`,
  `labs/reports/T131_SCAN_SNAPSHOT.md`.

## 2026-12-12 - T150: coreforge site migration

- Plan and checklist: `labs/COREFORGE_MIGRATION.md`.
- Upstream: coreforge `v1.4.1` is published. PR #173 is still open, but the
  adopter-build fixes it carried shipped in 1.4.1, so the scaffold is unblocked.
- Rebased `migration/coreforge` onto `origin/staging` `df06b83`; the only
  conflict was this file because staging claimed T127-T137. The coreforge task
  is reserved as T150; the payload-index and query tasks keep T127-T137.
- Scaffold: `npx coreforge@1.4.1 create` in
  `/workspace/project/coreforge-adopt` stamps 79 files; `npm run build`
  renders 4/4 routes; `npm run doctor` reports 26 gates, 0 fails. The tree is
  scratch only and is not committed.
- Shell integration: copied `site.config.js`, `web/src`, `web/index.html`,
  `web/head.html`, `web/ssr.config.js`, `web/vite.config.js`, `web/package*`,
  the docs layout/include/assets, and adopted `.coreforge/stamp.json`.
  `npm run build` passes; `npm run doctor` reports 21 gates, 0 fails; the old
  `web/dist` is restored so the legacy contract tests stay green.
- Module boundary: the root package is ESM for `site.config.js`; nested
  `type: commonjs` manifests keep `integrations/vant`, `shared`, and
  `experiments/conformance` on `require`. Python 909 passed (18 skipped),
  Node 246 passed, `npm run check:package` passes.
- Docs lane is temporarily `enabled: false` in `site.config.js`; the 42-page
  frontmatter/link migration is still pending.
- Home route is ported from the legacy lander into `web/src/pages/Home.jsx`;
  the shell build renders the measured lane table and the Python/Node copy.
- Install, hobbyist, developer, and agent routes are ported. Succession,
  scale, releases, lanes, findings, and d4-store are ported with their
  measured tables. Community reads the public MYCS3 snapshot in the browser
  and was previewed with 25 verified records. Lab runs the 56-lane worker;
  one preview sweep produced 19 frontier lanes in 349 ms. Bench runs fixed
  browser workloads; a preview 1k build finished in 27 ms at 49 B/code.
  Research and all nine geometry pages are ported. `Geometry4D` renders the
  eight polytope/duoprism payloads; `Penrose` renders the 2D pentagrid. Both
  fetch `/data/geometry/*.json` on demand. `npm run build` renders 27/27
  routes and `npm run doctor` stays at 0 fails.
- Audit: 42 docs pages lack frontmatter, 80 relative docs links, 15 em/en
  dashes; current `check-head` passes, `check-shipped` has 5 prose warnings.
- First safe slice: move source browser code out of `web/dist/js` to
  `web/public/js`, update tests and experiment imports, and keep the legacy
  builder working until cutover.
- Done: `web/public/js` is now the source of truth; `experiments/build_web.py`
  copies it into `web/dist/js`; `tests/test_public_js.py` guards the
  transitional copy. Affected Python tests: 71 passed; affected Node tests:
  65 passed.
- Done: `web/public/_headers`, `_routes.json`, `_redirects`,
  `host-policy.json`, and `og-image.png` are the new static contract. The
  legacy builder copies them into `web/dist`; `tests/test_public_site_contract.py`
  guards CORS/CORP, redirects, and the social card.
- Done: `web/public/data` and `web/public/task-manifest.json` are generated
  from `labs/data`; `tests/test_public_data.py` checks the manifest hash,
  community pointer, receipts, and the transitional dist copy.
- Done: geometry payloads are in `web/public/data/geometry`; `penrose_data` and
  `viewer_data` are shared with the standalone viewers, and
  `tests/test_public_geometry.py` checks vertex/rhombus counts. Source-asset
  work is complete; next safe step is the coreforge Vite scaffold once PR #173
  is recut.
- Cutover (2026-12-13): all 27 routes build from `site.config.js` + `web/src`.
  Added `.github/workflows/docs-deploy.yml` (pinned `dhaupin/freestruct` lane)
  and `staging-ff-sync.yml`; removed the legacy `web-drift` job and added a
  `web` CI job that runs `sync:check`, `build`, `doctor`, `check:package`, and
  the built `tests/test_web_contract.py`.
- Removed `web/dist` from git and added it to `.gitignore`. Rewrote the
  contract test for the built tree; bench/community/marketing tests now read
  `web/src` and `web/public`; the Node community reader reads
  `web/public/data/community`.
- Added ADR-56, updated `AGENTS.md`, `DEPLOY.md`, `README.md`, `HUMANS.md`,
  `docs/HOSTS.md`, `docs/BROWSER_COMPUTE.md`, `docs/COMMUNITY.md`,
  `docs/PROMOTION.md`, and `docs/SUBAGENTS.md`.
- Verified: build 27/27, doctor 26 gates 0 fails, `sync:check` PASS, full
  Python 890 passed (23 skipped), package check OK, local Pages smoke PASS.
- Remaining: set the Cloudflare Pages dashboard build command to `npm run
  build`, run the first docs deploy at `docs.creadev.org/mycelium`, smoke
  production after the PR merges, and open the PR to `staging`.


## 2026-12-12 - T154: site/docs fiction pass and release ledger

- Theme: `site.config.js` and `docs/_config.yml` default to `light` +
  `bestiary`; docs paint the scheme from static HTML before JS. The temporary
  `web/public/theme-default.js` shim stays until coreforge's boot reads
  `theme.defaultScheme`.
- Releases: `scripts/generate_releases.py` writes
  `web/src/data/releases.json` from `CHANGELOG.md` and the npm, both PyPI, and
  crates.io APIs. `npm run releases:sync` refreshes; `npm run releases:check`
  and CI/release workflows gate it. `/releases` and docs `/releases` render it.
- Content: removed stale Python site-build commands, old committed-`web/dist`
  descriptions, stale route/test counts, and the "no replication" claim.
  Community data now copies to `web/public/data/community` in
  `experiments.community_store`.
- Verified: `npm run build` 28 baked pages, sitemap 27; `npm run doctor` 26
  gates, 0 fails; `sync:check` PASS; `check_docs.py` 155 files, 0 missing;
  `check_release.py` 0.2.0; Python 909 passed (23 skipped); Node 247 passed.
- Next: cut a coreforge release that contains PR #184, consume it, and remove
  `web/public/theme-default.js`.

## 2026-12-12 - T185/T186: MySQL capability contract and wire door

- Dialects: `Dialect` now carries `returning`, a function allowlist, and
  SQLSTATE-to-engine error mapping. MySQL rejects `RETURNING` and
  PostgreSQL-only functions; PostgreSQL rejects MySQL-only functions.
  `SET NAMES`, `SET CHARACTER SET`, and `SET SESSION/GLOBAL` are accepted so
  MySQL client startup probes succeed.
- Wire: `mycelium/connectors/sql/mysql_wire_server.py` adds handshake v10,
  `mysql_native_password` trust auth, `COM_QUERY` text result sets, OK/ERR/EOF
  packets, `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`, `COM_RESET_CONNECTION`,
  `COM_SET_OPTION`, multi-statement status flags, and MySQL error numbers.
  `python -m mycelium.connectors.sql --wire mysql` defaults to port 3306.
- Evidence: `tests/test_mysql_wire.py` (raw packets), `tests/test_mysql_pymysql.py`
  (real PyMySQL client), and `python -m experiments.mysql_wire_receipt` writes
  `labs/data/mysql_wire_receipt.json` at 9/9. PostgreSQL 75/75 and MySQL 15/15
  grammar corpora still pass.
- Not done: prepared statements, TLS, compression, `COM_FIELD_LIST`, and full
  `information_schema` / `SHOW VARIABLES`. Those are the C7b hardening gate.
- Next: C7b hardening, then SQLite SQ0. MySQL first, SQLite second.

## 2026-12-12 - T187/SQ0: MySQL hardening and SQLite corpus

- T187 (C7b) is done on `hypha/mysql-c7b`. `mycelium/connectors/sql/mysql_wire_server.py` adds
  `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`, `COM_STMT_CLOSE`, `COM_STMT_RESET`,
  typed parameters, binary rows, `COM_FIELD_LIST`, and the metadata commands.
  `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS`, `SHOW WARNINGS|ERRORS`,
  `@@variable`, and `information_schema.schemata` work through the shared
  engine. TLS terminates at a trusted proxy; the door does not advertise
  `CLIENT_SSL`.
- Evidence: `tests/test_mysql_wire.py`, `tests/test_mysql_connector.py`,
  `tests/test_mysql_pymysql.py`, `tests/test_sql_dialects.py`;
  `python -m experiments.mysql_prepared_receipt` writes 6/6 at
  `labs/data/mysql_prepared_receipt.json`. The text receipt stays 9/9.
- Decisions: ADR-58. Prepared statements are in; cursors and long data are
  no-go; TLS is proxy-only. `mysql-connector-python>=9.0` joins the dev extra.
- SQ0 is done. `sql/corpus/sqlite/corpus.json` has 21 cases and 29 steps;
  `planned.json` has 14 features by gate; `unsupported.json` has 15 features
  (8 never, 7 later). `python -m experiments.sqlite_corpus` writes
  `labs/data/sqlite_corpus_plan.json`.
- At SQ0 time the SQLite dialect was not implemented. SQ1 later registered it;
  no `.sqlite` file is read or written.
- PR #93 merged to `staging` as `ff2c867`; every CI job and Cloudflare Pages
  passed.
- Next: merge SQ1, then SQ2 (DDL and remaining writes). Do not start planned
  SQLite features without a corpus case.

## 2026-12-12 - SQ1: SQLite L0 SELECT dialect and corpus pass

- PR #93 (T187/SQ0) squash-merged to `staging` as `ff2c867`.
- `mycelium/adapters/sql/dialect.py` registers `SQLITE` (`sqlite3` alias) with
  `?`/`?NNN` and named parameters, block comments, `LIMIT offset, count` and
  `LIMIT -1`, `RETURNING`, ASCII case-insensitive `LIKE`, and a SQLite
  function allowlist.
- `mycelium/adapters/sql/parser.py` adds `CASE`/`WHEN`/`THEN`/`ELSE`/`END`,
  `INSERT OR REPLACE`, `INSERT OR IGNORE`, and
  `ON CONFLICT [(columns)] DO NOTHING|DO UPDATE SET ...`. The upsert forms are
  SQLite-only.
- `mycelium/adapters/sql/executor.py` adds `CASE` evaluation, `typeof()`,
  `sqlite_version()`, `ifnull()`, and conflict handling with `excluded.*`.
  `ON CONFLICT` targets must be the primary key. `DO NOTHING` reports
  `INSERT 0 0`; `DO UPDATE` reports `INSERT 0 1` and works with `RETURNING`.
- Evidence: `python -m experiments.sql_corpus --dialect sqlite` passes 21/21;
  PostgreSQL stays 75/75 and MySQL 15/15. `python -m pytest -q` passes 1082.
  Receipts: `labs/data/sql_corpus_sqlite_receipt.json`,
  `labs/data/sqlite_corpus_plan.json`.
- Not done: DDL (`CREATE TABLE`), `sqlite_master`, `rowid`,
  `last_insert_rowid()`, `changes()`, the small `PRAGMA` set, and D1 HTTP.
  Those remain SQ2/SQ3/SQ4.
- PR #95 is open against `staging`; CI is 18 successful, 1 skipped.
- Next: merge SQ1, then SQ2 (DDL and remaining writes).

## 2026-12-12 - SQ2: SQLite DDL and remaining writes

- `mycelium/adapters/sql/parser.py` adds SQLite-only `CREATE TABLE [IF NOT EXISTS]`
  and `DROP TABLE [IF EXISTS]`. Columns accept `TEXT`, `VARCHAR(n)`,
  `INTEGER`, `REAL`, `NUMERIC`, `BOOLEAN`, `JSON`, and `BLOB`; inline or
  table-level `PRIMARY KEY` and `NOT NULL` are supported.
- `mycelium/adapters/sql/executor.py` requires one `TEXT PRIMARY KEY` and one `BLOB`
  vector column, enforces declared `NOT NULL` on `INSERT`/`UPDATE`, and keeps
  DDL outside transactions. `CREATE TABLE` adopts an inferred schema on the
  primary collection; a later duplicate fails with SQLSTATE `42P07`.
  `DROP TABLE` deletes the collection's rows and schema.
- `mycelium/adapters/sql/catalog.py` persists the declared schema in
  `<database>.schema.json` and validates it on `Catalog.from_store()`, so an
  empty table survives a reopen. The sidecar is fail-closed on malformed data
  or a table-name mismatch.
- Evidence: `python -m experiments.sql_corpus --dialect sqlite` passes 26/26;
  PostgreSQL stays 75/75 and MySQL 15/15. Receipts:
  `labs/data/sql_corpus_sqlite_receipt.json`,
  `labs/data/sqlite_corpus_plan.json`. Tests:
  `tests/test_sqlite_ddl.py`, `tests/test_sqlite_corpus.py`. Report:
  `labs/reports/SQ2_SQLITE_DDL.md`.
- Not done: `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`, the
  small `PRAGMA` set, and D1 HTTP. Those remain SQ3/SQ4.
- PR #96 squash-merged to `staging` as `a599bfe`; all CI jobs and Cloudflare
  Pages passed.
- Next: SQ3 (catalog, rowid, and `PRAGMA`).

## 2026-12-12 - SQ3: SQLite catalog and connection state

- `mycelium/adapters/sql/parser.py` adds SQLite-only `PRAGMA name[(table)]` and
  `PRAGMA name = table`; the PostgreSQL and MySQL dialects reject it.
- `mycelium/adapters/sql/executor.py` adds `sqlite_master`/`sqlite_schema`, maps
  `rowid` to the primary key, and tracks `last_insert_rowid()` and `changes()`
  per engine connection. `rowid` is hidden from `SELECT *` and does not leak
  into payloads on `UPDATE`.
- `PRAGMA table_info`, `index_list`, and `database_list` are read-only.
  Missing tables return no rows; unknown pragmas fail with SQLSTATE `0A000`.
- `mycelium/adapters/sql/dialect.py` allows the two new functions only in SQLite.
- Corpus grows to 33 cases / 78 steps and passes 33/33; PostgreSQL stays 75/75
  and MySQL 15/15. Receipts:
  `labs/data/sql_corpus_sqlite_receipt.json`,
  `labs/data/sqlite_corpus_plan.json`. Tests:
  `tests/test_sqlite_sq3.py`, `tests/test_sqlite_corpus.py`. Report:
  `labs/reports/SQ3_SQLITE_CATALOG.md`.
- PR #98 squash-merged to `staging` as `3a6b0fa`; all CI jobs and Cloudflare
  Pages passed.
- Next: SQ4 (D1-style HTTP surface).

## 2026-12-15 - SQ4: D1-style SQLite HTTP endpoints

- `mycelium/http_api.py` adds `POST /query` and `POST /execute`, plus
  `/d1/query`, `/d1/execute`, `/v1/d1/query`, and `/v1/d1/execute` aliases.
  The endpoints always use a SQLite `Engine`, even when `/v1/query` is
  configured for PostgreSQL or MySQL.
- Responses use the D1 envelope `{success, errors, messages, result}`. Each
  page has `results` as column-keyed objects and `meta` with `changed_db`,
  `changes`, `last_row_id`, `rows_read`, `rows_written`, `size_after`,
  `duration`, and `timings.sql_duration_ms`. Mycelium text keys mean
  `last_row_id` is the written key string, or `0` when no insert applied.
- Writes require `write`/`admin` scope and a writable database. Batch bodies,
  transactions, `SHOW`, `SET`, `DISCARD`, and `EXPLAIN` are rejected with the
  D1 error shape. `Engine.last_insert_rowid` and `Engine.changes` expose the
  connection state used for `meta`.
- `sql/corpus/sqlite/planned.json` drops the two SQ4 HTTP features; 3 features
  remain for SQ5. `python -m experiments.sqlite_corpus` reports `next_gate:
  SQ5`.
- Evidence: `tests/test_sqlite_http.py` passes 8 tests; PostgreSQL 75/75,
  MySQL 15/15, SQLite 33/33. `python -m experiments.sqlite_http_receipt`
  passes 7/7 and writes `labs/data/sqlite_http_receipt.json`. Report:
  `labs/reports/SQ4_SQLITE_HTTP.md`.
- PR #99 squash-merged to `staging` as `1853e61`; 18 checks passed; the docs deploy job skipped.
- Not done: SQ5 dynamic affinity and the remaining planned features.
- Next: SQ5.

## 2026-12-15 - AC11: retire the SQL package

- Retired `mycelium/sql/`. The shared SQL family implementation now lives in
  `mycelium/adapters/sql/`: `dialect.py`, `types.py`, `parser.py`, `planner.py`,
  `catalog.py`, and `executor.py`.
- Moved `pgwire.py` and `mysql_wire.py` into
  `mycelium/connectors/sql/pgwire_server.py` and `mysql_wire_server.py`. The
  connector modules keep the registry wrappers and re-export the servers.
- Moved `mycelium/sql/__main__.py` to `mycelium/connectors/sql/__main__.py`.
  The SQL runner is now `python -m mycelium.connectors.sql`.
- Removed `mycelium/sql/__init__.py` and the `mycelium/sql/affinity.py` shim.
  Core, test, and experiment imports now point at the new homes.
- Updated the SQL corpora, D1, MySQL wire, and prepared-statement receipts;
  `mycelium/sql/` no longer exists in the tree.
- Next: extract the remaining parser/executor `dialect.name` branches.


## 2026-12-15 - AC9: engine-level adapters and connectors

- Moved adapters out of `mycelium/sql/` into `mycelium/adapters/`. The generic
  `Adapter` contract now carries `id`, `version`, `family`, `capabilities`, and
  `metadata`; SQL adds `SqlAdapter` with a `Dialect` under `adapters/sql/`.
- Moved connectors out of `mycelium/sql/` into `mycelium/connectors/`. The
  generic `Connector`, `Principal`, `Binding`, `Session`, and `ConnectorSpec`
  no longer import SQL. `connectors/sql/` owns pgwire, mysql_wire, and D1;
  `connectors/http_api.py` is the adapter-agnostic `http.api` surface.
- Canonical ids are namespaced (`sql.postgres`, `sql.mysql`, `sql.sqlite`,
  `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`, `http.api`) with short aliases.
- At the AC9 point, `mycelium/sql/` still held the shared grammar, planner,
  executor, and wire packet code. AC11 later retires it and moves those modules
  into `mycelium/adapters/sql/` and `mycelium/connectors/sql/`.
- The connector matrix receipt now records connector and adapter families.
- Tests: 10 connector/registry tests; 100 targeted SQL/connector tests.
- Merged as PR #103 (`fe32330`). Next: extract the remaining parser/executor
  `dialect.name` branches.


## 2026-12-15 - AC1-AC8: connectors, adapters, `/srv`, and EFI

- Added the first adapter and connector packages with `Adapter`, registries,
  and PostgreSQL, MySQL, and SQLite specs. SQLite affinity moved to a named
  adapter module; `mycelium/adapters/sql/sqlite/affinity.py` is a compatibility import.
- Added `Principal`, `SchemaBinding`, `Session`, `ConnectorSpec`, registries,
  and wrappers for `pgwire`, `mysql_wire`, `http_api`, and `d1_http`. D1
  `/query` and `/execute` moved to a connector mixin; HTTP health and behavior
  are unchanged. AC9 corrects the package placement.
- `python -m experiments.connector_matrix` writes
  `labs/data/connector_matrix.json`; `--check` guards the six supported pairs.
- Added `mycelium/srv/` with a closed typed `SrvRegistry`/EFI surface. The
  Python Vant sidecar serves `/call`, reports `srv_contract`, and lists its
  function manifest. Reserved names such as `eval` are rejected with 403.
- Added `srv/CONTRACT.md`, `srv/efi/`, `srv/python/`, and the optional
  `srv/julia/` sidecar. Julia mirrors `l2_topk`; it is not a base dependency.
- Tests: 90 targeted SQL/connector tests; sidecar 29/29; matrix check current.
- Not done: parser/executor `dialect.name` branches are still in place; moving
  them behind adapter methods is follow-on work.
- Merged as PR #102 (`faf8d34`). Next: extract the remaining dialect branches.


## 2026-12-15 - T194: IVF range-scan distance evaluation

- `l2.nearest_ranges_arrays()` evaluates selected contiguous IVF cell ranges
  with `norm - 2 * row @ query + query_norm` instead of gathering rows and
  broadcasting a subtraction. It returns positions into the concatenated
  ranges; `D4IVFPQIndex._range_ids` maps them back to global row ids.
- `D4IVFPQIndex` caches decoded row norms once per decoded matrix. The cache is
  cleared on `fit`, `add`, `load_state`, decoded reorder, and q8 release. The
  range path starts at 8,192 scanned rows, so small-corpus tie behavior and
  tests stay exact. The native q8 path is unchanged.
- Evidence: 100k x 64D synthetic clusters, native off, 200 queries, median of
  three runs. D4-IVF p50 1.551 -> 0.481 ms, p99 1.875 -> 0.631 ms, QPS 647.7 ->
  2,054.9. E8-IVF p50 1.531 -> 0.483 ms, p99 1.870 -> 0.684 ms, QPS 658.8 ->
  2,042.8. All 200 D4 and 200 E8 top-10 lists match T193 in set and order.
- Tests: 1103 Python (23 skipped), 247 Node. New coverage in `tests/test_l2.py`
  and `tests/test_ivf.py`. Receipt: `labs/data/t194_ivf_range_scan.json`.
  Report: `labs/reports/T194_IVF_RANGE_SCAN.md`. PR #101.
- Not done: native q8 range scan; SIFT1M or 10M gate. The synthetic result is
  a hot-path measurement, not a scale claim.
- Next: merge this perf lane, then continue with the engine/search backlog.

## 2026-12-15 - SQ5: SQLite dynamic affinity and remaining features

- `mycelium/adapters/sql/sqlite/affinity.py` applies the SQLite affinity rules. INTEGER,
  REAL, and NUMERIC convert only whole numeric text; non-numeric text stays
  text. INTEGER and NUMERIC collapse lossless reals. TEXT converts numbers and
  booleans; BLOB leaves the value alone.
- `Column.declared_type` preserves `VARCHAR(255)` and `DECIMAL(10,2)` across
  `<database>.schema.json`. `PRAGMA table_info` and `sqlite_master.sql` use the
  original declaration. Old schema files without the field still load.
- SQLite comparisons apply column affinity and order NULL, numeric, text, and
  blob storage classes. Ordered range predicates are not pushed into the
  numeric payload index; they use an exact scan.
- `EXPLAIN QUERY PLAN` is SQLite-only and returns `id`, `parent`, `notused`,
  and `detail` rows. PostgreSQL and MySQL reject it.
- D1 `/query` and `/execute` accept a JSON array batch of up to 100 statements.
  Batch execution is sequential and has no atomicity claim.
- `sql/corpus/sqlite/planned.json` is empty; `unsupported.json` has 14
  features (6 later / 8 never). The corpus is 36 cases and 92 steps.
- Evidence: PostgreSQL 75/75, MySQL 15/15, SQLite 36/36; D1 receipt 8/8;
  `tests/test_sqlite_affinity.py` passes 7 tests. Report:
  `labs/reports/SQ5_SQLITE_AFFINITY.md`.
- Not done: the explicitly unsupported SQLite features.
- Next: SQ5 is merged. Decide whether to open a new corpus-backed SQLite
  subset or move to another lane.

## 2026-12-15 - AC0: connectors, adapters, and `/srv` PRD

- Added `labs/PRD_CONNECTORS.md`. It separates engine-side adapters (dialect
  semantics) from connectors (protocol, principal, schema binding, session) and
  adds an optional `/srv` contract for sidecars and a typed EFI surface.
- Recorded the connector x adapter matrix: `pgwire` x postgres,
  `mysql_wire` x mysql, `d1_http` x sqlite, and the partial generic HTTP
  surface. SQLite file/embedded remains a no-go until a separate PRD.
- Added AC0-AC8. AC1 is the first code slice: package scaffolds, thin
  protocols, registries, and re-exports with no behavior change. AC9 later
  corrects the package placement to the engine root.
- Julia is a candidate optional `/srv` runtime, not a base dependency. The
  first spike must expose one typed function and compare against a Python
  golden vector.
- Linked the PRD from `PRD_INDEX.md` and `labs/README.md`.
- Not done: no code moved; no new dependency; no auth/TLS work.
- Next: AC1 scaffold.


## 2026-12-15 - AC12: extension specs, schemas, and docs

- `mycelium/adapters/base.py`, `mycelium/connectors/base.py`, and
  `mycelium/srv/contract.py` now validate at construction or registration:
  namespaced ids, family prefixes, versions, JSON-safe manifests, capability
  flags, ports, bindings, and typed srv args/results.
- `mycelium/validation.py` is the shared finite JSON-tree check. The srv
  registry validates `input_schema` before the handler and `output_schema`
  after it; bad input is `EFI_BAD_ARGUMENT` (400) and bad output is
  `EFI_BAD_OUTPUT` (500).
- `schemas/adapter.schema.json`, `schemas/connector.schema.json`, and
  `schemas/srv.schema.json` are the machine-readable manifests.
  `scripts/check_extensions.py` validates the built-ins and runs in CI.
- Guides: `docs/EXTENSIONS.md` routes the three surfaces;
  `docs/ADAPTERS.md`, `docs/CONNECTORS.md`, and `docs/SRV.md` give the
  contracts, examples, gates, and no-gos.
- Evidence: `tests/test_extension_contracts.py` covers accepted and rejected
  manifests plus the schema gate; `python scripts/check_extensions.py` reports
  3 adapters, 4 connectors, and 1 srv manifest.
- Not done: no external adapter/connector package, no signing/registry service,
  and no auth/TLS claim.
- Next: extract the remaining parser/executor `dialect.name` branches behind
  `SqlAdapter` methods.


## 2026-12-15 - AC13: separate the core and extension packages

- `mycelium/` is now the core package only: DB, store, codecs, geometry,
  replication, sharding, and the public `MyceliumDB` surface.
- `mycelium_ext/` is the optional extension package: `adapters/`,
  `connectors/`, `srv/`, shared `validation.py`, `connectors/http_api_server.py`,
  and `connectors/http_replicas.py`.
- `mycelium/__init__.py` no longer exports `HttpApiServer`,
  `HttpReplicaCluster`, or `ReplicaError`. Import them from
  `mycelium_ext.connectors.http_api` or
  `mycelium_ext.connectors.http_replicas`.
- `mycelium/cli.py` imports extension classes only inside `cmd_serve_http`.
  The SQL dialect choices are a stable tuple, so `import mycelium.cli` does not
  load the extension package.
- The Vant sidecar imports `mycelium_ext.srv`; `srv/efi/registry.py` does the
  same.
- Boundary tests: `tests/test_sql_layout.py` asserts `mycelium.adapters`,
  `mycelium.connectors`, and `mycelium.srv` do not exist, and a subprocess
  asserts `import mycelium` does not load `mycelium_ext`.
- Evidence: 1162 Python tests pass, 249 Node tests pass, 29 sidecar tests pass,
  and `python scripts/check_extensions.py` reports 3 adapters, 4 connectors,
  and 1 srv manifest.
- Not done: no separate distribution artifact for `mycelium_ext`; it ships in
  the same wheel but is never imported by core.
- Next: extract the remaining parser/executor `dialect.name` branches behind
  `SqlAdapter` methods.


## 2026-12-15 - T195: SQL adapter dialect behavior extraction

- `SqlAdapter` now owns dialect behavior hooks: named-parameter prefixes,
  CREATE/DROP/PRAGMA/EXPLAIN QUERY PLAN/INSERT OR/ON CONFLICT gates, rowid and
  `sqlite_master` handling, negative LIMIT, type coercion, comparison, IN,
  BETWEEN, MySQL system variables and SHOW surfaces, version text, and SQLite
  payload-range pushdown.
- `MySQLAdapter` and `SQLiteAdapter` are the concrete subclasses. The generic
  `SqlAdapter` keeps PostgreSQL defaults.
- `parser.py`, `planner.py`, and `executor.py` call adapter methods instead of
  `dialect.name`. `dialect.name` remains only in user-facing error text.
- SQLite comparison and coercion helpers moved to
  `mycelium_ext/adapters/sql/sqlite/affinity.py`; MySQL variables moved to
  `mycelium_ext/adapters/sql/mysql.py`.
- Evidence: `tests/test_sql_dialects.py` adds adapter hook and adapter-object
  parser tests; targeted SQL suite 100 passed; PostgreSQL corpus 75/75, MySQL
  15/15, SQLite 36/36; D1 receipt 8/8; `scripts/check_extensions.py` reports
  3 adapters, 4 connectors, and 1 srv manifest.
- Not done: no second SQL family; no SQLite file-format claim.
- Next: run the full Python, Node, and sidecar suites, then continue the
  compatibility gaps in `labs/PRD_COMPATIBILITY.md`.

## 2026-12-15 - T196: SQL adapter review follow-up

- Reviewed the T195 adapter extraction against the merged tree. The extraction
  itself is sound for the three built-ins: coercion, comparison/IN/BETWEEN,
  rowid, `sqlite_master`, negative LIMIT, system variables, SHOW surfaces, and
  payload-range pushdown all match the pre-refactor behavior.
- Found one end-to-end gap: `Engine.execute`/`describe` parsed with
  `self.dialect`, and the wire/HTTP doors pre-parsed with `engine.dialect`.
  A custom `SqlAdapter` subclass could therefore expose a grammar hook that the
  executor honored but the parser never saw. The engine now parses with
  `self.adapter`, and the pgwire, MySQL, D1, and HTTP query doors pass
  `engine.adapter`. Planner helpers keep the `dialect=` keyword for callers and
  resolve either a dialect name or an adapter object.
- Evidence: `tests/test_sql_dialects.py::test_engine_uses_adapter_grammar_hooks`
  proves a SQLite adapter that disables `CREATE TABLE` is rejected through
  `Engine.execute` and `Engine.describe`;
  `tests/test_sql_planner.py::test_planner_keeps_the_dialect_keyword` proves the
  planner compatibility path. Full Python 1166 passed, Node 249 passed, sidecar
  29 passed, `check_docs.py`, `check_release.py`, `check_extensions.py`, and
  `git diff --check` pass.
- Not done: no change to the three built-in adapters' semantics; no new
  connector; no second SQL family.
- Next: explore `labs/PRD_COMPATIBILITY.md` and continue closing compatibility
  gaps.


## 2026-12-16 - SQ13-SQ16: functional SQLite PRAGMAs and foreign keys

Recovered the interrupted SQLite round and finished the behavior behind the
SQ12 setters.

- `synchronous` now maps to `store.fsync`. `OFF` requires
  `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`; `NORMAL` is conservative because
  Mycelium has one durability switch. `FULL` and `EXTRA` stay on.
- `journal_mode` now selects the WAL/snapshot policy. `wal` keeps the
  append/replay WAL; `delete`, `memory`, and `off` flush and remove the WAL;
  `truncate` and `persist` leave a zero-byte marker. The mode is persisted in
  `<database>.pragma.json` and reapplied on open.
- `foreign_keys` now parses `REFERENCES` and table-level `FOREIGN KEY`, stores
  the constraint in the catalog, and enforces `INSERT`, `UPDATE`, and `DELETE`.
  Supported actions are `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and
  `SET DEFAULT` (currently `NULL`). `PRAGMA foreign_key_list` and
  `PRAGMA foreign_key_check` are implemented.
- Multi-table storage is the prerequisite: schema version 2 stores a `tables`
  list, the original `documents` table keeps prefix `""`, and new tables use
  `<name>\x1f`. Vectorless relational tables are allowed; version 1 schemas
  still load. `DROP TABLE` and `TRUNCATE` stay table-scoped.
- Composite, deferred, non-primary-key targets, `MATCH` semantics, and
  `ON UPDATE` actions fail closed or remain follow-ups. Attached databases stay
  read-only.
- Evidence: `tests/test_sqlite_pragmas.py` 11 passed,
  `tests/test_sqlite_foreign_keys.py` 15 passed, focused SQL suite 78 passed,
  full Python suite 1253 passed, SQLite corpus 48/48, and the SQLite plan now
  reports 16 implemented features.
  Durable contract: `labs/PRD_SQLITE_PRAGMAS.md`; report:
  `labs/reports/SQ13_PRAGMA_SEMANTICS.md`; ADR-61.
- Not done: no full SQLite `PRAGMA` parity, no rollback-journal byte parity, no
  composite/deferred foreign keys, no `ON UPDATE` actions, and no writable
  attached databases.
- Next: run the full Python/Node/sidecar checks, then decide whether `ON UPDATE`
  and column defaults are worth adding. Do not silently change an existing
  collection's lane or schema prefix.

## 2026-12-16 - T210: D1/HTTP multi-table foreign keys

- `Engine.fork()` now copies connection-local `_synchronous` and
  `_foreign_keys`. D1 batches run on `api.d1_engine.fork()`, so before this fix
  `PRAGMA foreign_keys = ON` did not reach the batch transaction: a batch could
  insert an orphan child row or skip `ON DELETE CASCADE`.
- `tests/test_sqlite_http.py` opens a multi-table schema through `/execute`,
  enables `foreign_keys`, checks single-statement rejection, batch rejection
  and rollback, cascade delete, and `PRAGMA foreign_key_check` through D1.
- `tests/test_sqlite_foreign_keys.py` pins `Engine.fork()` carrying
  connection-local PRAGMAs.
- The D1 receipt grows from 11 to 16 checks: FK reject, batch reject, batch
  rollback, cascade delete, and `foreign_key_check`.
- Evidence: focused SQL suite 73 passed; D1 receipt 16/16;
  `python -m experiments.sql_corpus --dialect sqlite --no-write` remains 48/48.
- Report: `labs/reports/T210_D1_HTTP_FK.md`.
- Not done: full Python suite not rerun in this session; the `INSERT OR
  REPLACE` parent-action decision and `PRAGMA legacy_alter_table` remain open.

## 2026-12-16 - SQ21: REPLACE parent actions and `legacy_alter_table`

- `INSERT OR REPLACE` and `REPLACE INTO` now run the parent-side `ON DELETE`
  plan for the row they replace before reinserting it. `CASCADE` deletes
  children recursively, `SET NULL`/`SET DEFAULT` update them, `RESTRICT` fails
  with `23503`, and `NO ACTION` succeeds because the same parent key returns.
- The delete plan and the replacement rows apply in one `write_batch`.
  `_foreign_key_delete_plan(..., replace=True)` distinguishes the REPLACE
  `NO ACTION` case from an explicit DELETE.
- Child cascade delete and update triggers fire. The replaced parent row does
  not fire a delete trigger, matching SQLite with default `recursive_triggers`.
  Checked against Python `sqlite3` for all five actions.
- `PRAGMA legacy_alter_table` is now a connection-local 0/1 setting that reads
  and writes cleanly. It has no effect because `ALTER TABLE ... RENAME` remains
  rejected with `0A000`; it is documented, not silently ignored. `Engine.fork()`
  copies it.
- Evidence: `tests/test_sqlite_foreign_keys.py` 32 passed,
  `tests/test_sqlite_pragmas.py` 12 passed, focused SQL suite 86 passed,
  full Python suite 1281 passed, SQLite corpus 48/48 with 134 steps, and the
  SQLite plan reports 19 implemented features.
- Report: `labs/reports/SQ21_REPLACE_FK.md`. Contract:
  `labs/PRD_SQLITE_PRAGMAS.md`; docs: `docs/SQL.md`.
- Not done: no `ALTER TABLE ... RENAME`; `legacy_alter_table` stays a no-op
  until that exists. No SQLite file-format or rollback-journal work.

## 2026-12-16 - T214: release-lane docs and site truth pass

- The `publish.yml` migration in PR #107 left current docs and site copy
  pointing at `release.yml` or naming the old `dry_run`/job layout.
- `web/src/pages/Releases.jsx` and the legacy `experiments/web_marketing.py`
  copy now name `.github/workflows/publish.yml` as the tag lane.
- `DEPLOY.md` now lists the rendered jobs, the `mode: publish|verify-only`
  dispatch input, the npm-tarball-only Release asset, and coreforge 1.8.0.
- `docs/PUBLISHING.md` and `README.md` describe the same lane and avoid stale
  hard-coded test counts. `labs/PRD_INDEX.md` and `labs/PRD_REPO.md` now state
  coreforge 1.8.0, the merged T210/T211 status, and the 48-case SQLite corpus.
- Checks: `scripts/check_docs.py`, `scripts/check_release.py`, focused release
  and web tests, `npm run build`, and `npm run doctor` passed. `doctor` still
  warns that `.coreforge/stamp.json` records 1.7.0 while 1.8.0 is installed;
  `coreforge update --check` lists conflicts in publish.yml and docs shell
  files, so the stamp update stays a separate task.

## 2026-12-16 - T215: coreforge 1.8.1 and publish-lane readiness

- `coreforge update` with 1.8.1 moved `package.json` to exact `1.8.1`, refreshed
  `package-lock.json`, and updated `.coreforge/stamp.json` from 1.7.0 to 1.8.1.
  `npm ci` installs coreforge 1.8.1.
- Resolved the four update conflicts: `docs/_layouts/default.html` gets the
  active-nav guard and keeps the site sidebar; `docs/theme.md` keeps the
  four-scheme text; `docs/assets/docs-theme.css` stays the sync-generated
  four-scheme asset; `publish.yml` keeps the multi-registry lane. The five
  added shell docs are omitted (`connectors.md` collides with the product
  `/connectors` permalink, and the pages use the shell CLI as `mycelium`).
  Conflict copies were removed.
- `.github/workflows/release.yml` no longer triggers on `v*` tags; it is manual
  only.
- `.github/workflows/publish.yml`: draft releases are promoted and new releases
  asserted published; the attach step uses `find` and attaches every published
  artifact; `release` waits for all publisher jobs; native wheels upload an
  artifact; `publish-pypi` and `publish-crates` install Node and Coreforge
  before `npx --no-install coreforge verify-release`; `verify` uses `npm ci`.
- No tag or publish was created. At T215, Trusted Publishers still needed
  repointing from `release.yml` to `publish.yml`; they are configured now.
  Confirm they point at `publish.yml` and run `mode: verify-only` before the
  next tag.
- Evidence: `sync --check` PASS, `doctor` 0 fails, release-lane gate PASS,
  `check --all` 38 gates (2 skipped), `check_docs.py` 227 files 0 drift,
  focused release/web tests 38 passed, `npm run build` 27/27 clean.
- Report: `labs/reports/T215_COREFORGE_181.md`.

## 2026-12-16 - T217: verify-only rechecks every registry

- `publish.yml` `verify` now downloads the files attached to the GitHub Release
  (Python wheel and sdist, four native wheels, npm tarball, crate) and runs
  `scripts/verify_release.py`. In both tag and `mode: verify-only` runs it now
  rechecks PyPI, native PyPI, crates.io, and npm, beside the existing
  `coreforge verify-release` npm and GitHub Release ladders.
- `release.yml` drops its dead tag-only `verify` job and remains the manual
  build and validation lane. Documentation and workflow tests follow.
- No tag or publish was created. The current `v0.3.0` Release has all eight
  assets needed by the verify-only download.
- Evidence: release-lane gate PASS, focused release tests 30 passed,
  `check_docs.py` 230 files 0 missing/0 drift, `check_release.py` 0.3.0,
  `coreforge check --all` 38 gates (2 skipped), BIRTH-GATE 6 workflows parsed,
  `git diff --check` clean.
- Report: `labs/reports/T217_VERIFY_ONLY_ALL_REGISTRIES.md`.

## 2026-12-16 - T218: dry-run mode for all four publish lanes

- `publish.yml` adds `mode: dry-run`. All four publisher jobs run their build
  and validation steps: npm package gate and pack, PyPI build and `twine
  check`, four-OS native wheel build and install smoke, and `cargo package`.
  Workflow artifacts upload for inspection. Registry uploads, OIDC auth steps,
  the `release` job, and the live `verify` job are skipped.
- The npm lane also runs `npm run check:package` in every mode, and the PyPI
  lane runs `twine check` after building.
- Tests, `DEPLOY.md`, `docs/PUBLISHING.md`, and `AGENTS.md` describe the new
  mode. No tag or publish was created.
- Evidence: release-lane gate PASS, focused release tests 31 passed,
  `check_docs.py` 231 files 0 missing/0 drift, `check_release.py` 0.3.0,
  `coreforge check --all` 38 gates (2 skipped), BIRTH-GATE 6 workflows parsed,
  local npm package gate and pack dry-run PASS, `git diff --check` clean.
- Branch dispatch `mode: dry-run` completed `success` (run `49769830693`):
  all four build lanes passed, registry publish and proof steps skipped,
  `release` and `verify` skipped, and 7 workflow artifacts uploaded.
- Upstream coreforge issue #234 asks for the same mode in the shared lane.
- Report: `labs/reports/T218_DRY_RUN_LANE.md`.

## 2026-12-16 - T219: verify-only dispatch and release workflow cleanup

- `.github/workflows/release.yml` drops the stale `dry_run` workflow input,
  the unused `validate` version output, and the unused version read step.
  `tests/test_release.py` pins the cleanup.
- Added `--version` to `integrations/vant/bin/mycelium-db.js` and moved the
  release-artifact registry checks ahead of the coreforge npm/GH trust ladder
  in `publish.yml`, so all four registry checks always run.
- Branch dispatch run `49771771911` (commit `1cd0832`) failed in the coreforge
  npm ladder before the new registry steps because the served 0.3.0
  `mycelium-db --version` returned an empty value.
- Branch dispatch run `49772520809` (commit `c78937e`) skipped `publish`,
  `publish-pypi`, `publish-pypi-native`, `publish-crates`, and `release`.
  The verify job passed `recheck PyPI, native PyPI, npm, and crates.io`:
  `PyPI ok`, `native PyPI ok`, `npm ok`, `crates.io ok`, and
  `release 0.3.0: all registries serve the built artifacts`.
- The verify job still concludes `failure` at `the post-publish trust ladder
  (npm + GH release)`: the served 0.3.0 tarball's installed bin answers `""`
  for `--version`. The branch CLI now supports `--version`, so this check
  passes once the next version is published. No tag or publish was created.
- Checks: release-lane gate PASS, focused release tests 31 passed, Node CLI and
  package tests 65 passed, `check_docs.py` 232 files 0 missing/0 drift,
  `check_release.py` 0.3.0, `git diff --check` clean. Soak pid `3684` alive.
- Follow-up (`471a423`): split the coreforge npm and GitHub Release trust
  ladders into separate steps; the GitHub Release ladder runs even when the
  npm ladder fails. `verify` now requires `release` success for tag/publish
  runs. The `release` job runs only on a tag ref. Manual branch `mode: publish` is
  refused unless the version is already live on npm, PyPI, native PyPI, and
  crates.io. Dry-run jobs use an unprotected `dry-run` environment, native
  artifacts are `native-wheels-*`, and the docs record the verify-only limits
  and current dry-run artifact names. `AGENTS.md` stale notes are fixed.
- Verify-only run `49776496110` (commit `471a423`): the registry step passed
  (`PyPI ok`, `native PyPI ok`, `npm ok`, `crates.io ok`), the npm ladder failed
  on the served 0.3.0 bin, and the GitHub Release ladder ran separately and
  passed (release object, source tarball zero drift, asset sha512 match).
  Publish jobs and `release` were skipped.
- Dry-run run `49776685188` (commit `471a423`) completed `success`: all four
  build lanes passed, 7 artifacts uploaded including `native-wheels-*`, and
  `release` and `verify` were skipped. The unprotected `dry-run` environment did
  not block the jobs.
- Follow-up checks: release-lane gate PASS, focused release tests 33 passed,
  `check_docs.py` 232 files 0 missing/0 drift, `check_release.py` 0.3.0,
  `coreforge check --all` 38 gates (2 skipped), BIRTH-GATE 6 workflows clean,
  `git diff --check` clean. Soak pid `3684` alive.
- Added focused test `test_manual_publish_gate_refuses_unpublished_and_accepts_live_version`
  in `tests/test_release.py`. It runs the extracted workflow gate with fake
  `node` and `curl`, proves an unpublished branch version `9.9.9` is refused,
  and proves a live version `1.2.3` passes after checking all four registry
  URLs without network calls. Focused release tests 34 passed.

## 2026-12-16 - T217-T224: release merge, task renumbering, and roster collection

- PR #117 merged at `542830e`; release tasks are T217-T219 and the SQL lane is
  T220-T223 so the remote T216 q8-cache task keeps its id.
- The browser lab is back in the main nav at `/lab`; `npm run sync` and
  `npm run build` pass with 27/27 pages.
- T224 opens T42/T52 roster collection at issue #119. The packet stays
  `awaiting-votes`, `binding=false`, and `default_changed=false`; ballots are
  refused until all four seats are filled.
- `experiments.lane_vote_collect` adds roster entries and ballots, refuses a
  ballot before `status=open`, and publishes a tally. Tests:
  `tests/test_lane_vote_collect.py` (7).
- Community snapshot regenerated with `roster_status=collecting` and
  `ballots_open=false`; no roster entries or votes were invented.

## 2026-12-16 - T225: maintainer decision for the 6+5 default

- The project does not have four distinct real voters. Aliases and same-owner
  accounts were not used; the four-seat community vote is not claimed.
- `labs/data/lane_vote_packet.json` is `status=decided`, `binding=true` for
  `decision.authority=maintainer`, `community_vote=false`,
  `quorum_met=false`, and `default_changed=false`. The result is
  `keep-e8.v1.d64.b8.q6.r5`.
- `record_maintainer_decision()` and `lane_vote_collect maintainer-decide`
  record the decision, require maintainer sign-off, and refuse to override
  recorded ballots. Tests: `tests/test_lane_vote_collect.py` (9).
- `lane_promotion_gate` now reports `maintainer_decision=true`,
  `maintainer_signoff=true`, `ready_for_binding=true`, and
  `default_changed=false`.
- Community snapshot regenerated with a `decision` record (26 records).
- A future packet can reopen issue #119 if four real people join.

- Native fragment restored to its job (2026-12-16): the dry-run fix landed in
  `.github/workflows/publish.yml` by hand - `needs: publish`, the `verify-only`
  gate, a dry-run `environment`, a smoke install, and mode guards - while
  `lib/publish/lane/jobs/pypi.native.adopter.yml` still described the older job.
  The two disagreed by 51 lines, so the next `coreforge publish declare` would
  have deleted the job's safety and re-rendered a lane that publishes ahead of
  the npm gate. The fragment now carries the job it renders, and its proof step
  is marked `x-proof: true` (coreforge#238/#239) so the renderer composes the
  guard. Checked by rendering to a scratch file: the job matches except `if:`
  ordering. `sync:check` PASS, `coreforge check` 28 gates 0 fails.
- Open: the rest of `publish.yml` is hand-edited in ways the shell cannot
  express - the tag trigger (the adopter template ships it commented out), the
  `concurrency` group, `environment:` on the npm and crates jobs, the header
  prose, and the verify job's `scripts/verify_release.py` recheck of all four
  registries (the verify job is template text, not a fragment). A re-render
  still clobbers all of that, so `publish declare` is unsafe here until the lane
  is either declared tree-owned or the shell learns those knobs.
- The lane is rendered again (2026-12-16, same day): `coreforge#240` added
  `release.tagTrigger` and `release.environments`, so the hand edits that made
  `publish declare` destructive here are now declared config. `site.config.js`
  carries both; the native fragment takes `{{mode_name}}`; `publish declare`
  reproduces `.github/workflows/publish.yml` exactly and the lane audits clean
  for a dry run (every publish step, every proof step, and the crates token
  fetch guarded; release and verify skip at job level). Dropped: the manual
  publish gate, the `check:package` step, the `scripts/verify_release.py`
  recheck (each job proves its own registry), and the environment urls.
- PR #122 closes (2026-12-16): PR #122 is CLEAN on `881c20d7`, all 19 checks green
  (python 3.11/3.12, npm-pack, native-wheel-matrix on 4 os, native-python on 3
  arch, rust, node, web, windows, sql-dialects, python-wheel, docs build,
  scale-gate, sync-check). `tests/test_release.py` follows the rendered lane -
  the tag must equal the packaged version, a branch dispatch passes, each
  publisher job proves its own registry, and `verify` is the two-leg ladder - so
  the five assertions that held the hand edit are gone. `releases.json` was
  regenerated after the changelog entry (the check compares content, not the
  timestamps the generator stamps). Still open, and it is not this PR's to
  prove: the lane's own dry-run dispatch (`mode: dry-run` publishes nothing,
  fetches no credential, reaches no proof) and the first real cut. Depends on
  `coreforge#240` landing first - `tagTrigger`/`environments` are its knobs.
- The pin is the last hand on the wheel: `package.json` still declares
  `coreforge: 1.8.1`, and 1.8.1 has no `tagTrigger`/`environments`, so a
  `coreforge publish declare` run from the pinned tool would strip both back
  out - the destructive path, one version removed. 1.8.4 is not on the registry
  yet, and 1.8.3 does not have the knobs either (checked the published tarball:
  zero matches for `tagTrigger`/`environments`). Order: merge `coreforge#240`,
  fold coreforge's `Unreleased` section into its pending 1.8.4 and tag
  `v1.8.4`, bump this pin to 1.8.4, re-render (byte-identical), then the
  dry-run dispatch and the first real cut. The lane file itself does not need
  the bump to be correct - it is already the rendered bytes - only `declare`
  does.
- The cross-repo audit (2026-12-16) found three things the lane could not say
  for itself, all fixed in `coreforge#240` and re-rendered here:
  - **The pypi and crates proofs had nothing to run.** `npx --no-install
    coreforge verify-release` exits "canceled due to missing packages" when the
    devDependency is not on disk - and both proofs run *after* their publish,
    so the cut would have shipped and then red. Both jobs install the tool now,
    and coreforge's `check-release-lane` refuses the shape.
  - **The crates gate named an environment the registry does not know.**
    crates.io's trusted publisher is registered for `crates-io`; the knob
    emitted `crates`, which fails the OIDC exchange at the first cut. The
    config declares `environments: { crates: 'crates-io' }` now.
  - **The release page carried only the npm tarball.** The renderer's release
    job attaches every artifact the publisher jobs uploaded (wheels, sdist,
    crate), which is the shape the shell already had.
  - Also: the native proof reads its own manifest
    (`crates/mycelium-core/pyproject.toml`) instead of the root python
    package's version; `docs/PUBLISHING.md` lost a bullet describing the
    dropped manual publish gate and stopped claiming verify-only re-checks all
    four registries; `tests/test_release.py` asserts the registered environment
    names.
  - Receipts: `publish declare` reproduces the lane byte for byte on a second
    run, `coreforge check` 28 gates / 12 skipped, `check_docs.py` 246 files
    clean, `generate_releases.py --check` matches, the release tests 28 pass.
  - **The release attached a partial page.** `needs: publish` let it start when
    the npm job finished, so the native wheels (four OSes, minutes later) reached
    their registry and never the release. Re-rendered: `needs` now names all four
    publishers, and the verify leg flattens the scope in the tarball name npm
    actually packs (`@acme/widget` -> `acme-widget-1.2.3.tgz`) instead of asking
    for a file that cannot exist.
  - **crates.io refuses the tool's reads.** `verify-release --crates` sent
    node's default User-Agent, crates.io answered 403, and the ladder polled
    for six minutes and then called a served version missing; the crates job's
    probe read curl's 403 as "not served" and would have republished over it.
    Both fixed in coreforge and re-rendered here. Our own `scripts/*.py` always
    sent a UA - the tree knew the policy, the shared tool did not.
  - **The census read two of our five version surfaces.** `package.json`, a
    root `pyproject.toml` and a root `Cargo.toml` only: the workspace root's
    `[workspace.package]`, the dotted `version.workspace = true` member, and
    `crates/mycelium-core/pyproject.toml` (a separate PyPI project) were never
    compared. Fixed in coreforge; this tree now reports all five at 0.3.0.
  - **`check` is not `sync --check`.** The first push of this branch red both
    the `web` and `sync-check` jobs on one drifted file: a `site.config.js` edit
    needs `coreforge sync` to regenerate `web/src/site.config.js`, and
    `coreforge check` does not look at the derived surfaces. Run both after a
    config edit.
  - **Watch:** the npm verify leg compares the served tarball to `npm pack` of
    the checkout, and that pack set is npm-version sensitive - npm 10 and 11
    include `integrations/vant/README.md`, npm 12 omits it. The lane pins
    `npm@^11` for the publish and uses setup-node's bundled npm for the
    verify, so they agree today; a verify-only run under npm 12 against a
    tarball packed by 11 would red on that one file.

## 2026-12-16 - Docs, fiction, and accuracy pass

- Fixed the fiction-signature gate hits by replacing unsupported "fastest"
  wording with "lowest-latency measured" in `AGENTS.md`, `CHANGELOG.md`,
  `docs/BUDGET.md`, `labs/PRD_FEATURES.md`, `labs/reports/T172_CALIBRATION_SURFACE.md`,
  and the T172 row in `labs/TASKS.md`. Regenerated `web/src/data/releases.json`
  offline for the CHANGELOG change.
- Corrected stale release-lane claims. `AGENTS.md` now says the dry-run run
  `49776685188` is green and non-tag `mode: publish` is accepted only for a
  version already live on all four registries; it no longer says the non-tag
  publish lane is green. `docs/PUBLISHING.md` now describes the T216/T218
  verify flow and explains that `check_published.py` runs before the version
  bump. `scripts/check_published.py` docstring matches.
- Checks: direct fiction-signature gate PASS (440 files scanned, 4 signatures);
  `check_docs.py` 243 files 0 missing/0 drift; `check_release.py` 0.3.0;
  `generate_releases.py --check` matches; release-lane gate PASS;
  `git diff --check` clean. Soak pid `3684` alive.
- Added the `docs/fiction` opt-in marker. `coreforge check --all` now runs
  `FICTION SIGNATURES: PASS (440 files scanned, 4 signatures)` with 39 gates
  ran and 1 skipped (exit 0); `sync:check` and docs checks still pass.

## 2026-12-16 - Multi-area docs, web, and labs accuracy pass

- Read and fixed root docs, `docs/`, web content and SEO, legacy web copy,
  labs PRDs, labs references, and component docs across 76 files. Fixed stale
  SQL, scale, soak, and release claims; added missing CLI, HTTP, connector,
  and sidecar entries; fixed broken links, format issues, fiction wording, and
  SEO descriptions. Updated generated `web/src/site.config.js` and
  `web/src/data/releases.json` from the source changes.
- Checks: `coreforge check --all` 39 gates ran, 1 skipped,
  `FICTION SIGNATURES: PASS (440 files scanned, 4 signatures)`;
  `coreforge sync --check` PASS; `scripts/check_docs.py` 243 files 0 missing/0
  drift; `scripts/check_release.py` 0.3.0; `scripts/generate_releases.py --check`
  matches; `npm run build` 27/27 pages, SEO audit 0 failures, poststruct clean;
  focused tests 59 passed; `git diff --check` clean. Soak pid `3684` alive.

## 2026-12-16 - Second multi-area docs, web, and labs accuracy pass

- Re-read root docs, `docs/`, web content and SEO, legacy web copy, labs PRDs
  and references, and component docs across 72 files. Fixed remaining S3/S5,
  SQLite `ATTACH`, codec, HTTP/SRV, release-verifier, and web copy claims;
  corrected `docs/theme.md` CLI and path references; refreshed generated
  `web/src/site.config.js` and `labs/data/sqlite_corpus_plan.json` from source
  changes. `web/src/data/releases.json` still matches `CHANGELOG.md`.
- Checks: `coreforge check --all` 39 gates ran, 1 skipped,
  `FICTION SIGNATURES: PASS (440 files scanned, 4 signatures)`;
  `coreforge sync --check` PASS; `scripts/check_docs.py` 243 files 0 missing/0
  drift; `scripts/check_release.py` 0.3.0; `scripts/generate_releases.py --check`
  matches; `npm run build` 27/27 pages, SEO audit 0 failures, poststruct clean;
  focused tests 63 passed; `git diff --check` clean. Soak pid `3684` alive
  with 0 errors.

## 2026-12-16 - Third docs, web, and labs refresh

- Re-read and fixed root docs, both halves of `docs/` plus the docs shell,
  React site content and metadata, static web assets and edge docs, the legacy
  web builder, labs PRDs and contracts, labs reports, core/ext source
  docstrings and help text, and tooling/connector/workflow docs across 102
  files. Aligned release-lane claims with PR #124 (the release job waits for
  all four publishers; verify checks npm and the GitHub Release only), fixed
  SQL/HTTP/CLI/connector docs, stale S3/S4/T217/T226 status, docs nav entries,
  the community reader copy, and the legacy IVF speedup number. Left the
  browser reader's missing `snapshot_bytes` check and the stale lane-promotion
  objection text as documented follow-ups.
- Checks: `scripts/check_docs.py` 246 files 0 missing/0 drift;
  `scripts/check_release.py` 0.3.0; `scripts/check_extensions.py` 3 adapters,
  5 connectors, 1 srv manifest; `scripts/generate_releases.py --check` matches;
  `coreforge sync --check` PASS; `coreforge check --all` 36 gates ran, 4
  skipped, `FICTION SIGNATURES: PASS (392 files scanned, 4 signatures)`;
  `npm run build` 27/27 pages, SEO audit 0 failures, poststruct clean; focused
  pytest 75 passed, Node community reader 3 passed; `git diff --check` clean.
  Local soak pid `23896` alive with 0 errors at last check.

## 2026-12-16 - Staging merge, code fixes, and fourth refresh

- Merged latest `staging` (`969b8b6`, PR #125 T230 SQL dialect completion and
  PR #127 CI push-run concurrency) into the branch and resolved the `labs/TASKS.md`
  and `labs/reports/C8_SQL_COMPLETION.md` conflicts.
- `web/public/js/community-reader.mjs` now verifies the pointer's
  `snapshot_bytes` and rejects a missing or invalid size; tests cover a stale
  byte size and a missing pointer size. `experiments/lane_promotion.py` no
  longer emits the stale 7+5 Node conformance objection or next gate;
  `labs/data/lane_promotion_vote.json` and its `web/public/data/` copy were
  regenerated.
- Fourth parallel pass across SQL docs/PRDs, root and release docs, older labs
  reports, React/web content, core SQL docstrings, and the general docs tree
  updated 36 older labs reports and fixed T230 SQL claims, corpus counts
  (PostgreSQL 87/87, MySQL 85/85, SQLite 55/55), the badge/IVF copy, and the
  reader documentation. Checks: `scripts/check_docs.py` 246 files 0 missing/0
  drift; `scripts/check_release.py` 0.3.0; `scripts/check_extensions.py` 3/5/1;
  `scripts/generate_releases.py --check` matches; `coreforge sync --check`
  PASS; `coreforge check --all` 39 ran, 1 skipped; `npm run build` 27/27 pages,
  SEO audit 0 failures, poststruct clean; focused pytest and Node reader tests
  pass; SQL corpora 87/87, 85/85, 55/55; `git diff --check` clean.

## 2026-12-16 - Fifth parallel docs, voice, and labs refresh

- Merged staging `da340d9` (PR #126 crates User-Agent and version census) in
  `442c361` and ran 12 parallel subagents across root docs, both halves of
  `docs/`, React pages and site metadata, static web assets and legacy builder,
  labs PRDs and reports, core/ext docstrings, tooling docs, and a read-only
  cross-voice audit. The pass updated about 129 files to align the hobbyist,
  developer, and agent lanes with `labs/USER_FLOWS.md`, `labs/PRD.md`, the page
  claim pack, and shipped prose rules.
- Fixed historical proof-point labels (`MYCS2` Vant slice and compact E8-PQ
  98.0%), lane-role promotion summaries, T220/T221 corpus context, `ATTACH`
  read/write status, T45 receipt values, and plain-language hobbyist copy.
  Added `labs/PRD_INDEX.md` pointers to the cross-cutting voice guidance in
  `labs/USER_FLOWS.md` and the content/prose packs; there is no
  `PRD_MARKETING.md` in the repo.
- Refreshed generated `web/src/site.config.js` and
  `web/src/data/releases.json`; updated source-wired Research and Community copy
  assertions to match the new wording. Refreshed the 10 Home, Install, and
  Lanes visual baselines from the CI eyes capture and recorded ledger wave
  `row-0004`; `npm run eyes:gate` passes with 24 artifacts explained by 4 rows.
- Closed the npm package gate gap by adding
  `integrations/vant/lib/payload-filter.js`,
  `integrations/vant/lib/sharded-snapshot.js`, and
  `integrations/vant/lib/mycelium-range.js` to `scripts/check-npm-package.cjs`
  and the pack test, and updated the PostgreSQL and MySQL wire-test docstrings
  to name the current wire servers, not a slice.
- Checks: `scripts/check_docs.py` 246 files 0 missing/0 drift;
  `scripts/check_release.py` 0.3.0; `scripts/check_extensions.py` 3 adapters,
  5 connectors, 1 srv manifest; `scripts/generate_releases.py --check` matches;
  `coreforge sync --check` PASS; `coreforge check --all` 39 gates ran, 1 skipped,
  `FICTION SIGNATURES: PASS (436 files scanned, 4 signatures)`;
  `npm run build` 27/27 pages, SEO audit 0 failures, poststruct clean; focused
  pytest 122 passed, 1 deselected (`test_mysql_wire_receipt` requires the dev
  dependency `pymysql`, not installed here); Node community reader 5 passed;
  `node scripts/check-npm-package.cjs` ok; Node package/bootstrap/reader tests
  16 passed; SQL wire tests 4 passed, 1 deselected; `git diff --check` clean.
### The fifth pass: the lane, re-rendered

Re-rendered against coreforge `2d58aa6` (branch `lane/release-lane-knobs`). The diff is the two fixes that matter for this tree:

- **The pypi probe reads the status code.** `curl -sf` failed identically on 404 (new version) and on 403/429/5xx (the index declining), so a refusal would have published over a served version. 200 skip, 404 publish, anything else stops the job.
- **A re-run rewrites the notes.** `gh release edit` in the else branch, so a changelog fix can be landed without hand-editing the release.

Receipts: `publish declare --check` PASS (the lane is exactly what the renderer produces), `coreforge check` 29 gates 0 fails with the new renderer, `RELEASE LANE` PASS (6 jobs), `sync --check` PASS, lane YAML parses.

## 2026-12-16 - Sixth docs, release, and content refresh

- Merged current `staging` (T232/T233 SQL parity, pass7 native README, pass8 CSS
  ownership) before the final checks. Resolved the `docs/SQL.md` `ORDER BY`
  conflict so the MySQL `NULL` ordering and `NULLS FIRST`/`NULLS LAST` rejection
  sit beside the shared scalar-function list, and updated remaining 14-case
  conformance counts in current guidance to 15/15.
- Ran two parallel review waves across root/release/governance docs, all 56
  docs pages, PRDs and guidance, React pages, labs reports, other Markdown,
  source docstrings/CLI help, and test docstrings.
- Updated `README.md`, `HUMANS.md`, `DEPLOY.md`, `docs/PUBLISHING.md`,
  `docs/RELEASES.md`, `labs/PRD_INDEX.md`, `labs/PRD_COMPATIBILITY.md`,
  `labs/README.md`, `AGENTS.md`, and `labs/reports/T180_SQL_JOINS.md` for
  T231, the deterministic `registry_checked_at` stamp, PyPI/crates HTTP status
  probes, the four-wheel native state, and release-note reruns.
- Corrected `docs/SQL.md` join behavior: single-column equi-joins use hash
  buckets, other joins use nested loops, simple inner `COUNT(*)` avoids
  materialization, qualified columns resolve across joins and CTEs, and
  duplicate bare columns raise `42702`. Documented that `EXPLAIN` still labels
  a join node `nested_loop`, that PostgreSQL sorts `NULL` last ascending and
  first descending, that MySQL and SQLite sort `NULL` first ascending and last
  descending, and that MySQL rejects `NULLS FIRST`/`NULLS LAST`. Removed the
  stale `generated_at` fallback from `Releases.jsx`, fixed the
  `tests/test_sql_engine.py` docstring, and normalized the remaining non-report
  em dashes in the labs PRDs.
- Closed remaining content gaps: the HTTP API docs now say the
  `/v1/collections/{name}` routes check the SQL catalog and use the served
  database rather than claiming one route per SQLite table; B1 reports only
  bucketed device-class fields and the committed example matches; lane
  promotion objections/next gates reflect T42a, T42b, and T225 and the public
  JSON copies match; the PR template includes `npm run eyes:check`.
- Updated stale report claims across `labs/reports/` (B1 medians, T36 paths,
  T44D/T44F paths, T56/T57/T72 era notes, T121/T123/T132/T133/T138/T178/
  T179/T184/T186/T187/T191, S3/S3D/S4/S5, SQ5/SQ7/SQ11/SQ21, C1, and E1) and
  refreshed stale docstrings in core/extension/test code without behavior
  changes.
- Checks: `scripts/check_docs.py` 250 files, 0 missing links, 0 drift;
  `scripts/check_release.py` 0.3.0; `scripts/check_extensions.py` 3/5/1;
  `scripts/generate_releases.py --check` matches; focused pytest 137 passed;
  Node bench/community/package tests 13 passed; `npm run build` 27/27 pages
  with SEO audit 0 failures and poststruct clean; `npm run content` passed 32
  gates with 8 tier-3 gates skipped; `npm run doctor` 0 failures; web tests 16
  passed; `npm run sync:check` PASS; `git diff --check` clean. Local
  `npm run eyes:check` is blocked because Chrome lacks `libglib-2.0.so.0`, so
  the four Lanes baselines were refreshed from the CI `eyes-candidates` capture
  and recorded as ledger `row-0005`; `npm run eyes:gate` passes with 24
  artifacts explained by 5 rows.

## 2026-12-17 - Seventh docs, content, and fiction pass

- Ran six parallel review lanes over the docs pages, React site copy and
  metadata, labs PRDs and reports, root and governance docs, source docstrings
  and CLI help, and the merged T233-T236 shard fanout work. Checked claims
  against code, tests, workflows, and committed receipts.
- Fixed T233-T236 accuracy in `docs/BENCHMARK.md`, `docs/GRAPH.md`,
  `docs/SHARDING.md`, `docs/VECTOR_SHARDS.md`, and the T233/T234/T236 reports:
  graph-only and read-only handle signatures, worker defaults, QPS and range
  byte wording, route 24/32 rows, per-worker warmup, and receipt-backed build
  times. Labeled the vector routing task `T233-ROUTING` where IDs contend.
- Aligned remaining numbers and gates: T229 index reduction is 8.6%; the T45
  IVF comparison is 1.13 ms flat ADC and 4.6x at nprobe=4 in `docs/FINDINGS.md`
  and `labs/LAWS.md`; browser copy and docs now say every tier uses the 512 MiB
  estimate and the default 32D 1M tier estimates 355 MiB.
- Refreshed web marketing and hobbyist/developer copy in Home, Hobbyist,
  Developer, Bench, D4Store, and Research, plus the legacy `web_marketing.py`
  body and site metadata. Updated PRDs, labs index, experiments, decisions, and
  the B1 report for T233-T236; added missing docstrings and help for
  `load_vectors=False`, `search_workers`, `index_nprobe`, and the experiment
  flags. Updated root/human docs for T232-T236.
- Checks: `scripts/check_docs.py` 251 files, 0 missing links, 0 drift;
  `scripts/check_release.py` 0.3.0; `scripts/check_extensions.py` 3/5/1;
  `scripts/generate_releases.py --check` matches; `npm run sync:check` PASS;
  `npm run content` 32 gates ran, 8 skipped, with `FICTION SIGNATURES: PASS`
  (441 files, 4 signatures); focused pytest 53 passed, 7 skipped; `npm run build`
  27/27 pages with SEO audit 0 failures and poststruct clean; `npm run doctor`
  0 failures; `npm run eyes:check` PASS 24 slots; `git diff --check` clean.

## 2026-12-17 - T237 R5-R10: SQL dialect compatibility hardening

Recovered the interrupted T237 session and completed six rounds on `staging`.
The package split is unchanged: SQL stays in `mycelium_ext/adapters/sql/` and
`mycelium` core is untouched.

- R5 `288c811`: `UPDATE ... FROM` and `DELETE ... USING`, including qualified
  source rows and alias-aware collection reads. Tests:
  `tests/test_sql_update_from.py`.
- R6 `1de0bd0`: `EXTRACT(field FROM value)` and `DATE_PART('field', value)` on
  PostgreSQL and MySQL, with literal `DEFAULT` handling. Tests:
  `tests/test_sql_extract.py`.
- R7 `a6f3b65`: PostgreSQL/MySQL JSON operators `->`, `->>`, `@>`, `<@`, `#>`,
  `#>>`, `?`, `?&`, and `?|`; plain-key arrows and JSON-path arrays; bounded
  containment recursion. Tests: `tests/test_sql_json_operators.py`.
- R8 `16aca8a`: cross-dialect string and encoding functions. PostgreSQL:
  `format`, `split_part`, `regexp_replace`, `translate`, `initcap`, `md5`,
  `to_hex`, `encode`, `decode`, `quote_ident`, `quote_literal`. MySQL:
  `format`, `printf`, `regexp_replace`, `md5`, `sha1`, `sha2`, `hex`,
  `unhex`, `to_base64`, `from_base64`, `quote`, `locate`, `field`, `elt`.
  SQLite: `printf`, `format`, `unicode`, `char`, `hex`, `unhex`, `quote`,
  `zeroblob`, `iif`, `likely`, `unlikely`. Tests:
  `tests/test_sql_string_functions.py`.
- R9 `32576d0`: `CROSS|INNER|LEFT JOIN LATERAL (SELECT ...) alias` on
  PostgreSQL and MySQL, evaluated once per left row with outer-row column
  resolution; SQLite rejects it. Tests: `tests/test_sql_lateral.py`.
- R10 `3ac1a74`: bounded hostile input. SQL text 4,000,000 characters; string
  and blob results 1,000,000; regex pattern 4,096 and input 1,000,000; JSON
  containment depth 100; JSON path 256 components and 4,096 characters.
  Tests: `tests/test_sql_limits.py`.

Evidence: focused SQL suite 444 passed, 1 skipped; full Python suite 1525
passed, 1 skipped; SQL corpora PostgreSQL 87/87, MySQL 85/85, SQLite 55/55,
all with no failures. `docs/SQL.md` lists the new operators, LATERAL support,
functions, and limits. No PRs were open; the six commits are local on `staging`
and were not pushed from this recovered workspace.

Next: run the PostgreSQL/MySQL wire receipts on the final commit, then decide
whether LATERAL should be extended to table functions. Issue #119 (T42/T52)
remains open; do not invent voters.

## 2026-12-17 - T238: PostgreSQL LATERAL table functions

Checked open PRs first: none. Ran the wire receipts on the T237 commit:
MySQL wire 9/9, MySQL prepared 6/6, and the pgwire/pg8000 plus raw wire tests
9 passed. The receipt files changed only their `generated_at` stamps, so they
were not committed.

Decision: LATERAL should extend to table functions, but only for PostgreSQL.
MySQL uses `JSON_TABLE`, not LATERAL table functions, and SQLite has no LATERAL
support. The implementation therefore adds a PostgreSQL-only
`TableFunctionRef`; it does not claim cross-dialect parity.

- Parser: `TableFunctionRef(name, args, alias, columns, ordinality, lateral)`
  in `mycelium_ext/adapters/sql/parser.py`. `FROM generate_series(...)`,
  `FROM unnest(...)`, and the JSON functions parse as table functions, with
  `WITH ORDINALITY` and `AS alias(column, ...)`. MySQL and SQLite reject them
  with a syntax error.
- Executor: `_table_function_rows` in
  `mycelium_ext/adapters/sql/executor.py`. Supports `generate_series`,
  `unnest`, `json[b]_array_elements[_text]`, `jsonb_each[_text]`,
  `jsonb_object_keys`, and `regexp_split_to_table`. Arguments are evaluated
  with the left row in scope when the function is `LATERAL`; `CROSS`, `INNER`,
  and `LEFT` lateral joins share the derived-table path. Results are capped at
  1,000,000 rows and regex inputs reuse the T237 bounds.
- Tests: `tests/test_sql_table_functions.py` covers series direction and
  ordinality, unnest, JSON arrays/objects, correlated LATERAL expansion, LEFT
  LATERAL null extension, error paths, and the PostgreSQL-only gate.

Evidence: `tests/test_sql_table_functions.py` 6 passed; focused SQL suite 294
passed, 1 skipped; full Python suite 1531 passed, 1 skipped. Docs:
`docs/SQL.md`. Changelog and generated `web/src/data/releases.json`: T238
entry.

Next: consider `JSON_TABLE` as a separate MySQL task rather than bending
LATERAL. Issue #119 (T42/T52) remains open; do not invent voters.

## 2026-12-17 - T239: MySQL JSON_TABLE

Checked PRs first: none open. Pushed the T237/T238 work to `origin/staging`
(`1e6a6d9..43bea6e`) before starting.

Decision: implement `JSON_TABLE` as a MySQL-specific table function, not as a
LATERAL extension. MySQL uses `JSON_TABLE` where PostgreSQL uses set-returning
functions; SQLite has neither. The parser therefore accepts it only in the
MySQL dialect and reports a syntax error elsewhere.

- Parser: `JsonTableRef`, `JsonTableColumn`, and `JsonTableNested` in
  `mycelium_ext/adapters/sql/parser.py`. Supports `COLUMNS (...)`, typed
  `PATH` columns, `FOR ORDINALITY`, `EXISTS PATH`, recursive
  `NESTED [PATH] ... COLUMNS`, and `NULL`/`ERROR`/`DEFAULT` actions for
  `ON EMPTY` and `ON ERROR`.
- Executor: `_json_table_rows` and `_expand_json_table` in
  `mycelium_ext/adapters/sql/executor.py`. JSON paths support `$`, `$.key`,
  `$[n]`, `$[*]`, and combinations such as `$.items[*]`. A `JSON_TABLE` on the
  right side of a join is treated as implicitly lateral, so it can read
  left-row columns; `LEFT JOIN` null-extends an empty result. Results are
  capped at 1,000,000 rows.
- Tests: `tests/test_mysql_json_table.py` covers root arrays, wildcard paths,
  `EXISTS`, nested paths and nested ordinality, empty/error actions, JSON
  columns, star projection, correlated joins, dialect rejection, and invalid
  paths.

Evidence: focused SQL suite 302 passed, 1 skipped; full Python suite 1540
passed, 1 skipped; MySQL corpus 87/87 after adding `json-table-basic` and
`json-table-nested`. Docs: `docs/SQL.md`. Changelog and generated
`web/src/data/releases.json`: T239 entry.

PR #137 (docs refresh pass 7) was merged at `c49dccc` after merging `staging`
into its branch, resolving the `labs/TASKS.md` append conflict, and rerunning
the Windows job that failed once on a connection-reset flake.

Next: run the PostgreSQL/MySQL wire receipts on the combined T238/T239 commit,
then keep `JSON_TABLE` limited to the documented path and action subset.
Issue #119 (T42/T52) remains open; do not invent voters.

## 2026-12-17 - T241: dialect string aggregates

PR #138 (T240 bounded `ShardedSearch`) was merged into `staging` at `90f09ab`
before this task. Local `staging` was fast-forwarded and verified.

Added the missing string aggregate for each dialect: MySQL/SQLite
`group_concat`, MySQL `SEPARATOR`, SQLite's two-argument form, and PostgreSQL
`string_agg`. Nulls are skipped, `DISTINCT` and window aggregates work, results
are capped at 1,000,000 characters, and dialect misuse fails closed.

- Parser: `Function.separator`; `SEPARATOR` is MySQL-only, so PostgreSQL and
  SQLite reject it instead of silently ignoring it.
- Executor: `group_concat` and `string_agg` in `AGGREGATES`; one
  `_string_aggregate()` path serves grouped and window execution. Nested
  aggregates are rejected.
- Tests: `tests/test_sql_string_aggregates.py`; corpus IDs `string-agg`
  (PostgreSQL) and `group-concat` (MySQL, SQLite).

Evidence: PostgreSQL corpus 88/88, MySQL 88/88, SQLite 56/56; shared
conformance 15/15; MySQL wire 9/9 and prepared 6/6; full Python suite 1551
passed, 1 skipped. Report: `labs/reports/T241_STRING_AGGREGATES.md`.

Next: keep `ORDER BY`/`LIMIT` inside string aggregates as an explicit parser
rejection until the argument-list grammar is extended. Issue #119 (T42/T52)
remains open; do not invent voters.

## 2026-12-17 - Eighth docs, content, and usability pass

Aligned docs, marketing copy, CLI help, and lab notes with current staging
through T241, then refreshed the visual matrix for the changed pages.

- Updated SQL and lab references to the current corpora: PostgreSQL 88/88,
  MySQL 88/88, SQLite 56/56, shared conformance 15/15, and the SQLite plan at
  56 cases and 163 steps. Added T237-T241 coverage for JSON operators, `LATERAL`
  and table functions, `JSON_TABLE`, bounded inputs, and string aggregates, and
  removed the stale claim that `LATERAL` remains out of scope.
- Corrected browser-lab wording in docs and lab notes: the worker stops on
  Stop, page leave, or tab close and does not pause while the tab is hidden.
- Simplified hobbyist, developer, and agent copy on Home, Install, Lanes,
  Agent, NotFound, and the content pack. Added an Agent call to action on Home
  and clarified lane and scale labels where `T233-ROUTING` and `T233-SQL`
  can be confused.
- Clarified CLI, install, budget, shard, graph, and vector help and docs using
  the existing receipts. Refreshed visual baselines for Home, Install, Lanes,
  and Lab, including the older inline-code layout change on Lab.

Evidence: `scripts/check_docs.py` 253 files, 0 missing links, 0 drift;
`scripts/check_release.py` 0.3.0; `scripts/check_extensions.py` 3 adapters,
5 connectors, 1 srv manifest; `scripts/generate_releases.py --check` matches;
`npm run sync:check` PASS; `npm run build` 27/27 pages with SEO 0 failures and
poststruct clean; `npm run content` 32 gates, 8 skipped, `FICTION SIGNATURES:`
PASS (451 files, 4 signatures); `npm run doctor` 0 failures; focused pytest
48 passed; `npm run eyes:check` PASS 24 slots; `npm run eyes:gate` 24 artifacts
explained by 6 ledger rows; `git diff --check` clean.

## 2026-12-18 - T228 completion and pass-8 CI alignment

Recorded the completed S5 24-hour soak gate and aligned the pass-8 visual
baselines with the CI renderer.

- Run `49800274737` completed all five segments with `complete=true`, 86,400.048 s
  cumulative active time, 4,182,770 cycles, 403,635,305 operations, 0 soak
  errors, 0 WAL repairs, `verify_ok=true`, p50 8.721 ms, p99 71.989 ms, and RSS
  53.6 -> 242.6 MB. Receipt: `labs/data/t228_soak_24h.json`; report:
  `labs/reports/T228_SOAK_24H.md`. Updated TASKS, PRDs, README, HUMANS, AGENTS,
  and docs to close the open T228 gate.
- The web CI job failed on `eyes:check` because the pass-8 baselines were
  captured with a local font setup. Replaced the 16 refreshed baselines with the
  CI candidates from run `50006827594`: Home and Install carry the copy changes,
  and Lanes and Lab match pass 7. Added ledger row 7.
- Resumed the local `.soak-24h` checkpoint from 29,597.5 s with `--resume`,
  `--retain-cycles 100`, and `--max-rss-mb 512`; it is untracked and continues in
  the background.

Evidence: `labs/.eyes/ledger.json` row 7; `npm run eyes:gate` 24 artifacts
explained by 7 ledger rows; CI comparison of 24 candidates against committed
baselines; `scripts/check_docs.py`, `scripts/check_release.py`,
`scripts/check_extensions.py`, `scripts/generate_releases.py --check`, and
`npm run sync:check` pass.
## 2026-12-18 - the shell drift, the cut, and the releases render

- Four files had been left staged as conflicts by an earlier `coreforge update`
  and never resolved (`docs/shell-cli.md`, `docs/theme.md`, `packs/README.md`,
  `web/index.html`). Merged against the shell's copy, keeping the site's
  `PUBLISHING.md` pointer, the mycelium-content pack section, and the Eyestruct
  visual-test block. `coreforge update` reports no conflicts for them.
- The five `[Unreleased]` sections are `## [0.3.1] - 2026-12-18` now, with T241
  riding along in `### Added` because it merged on staging before the cut. The
  version moved in the same commit across `package.json`, `package-lock.json`,
  `pyproject.toml`, `crates/mycelium-core/pyproject.toml`, `Cargo.toml`,
  `Cargo.lock`, and `mycelium/__init__.py`.
- `npm run build` was failing at the shipped-tree audit: `releases/index.html`
  carried 8 bare source filenames and the filler word "very". Cause was
  `scripts/generate_releases.py` stripping inline-code markers, so a changelog
  entry naming a test file landed in the baked page as prose. The generator keeps
  the backticks, `Releases.jsx` renders them as `<code>`, and the filler word is
  gone. `SHIPPED: PASS`.
- coreforge moved 1.8.1 -> 1.8.3 with a refreshed lockfile. The lane is
  deliberately not re-rendered: 1.8.3 emits a literal `{{mode_name}}` for a
  tree-owned `pypi:native` fragment and the YAML does not parse. Fixed on
  coreforge `main` (1.8.4, unpublished); the lane waits for that bump.
- Two staging merges carry no changelog entry: `90f09abe` (bounded ShardedSearch,
  #138) and `ac08dcf2` (JSON_TABLE typing and path bounds). 0.3.1 ships both and
  mentions neither - worth an entry before the tag.

## 2026-12-18 - T243: ordered string aggregates

PR #141 was merged into `staging` at `fbf242c` after its CI failures were
repaired: the committed browser bench example and `tests/test_package_api.py`
still expected `0.3.0`, while the branch cut `0.3.1`. The example was
regenerated at the current package version and the API test now compares with
`pyproject.toml` instead of a hardcoded release. PR #140 was still a draft then.

T243 extends T241 with aggregate-local ordering for all three dialects:
PostgreSQL `string_agg(expr, delim ORDER BY ...)`, MySQL
`GROUP_CONCAT(expr ORDER BY ... SEPARATOR ...)`, and SQLite
`group_concat(expr, delim ORDER BY ...)`. Multiple keys, `ASC`/`DESC`,
`DISTINCT`, `FILTER`, and window frames are covered; nested aggregates in the
order key raise `42803`. PostgreSQL and SQLite accept `NULLS FIRST`/`LAST`;
MySQL rejects it.

Evidence: PostgreSQL corpus 88/88, MySQL 88/88, SQLite 56/56 (164 steps);
`tests/test_sql_string_aggregates.py` 6 passed; the PostgreSQL and MySQL wire
tests run the ordered form. The 50k-row bench is 168.1 ms unordered vs
309.7 ms ordered, so the unordered path keeps its single-pass fast path.
Report: `labs/reports/T243_ORDERED_STRING_AGGREGATES.md`; receipt:
`labs/data/sql_bench_t243.json`.

PR #142 (`hypha/rd-pass4-review`) was merged into `staging` at `2da1f49` as
`rnd: pass 4 performance work plus review fixes (#142)`. It conflicted only in
`_string_aggregate`; the resolution keeps the PR's streaming distinct handling,
separator aggregate guard, and text cap, and adds the T243 `ORDER BY` path.
Full Python suite 1648 passed, 1 skipped; Node 255 passed; sidecar 29 passed;
all 17 CI checks green.

PR #143 (`lane/vant-contract`) was merged at `f7bcab0`. The sidecar directory
is now a pytest testpath, so every Python CI job runs its 29 wire-contract
tests. The new contract tests require every declared route to have a dispatch
branch and role, keep `read ⊆ write ⊆ admin`, and compare both README route
tables with `server.py`.

PR #144 (`hypha/rd-pass4-fixes`) was merged at `8c7a28b`. The indexed
`search_batch(where=...)` path now forwards `**kwargs`, `nearest_batch_keys`
accepts the same index options as `nearest_batch`, and `docs/SHARDING.md` plus
`docs/VECTOR_SHARDS.md` document generation files, the sidecar lock, shared
readers, and read-only WAL behavior.

`861e103` fixes a soak resume flake: the first segment can overrun its nominal
0.2 s, so a fixed 0.4 s second target could already be satisfied at resume and
the second segment completed with no new cycles. The second target is now
`first["cumulative_seconds"] + 0.4`, which guarantees one more cycle; 5/5 local
runs passed. Full suite after #144: 1683 passed, 1 skipped.

PR #140 (`freebuff/docs-refresh-pass8`) became non-draft and was merged at
`85d91f5` on top of T244. It aligns docs, marketing pages, onboarding, CLI help,
and lab notes with staging through T241/T244, records the completed T228
24-hour soak, and refreshes the CI visual baselines. Its full CI was green.
After the squash, staging's local suite is 1683 passed, 1 skipped; docs and
release checks agree on 0.3.1. The staging test run hit the recurring macOS
runner-capacity failure, was rerun, and passed. No open PRs remain; work is
paused for the other lanes to catch up.

Next: keep `LIMIT` inside string aggregates as an explicit parser rejection.
Issue #119 (T42/T52) remains open; do not invent voters.

## 2026-12-18 - the Vant sidecar's idle test suite

- `[tool.pytest.ini_options] testpaths = ["tests"]` meant the 1,271-line sidecar
  suite (`integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py`) was
  never collected by `python -m pytest -q`, which is what every CI python job
  runs. 29 tests over the wire contract, token roles, WAL replay, lock loss, and
  backup were idle. The sidecar directory is a testpath now.
- The wire contract is pinned by test rather than by memory: declared routes vs
  dispatch branches, role sets (read subset write subset admin), the sidecar
  README table, and the shipped `integrations/vant/README.md` table all have to
  agree. Mutation-checked both directions (a dropped README row and a declared
  route with no branch each fail).
- The shipped README table was missing `/get`, `/get-many`, `/scan`, `/count`;
  added, and the table is now the full contract.
- A per-route role matrix replaces the `/index` + `/reset` spot check: every
  write route refuses a read token, every admin route refuses a write token,
  every read route accepts a read token.
- Verified locally with numpy installed: 252/252 node tests (the 9 earlier
  failures were the missing module, not the code), 1,517 python tests pass with
  2 environmental failures (no `sklearn`, no mysql connector), sidecar 34/34.

## 2026-12-18 - T245: batched all-resident shard search

- `ShardedDB.search_batch(queries, k=10, search_workers=None,
  batch_queries=False)` returns one top-k list per query in input order. The
  default keeps the per-query `search` path; `batch_queries=True` sends the
  whole list to each shard's `nearest_batch()` once and merges each query by
  `(distance, key)`.
- `experiments/product_fanout.py --batch-queries` now measures the all-resident
  `ShardedDB` path, not only bounded `ShardedSearch`.
- True SIFT 1M, 8 compact graph shards, `M=12`, 100 queries, 1.000 recall@10:
  per-query 594 QPS at four workers; batch 928 QPS at four workers (1.56x).
  Batch at one worker is 876 QPS vs 273 QPS per-query. Receipts:
  `labs/data/product_fanout_sift1m_vectors_t245.json`,
  `labs/data/product_fanout_sift1m_batch_t245.json`; report:
  `labs/reports/T245_SHARDEDDB_BATCH.md`.
- Branch cleanup: remote and local now carry only `main` and `staging`.
  `archive/hypha`, `archive/hypha-old`, and the T245 feature branch were
  removed after the PR merged.
- PR #145 squash-merged at `5b01084`; `staging` was fast-forwarded to `main`
  at the same commit.
- Tests: `tests/test_sharding.py` 9 passed; `tests/test_product_fanout.py` 5
  passed; docs link check clean.

## 2026-12-18 - T246: join-side payload-index pushdown

- Recovered the paused SQL lane from `staging` at `548f24f` and continued the
  PostgreSQL/MySQL/SQLite compatibility work.
- `_collection_rows()` now translates the join-side predicates it already
  pushes down through `planner.to_json_filter()` and reads candidates with
  `db.scan(where=...)`. The exact SQL predicate still runs as a guard, so an
  unsupported or conservative translation cannot change results. MySQL text
  predicates and other untranslatable expressions keep the old full scan.
- `_fast_join_count_direct()` uses the same filtered entries and no longer
  bails out when every pushed predicate is a simple equality. That restores the
  index path for the common `JOIN ... WHERE right.column = value` count.
- 50k rows, d8, best of 5: filtered join 83.71 -> 44.76 ms (1.87x); filtered
  join count 141.72 -> 26.78 ms (5.29x). A range matching half the table stays
  flat (151.83 -> 154.06 ms) because the index cannot prune enough rows.
  Receipts: `labs/data/sql_join_probe_t246.json`,
  `labs/data/sql_bench_t246.json`; report:
  `labs/reports/T246_SQL_JOIN_INDEX.md`.
- Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; focused SQL suite 472
  passed, 1 skipped. Docs: `docs/SQL.md`, `labs/PRD_COMPATIBILITY.md`.
- Join-key index lookups remain open; this pass only pushes side predicates.

## 2026-12-18 - T248/T247: durability matrix and site pre-pilot

- T248 adds six failure scenarios to `experiments/reliability.py`: snapshot
  `fsync` `ENOSPC`, backup `fsync` `ENOSPC`, read-only media, shard manifest
  commit failure, reader-blocks-writer lock order, and restore after a failed
  backup. The receipt is `labs/data/t248_reliability.json`: 23 scenarios,
  0 failed, 100/100 malformed `MYCS3` and `MYCS4` rejected, 100/100 mutated WAL
  opens reported a repair, 10 s soak 30,217 operations with 0 errors.
- The shard failure check expects the acknowledged write to replay from the old
  WAL after the manifest replace fails; the manifest stays the commit point.
- T247 adds `experiments/site_pilot.py` and `tests/test_site_pilot.py`. The
  local pre-pilot builds 100k x 128D flat, runs 100 searches at 255.44 QPS and
  p99 6.73 ms, survives a `SIGKILL` after 8 fsync'd writes, runs 211 operations
  with WAN sockets blocked, starts a read-only HTTP replica, and restores an
  18.72 MB backup with 100,219 records. Receipt:
  `labs/data/site_pilot_pre_t247.json`; report:
  `labs/reports/T247_SITE_PREPILOT.md`.
- Added `docs/SITE_SECURITY.md` with the site threat model, authorization
  matrix, resource limits, path rules, test map, and residual risks; added
  `tests/test_site_security.py` to prove `/health` and `/v1/metrics` do not
  echo the bearer token.
- S7 remains open: the durable-host run needs a host firewall or loopback-only
  namespace, a 10-minute outage, and a read-only replica from an immutable
  snapshot.

## 2026-12-18 - T247-SQL: bounded left-value join-key pruning

- Continued from `fba1d77` (T246). `_join_index_filter()` now derives a
  join-key `$in` filter from the filtered left side of an inner or left
  equi-join and passes it to the right `_collection_rows()` scan. The exact
  join and exact SQL predicates still run.
- Bounds: at most 10,000 left rows, at most 4,096 distinct values, scalar
  finite values only, no primary-key/`rowid`/vector keys, no CTEs/views,
  no right/full joins, and no string pushdown when the adapter has a
  non-binary text collation.
- `_fast_join_count_direct()` collects the filtered left values once and uses
  the same right prefilter. It checks `payload_candidates()` before scanning,
  so a broad left range keeps the old path instead of adding a second left
  scan.
- 50k rows, d8, best of 5 against `fba1d77`: left-filtered join 67.92 ->
  7.96 ms (8.53x); left-filtered count 29.01 -> 5.70 ms (5.09x); right-filtered
  join control 45.02 -> 46.25 ms; left range count 160.03 -> 160.46 ms.
  Receipts: `labs/data/sql_join_probe_t247.json`,
  `labs/data/sql_bench_t247.json`; report:
  `labs/reports/T247_SQL_JOIN_KEY_INDEX.md`.
- Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56. Full Python suite
  1695 passed, 1 skipped. Added a MySQL case-insensitive join test so text
  keys keep the fallback. Regenerated the MySQL corpus receipt because it was
  missing the T244 multi-expression `GROUP_CONCAT` step. Docs: `docs/SQL.md`,
  `labs/PRD_COMPATIBILITY.md`, `AGENTS.md`, `CHANGELOG.md`.
- Next SQL work: per-left-row join-key probes for a large left side, and
  right/full join pruning that preserves unmatched right rows.

## 2026-12-18 - T249-SQL: filtered-right-side join-key pruning

- `_join_index_filter()` takes a `source_side`. It reads distinct join values
  from the filtered side and builds the `$in` filter for the other side's
  payload index. Inner joins work in either direction; a left join only prunes
  its right side, and a right join only prunes its left side.
- `_relation_rows()` reverses materialization for an inner or right join when
  only the right side has a pushed predicate. It materializes the right side
  first, derives the left filter, then materializes the left side with that
  filter. Unmatched right rows still emit for a right join.
- `_fast_join_count_direct()` collects the filtered right values while it
  builds the hash counts, then scans only the matching left rows. It falls back
  to the full left scan when the filtered right side exceeds 10,000 rows or
  4,096 distinct values.
- 50k rows, d8, best of 5 against T247: right-filtered join 46.26 -> 6.94 ms
  (6.67x); right-filtered count 28.47 -> 5.50 ms (5.18x); left-filtered join
  and count flat at 8.02 -> 7.90 ms and 5.58 -> 5.66 ms. Receipts:
  `labs/data/sql_join_probe_t249.json`, `labs/data/sql_bench_t249.json`;
  report: `labs/reports/T249_SQL_REVERSE_JOIN_INDEX.md`.
- Corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; full Python suite
  1697 passed, 1 skipped. Added inner-reverse and right-join-unmatched tests.
  Docs: `docs/SQL.md`, `labs/PRD_COMPATIBILITY.md`, `labs/PRD_INDEX.md`,
  `AGENTS.md`, `CHANGELOG.md`.
- Next SQL work: per-row join-key probes for a large filtered side, composite
  join keys, and index-aware `ORDER BY` combined with joins.

## 2026-12-18 - T251-PERF: batched vector-shard search and faster routing

- `VectorShardedDB.search_batch(..., batch_queries=True)` routes all queries
  once, groups them by routed shard, calls each shard's `nearest_batch()` once,
  and merges each query by `(distance, key)`. The default keeps the per-query
  path.
- `VectorShardSpec.route_batch()` returns one routed shard list per query with
  one batched centroid pass. `partition_records()` routes in 8,192-record
  chunks. Training uses guarded dot-product ranking with exact reranking near
  ties or large offsets, and k-means++ uses chunked exact distances.
- 50k x 64D clustered, 8 shards, flat, 100 queries: batch search 1.2-3.0x
  faster than per-query at identical keys and exact recall; training 2.1-2.6x,
  `route_batch()` 7.5-10x, partitioning 4.8-5.3x. Seeded spec hashes unchanged.
  Receipt: `labs/data/vector_shard_batch_t251.json`; report:
  `labs/reports/T251_VECTOR_SHARD_BATCH.md`.
- Full Python suite on the merged staging base: 1673 passed, 32 skipped.
  Focused vector-shard tests: 51 passed. Docs: `docs/VECTOR_SHARDS.md`.

## 2026-12-18 - T250-PERF/T252-PERF: filtered search and bulk delete

- T250: `MyceliumDB.search()` and `search_batch()` apply the compiled payload
  predicate to the conservative candidate set before ranking, then rank only
  matching keys with `k`. Filtered batch search is 9-21x faster on the 50k x
  64D benchmark with identical result digests. Receipt:
  `labs/data/filtered_search_t250.json`; report:
  `labs/reports/T250_FILTERED_SEARCH_PREFILTER.md`.
- T252: `PayloadIndex.remove_many()` and `MyceliumKV._delete_keys()` compact a
  large delete batch in one pass when it covers at least 1/32 of the store.
  Scattered-half `delete_many` is 3.8-4.8x faster, a 10% delete 2.7-3.4x, and
  `delete_where` 2.3-3.1x on 50k x 16D with a loaded index; WAL, insertion
  order, revision, cache, and reopen semantics are unchanged. Receipt:
  `labs/data/bulk_delete_t252.json`; report:
  `labs/reports/T252_BULK_DELETE_PAYLOAD_INDEX.md`.

## 2026-12-18 - T253-PERF: exact payload candidates

- `exact_candidate_keys()` skips the redundant compiled-predicate pass when the
  payload-index plan already returns the exact matching set. Conservative plans
  still check every candidate.
- 50k x 64D, 16 queries: equality, range, and `$or` filtered search improve
  1.6-3.0x for single and batch paths with identical digests. Receipt:
  `labs/data/filtered_search_t253.json`; report:
  `labs/reports/T253_FILTERED_SEARCH_EXACT_CANDIDATES.md`.
- Added exact/fallback parity tests in `tests/test_payload_index.py` and
  additional operator coverage in `tests/test_filtered_search_prefilter.py`.

## 2026-12-18 - T254-OPS: task key protocol

- Draft PRs #148 and #149 chose task IDs against staging only: #148 claimed
  T249 beside merged T249-SQL, and #149 hid T251 in a changed file while its
  title said T250. Both are now merged as T251-PERF and T250-PERF/T252-PERF.
- Canonical keys are `T###-LANE`. The main thread allocates before a branch
  starts; subagents receive the key in their launch prompt and must not choose
  their own. Unmerged work renumbers; merged IDs are frozen.
- `scripts/task_ids.py next --lane LANE` scans TASKS, reports, receipts, and
  open PR titles/bodies/files. `check` runs in CI. Tests:
  `tests/test_task_ids.py`; report:
  `labs/reports/T254_OPS_TASK_ID_PROTOCOL.md`; receipt:
  `labs/data/task_ids_t254.json`.

## 2026-12-18 - T255-OPS-W4ERA: five-character task nonces

- New keys are `T###-LANE-<nonce>` with a five-character Crockford Base32
  nonce (`0123456789ABCDEFGHJKMNPQRSTVWXYZ`). Legacy T1-T254 keys without a
  nonce remain valid.
- `scripts/task_ids.py next` now generates the nonce; `check` rejects duplicate
  full keys, duplicate base keys, and new keys without a nonce. `--root`,
  `--artifact-dir`, `--lane-required-from`, and `--nonce-required-from` make the
  checker portable.
- Portable protocol: `docs/TASK_IDS.md`. Tests: `tests/test_task_ids.py`;
  report: `labs/reports/T255_OPS_TASK_ID_NONCE.md`; receipt:
  `labs/data/task_ids_t255.json`.
- Next SQL key: run the allocator after this task closes.

## 2026-12-18 - T256-SQL-EVASZ: composite equi-join keys

- `_equi_join_keys()` now returns a list of equality pairs. It collects every
  `ColumnRef = ColumnRef` pair under an `AND`, dedupes them, and supports
  multi-column `USING`. `OR` and other nodes yield no pair, so the exact join
  condition still runs.
- `_hash_join()` buckets and probes on the tuple of key values. A `NULL` in any
  key column does not match, which preserves equi-join null semantics.
- `_join_index_filter()` builds one bounded `$in` filter per key column and
  combines them with `$and`. The target payload index still prunes before the
  target side is materialized.
- `_fast_join_count()` uses the composite hash path. The single-key direct
  count is unchanged; T257 adds the direct composite count.
- 5k x d8, best of 3: composite `ON` 156.63 -> 0.41 ms (382x), `USING`
  30.82 -> 0.42 ms (73x), composite count 171.91 -> 17.86 ms (9.6x). At 50k
  the composite `ON` join is 1.37 ms and `USING` is 1.29 ms; the old 50k case
  failed the row estimate before pruning.
- Tests `tests/test_sql_c4.py` (23 passed), SQL modules 92 passed, full suite 1735
  passed, 1 skipped, corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56. Receipt
  `labs/data/join_probe_t256_evasz.json`; report
  `labs/reports/T256_SQL_EVASZ_COMPOSITE_JOIN.md`.
- Next SQL work: per-row probes above the 10k bound and index-aware `ORDER BY`
  with joins.

## 2026-12-18 - T257-SQL-TVGD4: composite fast join count

- `_fast_join_count_direct()` now accepts lists of key columns, reads a tuple of
  values per row, keys the right hash counts by the tuple, and combines one
  `$in` filter per key column.
- `_fast_join_count_single()` keeps the previous scalar implementation for the
  one-column case. The first generalized version slowed single-key
  `join_count` from about 62 ms to 238 ms at 50k; the scalar path restores it.
- Composite `COUNT(*)` 5k x d8: 171.91 -> 0.19 ms against the nested-loop
  baseline, and 17.86 -> 0.19 ms against the T256 general hash fallback.
  50k: 205.77 -> 0.75 ms. Single-key controls: `join_count` 62.35 ms and
  filtered count 5.84 ms at 50k.
- Tests `tests/test_sql_c4.py` (23 passed), SQL modules 92 passed, full suite 1735
  passed, 1 skipped, corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56. Receipt
  `labs/data/join_count_probe_t257_tvgd4.json`; report
  `labs/reports/T257_SQL_TVGD4_COMPOSITE_FAST_COUNT.md`.
- Next SQL work: per-row probes above the 10k bound and index-aware `ORDER BY`
  with joins.

## 2026-12-20 - T274-OPS-CWJ1A: coreforge 1.9.0 and 0.3.1 release

- `coreforge` moves from exact 1.8.3 to exact 1.9.0. `coreforge update`,
  `sync`, `publish declare --check`, and `doctor` pass; `doctor` reports 40
  gates, 1 skipped, 0 failures. `publish declare` re-rendered the lane from
  `site.config.js`; `publish declare --check` now matches the installed
  renderer.
- 1.9.0 brings the npm E404/registry-failure probe, PyPI/crates 30s bounds,
  npm `private` refusal, prerelease `next` dist-tag, GitHub prerelease flag,
  light-default manifest fix, update fixed point, and adopter CI guards. The
  site-owned `.btn` font override is removed now that the shell ships it.
- The six why/what/how shared-page seams remain unseeded; the current 27-route
  site is unchanged. `coreforge update --check` reports them as `needs` but
  exits 0.
- Release 0.3.1: tag `v0.3.1` is at `011b061`. Run 50580601091 first failed
  at npm with `ENEEDAUTH`; a diagnostic proved GitHub OIDC worked (200) but the
  npm exchange returned 404 `OIDC token exchange error - package not found`.
  The trusted publisher was renewed. Attempt 2 published npm, PyPI, and
  crates.io; the native x86_64 wheel landed, but the arm, macOS, and Windows
  jobs failed because `pypa/gh-action-pypi-publish` is a Linux-only Docker
  action.
- Lane fix: the native fragment keeps the action on `ubuntu-latest` and uses
  `scripts/pypi_oidc_publish.py` for the arm, macOS, and Windows runners; the
  script performs the same OIDC audience and mint-token exchange, then calls
  twine. The proof step now declares `shell: bash` because Windows defaults to
  pwsh and cannot parse the `for ...; do` loop.
- Run 50582793223 is fully green: npm, PyPI, native PyPI (all four wheels),
  crates.io, release, and verify. All four public projects serve 0.3.1. The
  GitHub Release carries the npm tarball, four native wheels, and the served
  `.crate`. The crate asset was attached from crates.io because the recovery
  dispatch skipped `cargo package` once the version was already served; a
  first cut still uploads it from the lane.
- `python scripts/check_published.py` reports all four registries at 0.3.1.
  The release ledger was regenerated and the site was rebuilt.
## 2026-12-20 - T259-SQL-QYCFV: vector index for `ORDER BY` with a join

- `ORDER BY d.embedding <-> $1 LIMIT n` over an `INNER` or `LEFT` join now
  searches the driving table through the vector index for `OFFSET + LIMIT`
  rows and joins only those rows. Before, the executor materialized both
  sides and sorted every joined row, so a large pair failed the 1M-row join
  cap with `54000`.
- `planner.find_vector_order()` takes the driving alias and an optional
  `qualified_only` flag. `executor._VectorJoinPlan` and `_vector_join_plan()`
  describe the plan; `_vector_join_rows()` runs it before `_fast_join_count()`.
- The right side must be unique on its join keys (a primary key or a subset of
  it). The search deepens in doubling steps when the right side has no match,
  up to 100,000 rows. Driving-side predicates are pushed into the search;
  other-side predicates stay on the right scan; a cross-side predicate falls
  back. Descending order, non-L2 metrics, `RIGHT`/`FULL` joins, subqueries,
  CTEs, and non-unique right sides also fall back.
- `_join_order_needs_vector()` loads leaf vectors for the scan fallback when an
  `ORDER BY` reads a vector column. Before this, a descending or non-L2 vector
  order over a join failed with `column does not exist`.
- `EXPLAIN` reports `strategy: vector_join`; `EXPLAIN QUERY PLAN` renders
  `SEARCH <table> USING INDEX <index>`.
- 50k x 64D, 100 tenants, best of 5: inner 1.03 ms and left 1.00 ms where the
  scan join raises `54000`; filtered inner 20.06 ms. Below the cap, inner
  2k/5k/10k is 0.63/0.68/0.97 ms against 33.44/83.86/171.34 ms
  (53x/123x/177x), filtered 1.23/1.96/3.57 ms against 27.17/66.25/137.21 ms,
  with identical rows. The outer `WHERE` runs inside the deepening loop, so a
  right-side predicate on a left join (which drops the NULL side) keeps the
  search going until enough rows survive; a randomized 1,755-case sweep over
  dims 4/8/16, 3-60 tenants, offsets, and filters matches the scan join.
- Tests `tests/test_sql_vector_join.py` (69), full suite 1764 passed, 38
  skipped; corpora PostgreSQL 88/88, MySQL 88/88, SQLite 56/56; shared
  conformance 15/15. Receipt `labs/data/sql_vector_join_t259.json`; report
  `labs/reports/T259_SQL_VECTOR_JOIN.md`.
- Next SQL work: per-row probes above the 10k bound, composite join keys for
  the vector join, and calibrated recall.

## 2026-12-21 -- Rust /srv runtime (T316-SYN-P0QY8)

`srv/rust/` is the optional third `/srv` runtime, beside Python and Julia. It
serves `/health`, `/call`, and `/stop` with `echo`, `l2_topk`,
`snapshot_stats`, and `search`. `search` reads a `MYCS3` snapshot under
`MYCELIUM_SRV_DATA` and decodes its codes with `mycelium-core`, so the
portable format is searchable from Rust without Python or Node.

- 8 tests: golden `l2_topk` (`[0,0]`, `[[1,0],[0,2]]` -> `[0,1]`, `[1.0,4.0]`),
  `echo`, reserved/unknown names, manifest, `snapshot_stats` + `search` +
  `search_batch` over a real `MYCS3` fixture, path-traversal refusals, HTTP
  round-trip + token auth.
- `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`
  clean; `rust-srv` CI job added.
- `search_batch` and a decoded-snapshot cache (path/length/mtime, up to eight)
  landed for synmergia, the first consumer: `search` p50 3.74 ms (267 q/s),
  `search_batch` 339 q/s, above the 236 q/s numpy baseline over the same rows.
- `labs/PRD_RUST_SRV.md` records what the core must keep public (`read_snapshot`,
  `Snapshot::codec`/`codec_codes`, `Codec::decode`/`encode`, `write_snapshot`),
  the fixture ask, and the extension scenarios.

## 2026-12-21d -- /srv shared fixture + payload filter (T318-SYN-R7HTM)

- `srv/rust/tests/fixtures/`: a committed `MYCS3` (`corpus.mycs3`) and its
  `expected.json`, regenerated by `make_fixture.py`. `tests/test_srv_fixture.py`
  (Python) and `committed_fixture_matches_expected` (Rust) assert the same
  top-k, so the fixture is the three-runtime contract.
- `search`/`search_batch` take an optional `where` payload equality filter;
  the decoded snapshot cache carries `keys`/`payloads` beside the rows.
- 11/11 Rust tests, the Python fixture test, `coreforge check` and `doctor`
  clean.

## 2026-12-21e -- SQL engine honours open fsync (T319-SYN-B91GQ)

- `Engine.__init__`/`fork` forced `store.fsync` on from the synchronous
  PRAGMA default, so a `MyceliumDB.open(fsync=False)` still fsynced every
  WAL append: the migration benchmark measured 0.25 s of 0.35 s in
  `posix.fsync` for 200 updates. The engine now leaves `fsync` off when the
  caller disabled it; `PRAGMA synchronous` still sets it explicitly.
- `tests/test_sql_fsync_guard.py` pins all three legs (off stays off, on
  stays on, the pragma wins). Corpora: sqlite 59/59, postgres 90/90, mysql
  90/90.
- synmergia's migration benchmark: update 820 -> 5,166/s, delete 435 ->
  972/s. The remaining range gap (68 vs 2,210/s) needs the payload-index
  pushdown lane.

## 2026-12-21f -- pushdown, cache, batch and vectorless lanes (T322-SYN-78VEE)

- **SQL range pushdown with a homogeneity guard.** `Engine._homogeneous_range_filter`
  pushes `<`/`<=`/`>`/`>=` into the payload index only when the field holds a
  single kind (`MyceliumDB.payload_field_kinds`), because the store's `$gt` is
  same-kind while SQL orders across storage classes. A mixed field keeps the
  exact full scan. `range` 116 -> 232 q/s.
- **Batch KV door measured.** `put_many` 306k/s, `delete_many` 478k/s vs
  789/s per key; eviction must batch.
- **Cache arm.** `mycelium.cache.MyceliumCache` (TTL, `incr`, `set_nx`,
  `evict_expired`) over reserved payload fields, with an injectable clock.
- **Vector-less tables.** `put(None)`/`put_many(None)`,
  `Catalog.from_store(vector=None)` and an INSERT without a vector.
- Tests: 3 + 7 + 2 new legs; corpora sqlite 59/59, postgres 90/90, mysql 90/90.

## 2026-12-21g -- ANN, try_get and the DDL receipt (T069-SYN-X9RDB)

- **`db.try_get()`** is the soft door (`None` on a miss); `get` stays strict
  (`KeyError`). The strict contract is load-bearing: the HTTP layer maps it to
  a 404, the CLI to an exit code, and the FK checks to a refusal -- a baseline
  run with `get` returning None failed 17 of those protocol tests.
- **`mycelium.ann.IvfIndex`**: a numpy k-means coarse quantizer plus inverted
  file, no new dependency. Clustered 5k x 64: recall@10 1.000 at 2.2x exact
  (nprobe=2); random data needs nprobe=32 for 0.91 and is slower than exact
  at 5k rows, so exact stays the default.
- **DDL persists**: `CREATE TABLE` already writes the catalog's `schema.json`;
  `tests/test_sql_ddl.py` proves an empty declared table survives a reopen and
  accepts an INSERT. The report's DDL gap was stale.
- **Bulk `UPDATE` measured** (synmergia's benchmark): 8.2 statements/s vs
  sqlite's 2,271; the per-row payload-index `replace` is 33% of a bulk
  statement, the next lever.

## 2026-12-21h -- the world ledger and batched index replace (T069-SYN-96MXM)

- **`mycelium/world.py`** implements the PRD_GAMES G1 ledger: `World.create/open`,
  `record_tick` (one `write_batch` frame: tick + actions + head), `verify`
  (gap / chain / hash / head, naming the first bad tick), and
  `replay(handler)` (hash-checked, naming the first divergence). A 1,000-tick
  ledger with two actions per tick commits at **16,392 ticks/s** (0.06 ms per
  tick) and verifies in 10 ms.
- **`PayloadIndex.replace_many`**: a batch replace merges each affected ordered
  view once instead of insorting per row, and the SQL bulk-put path uses it.
  The multi-row UPDATE is still ~9 statements/s: per-row Python evaluation and
  WAL encode dominate, not the index (profiled).
- **`store.write_batch` accepts `vector: None`**, so ledger records are
  vectorless through the batch door the same way `db.put(None)` allows it.

## 2026-12-21i -- world schema, idem, presence, checkpoints (T069-SYN-96MXM G2-G5)

- **G2 `schemas/world.schema.json`** covers the world meta, tick and action
  records; the test validates real records and refuses a missing hash, a bad
  hex digest, a negative tick, a wrong schema const and an action without
  `actor`/`op`/`args`.
- **G3 idem index**: `world:<id>:idem:<key>` is written in the tick's own frame;
  a re-sent key is counted in `duplicates` and dropped, `World.applied(key)`
  resolves the first application, and a duplicate inside one tick counts once.
- **G4 presence leases**: `heartbeat` folds with `compare_and_set` (three
  attempts, then a named refusal); `presence(now)` splits live/expired and
  `collect_expired(now)` collects. An expired lease is re-takeable by design.
- **G5 checkpoints**: `checkpoint(path)` exports the compact store to a MYCS
  snapshot and writes `world:<id>:checkpoint:<tick>`; `restore(path)` opens the
  copy and verifies the same chain; `retain_checkpoints(keep)` drops stale
  manifests and their files. A non-compact store is refused by name.
## 2026-12-21j -- replace_many diffs fields (T069-SYN-96MXM index lane)

- A bulk replace now removes and re-adds **only the fields that changed**
  (added, removed, or a different canonical value), in one pass of removals and
  one of additions; each affected ordered view is merged once. Unchanged
  fields keep their postings.
- The SQL bulk `UPDATE` moves 8.8 -> **10.0 statements/s** (8.2 -> 10.0 across
  both index steps). The profile now puts WAL encode and per-row predicate/SET
  evaluation on top; the index is no longer a leading cost.
## 2026-12-21k -- the C ABI v2 reader (T069-SYN-96MXM G8)

- `capi/` is a `cdylib` over `mycelium-rust-srv`: `myc_open`, `myc_stats`,
  `myc_search`, `myc_verify`, `myc_close`, `myc_free`, `myc_last_error`, with
  `include/myc.h` and a ctypes smoke test that matches Rust top-k against the
  Python `db.search` on a real MYCS export.
- Panics never cross the boundary (`catch_unwind` on every entry point); a
  missing root returns null with a named error.
- `myc_tick`/`myc_put_many` are the **write** door: they belong to the
  authoritative Python store (`mycelium.world.World`) and answer
  `MYC_E_UNSUPPORTED` with that reason on `myc_last_error` -- a named boundary,
  not a stub pretending to write.
- `test.yml` gains a `capi` job: fmt, clippy -D warnings, `cargo test`, build,
  and the ctypes smoke.
## 2026-12-21l - G6 replay test, G10 tick receipt, and the SET-evaluation A/B

Task key: `T069-SYN-96MXM`. Lane: PRD_GAMES G6 (replay with first-divergence
reporting) and G10 (the 1,000-tick receipt), both over the merged G1-G5 ledger.

**G6.** `tests/test_world_replay.py` drives a handler with non-trivial state
(position, gold, inventory) through four legs: a full 60-tick replay matches
every hash; a handler that drifts at tick 30 is reported as
`first_divergence: 30` with `hashes_checked: 30`; a mid-chain replay from tick
10 works when the caller seeds the prefix state (the PRD's replay is from
genesis by default); and a tampered tick record fails `verify()` at that tick
AND shows up as the replay's first divergence.

**G10.** `python -m experiments.game_tick_receipt` commits 1,000 ticks at 10 Hz
and at 20 Hz through `record_tick` (one `write_batch` frame each), measures the
per-tick commit latency, the store bytes per tick, `verify()`, a full replay,
and a checkpoint write/restore. `labs/data/game_tick_receipt.json` is the
committed receipt (`--no-sleep` exists for CI; the receipt uses the wall-clock
cadence):

| rate | p50 | p99 | budget | bytes/tick | verify | replay | checkpoint | restore |
|---|---|---|---|---|---|---|---|---|
| 10 Hz | 0.17 ms | 0.25 ms | 100 ms | 157.6 | ok | verified | 38 ms | 14 ms |
| 20 Hz | 0.15 ms | 0.21 ms | 50 ms | 157.6 | ok | verified | 37 ms | 13 ms |

**The SET-evaluation A/B was neutral and the change was reverted.** Hoisting
constant (`Literal`/`Param`) assignments out of `_update`'s row loop measured
7.8 vs 7.7 statements/s on the 5k x 10 bulk bench - noise, so the change was
dropped rather than kept as unmeasured complexity. The profile after the
changed-fields index apply, per 5,000-row statement (0.405 s): `_update` own
0.041, `put_many` 0.207 (half), `_apply_payload_index_batch` 0.100 with
`replace_many` 0.098, `_append_log` 0.073. The index is still ~24% of a bulk
statement, and the honest remaining lever is STRUCTURAL, not micro: the
executor knows which columns it assigned, so a delta door
(`put_many(..., deltas=...)` applying the changed postings directly) would skip
the per-row old-payload diff and canonicalisation entirely. That is the next
speed task, named here so it is not re-guessed.

## 2026-12-21m - G7: the Godot 4.7.2 demo runs (range reads, chain, branches)

Task key: `T069-SYN-96MXM`. Lane: PRD_GAMES G7, run for real on Godot
`4.7.2.stable.official.ed1daf0bf` (headless) against a `MYCS4` pack served over
HTTP Range.

`examples/godot/` holds the demo: `make_pack.py` builds a 300-tick world ledger
and exports it as MYCS4, `serve.py` serves that one file with 206 responses,
and `demo.gd` (a `SceneTree` script) reads the header, the section directory,
the manifest, the record index and the key blob over ranges, then one tick
record per read. It recomputes every chain hash in GDScript
(`sha256(canonical({actions_digest, prev_hash, state_hash, tick}))`), walks the
`prev_hash` links, and writes/restores one branch file per playtest.

Receipt (`labs/reports/godot_demo_2026-12-21.md`), 165,320-byte pack, 601 keys:

| run | ranges | bytes read | of pack | chain | head record | branches |
|---|---|---|---|---|---|---|
| `--chain=64 --playtests=3` | 146 | 62,787 | 38.0% | 64 ticks, 0 failures | 356 B | 3/3 |
| `--chain=1 --playtests=1` | 12 | 36,791 | 22.3% | 1 tick, 0 failures | 356 B | 1/1 |

The 22.3% floor is the DIRECTORY (record index + key blob), read once; a tick
record is 356 B, so a client that caches the directory reads one small range
per tick. The full run's 38.0% is the 64-tick chain check plus 3 branch
writes and 3 restores - never the whole pack.

Two defects the demo found in itself, both worth remembering:

- **A downward chain walk compares the record ABOVE's `prev_hash`, not the
  current record's.** The first version checked `record.prev_hash == previous
  hash` while walking from the head down and failed loudly at tick 298; the
  fix compares the tick above's declared `prev_hash` with the current record's
  `hash`. The leg is therefore proven able to fail.
- **`World.checkpoint` only wrote MYCS3, and MYCS3 has no section directory or
  record index** - so it cannot be range-read at all. `checkpoint(path, tick,
  format="mycs4")` is the door now (`tests/test_world_checkpoint.py` asserts the
  magic and a restore round trip); a demo that re-exported by hand would have
  hidden the gap.

`tests/test_examples_godot_demo.py` is the gate where a Godot binary exists
(`MYCELIUM_GODOT_BIN` or `godot` on PATH, else skip): it builds a pack, serves
it, runs the demo, and flips one byte inside the head tick's payload to require
a refusal. Both legs pass locally on 4.7.2.

## 2026-12-21n - the delta door: an UPDATE says which columns it assigned

Task key: `T069-SYN-96MXM`. Lane: the speed follow-up named in 2026-12-21l.

`put_many` used to hand the payload index `(key, old_payload, new_payload)` and
let it diff every field. An `UPDATE notes SET n = n + 1` on a ten-column table
therefore paid for ten field comparisons per row to find the one field the
statement had actually assigned - and the SQL executor already knew which
columns those were.

The door is now three layers of the same hint:

- `PayloadIndex.replace_many_delta(items)` takes `(key, old, new, fields)` and
  touches only the listed fields. `replace_many` remains the full-diff door and
  is implemented as a delta over `set(old) | set(new)`, so there is one posting
  law (`_apply_flat`), not two. `_apply_fields` is a thin adapter onto it.
- `MyceliumKV.put_many(..., changed=None)` and
  `MyceliumDB.put_many(..., changed=None)` forward the field set. A store that
  cannot honour it (a `Transaction` buffer, a shard) advertises no
  `accepts_changed_fields` and keeps the full diff, so the hint is speed only,
  never correctness.
- The executor's key-stable `UPDATE` fast path passes
  `changed=tuple(column.name for column, _ in assignments)` (vector excluded).

**The hint is a promise, and `verify()` is its oracle.** A field that changed
but was not listed leaves a stale posting; `verify()` rebuilds the index from
the payloads and compares, so the lie is caught rather than trusted.
`tests/test_payload_index_delta.py` pins all three layers: a correct hint keeps
`payload_index_ok` true, a lying hint makes it false, and an indexed
`SELECT ... WHERE n = 19` after `UPDATE ... SET n = n + 10 WHERE n < 10`
returns the moved row and not the old value. `tests/test_payload_index_batch.py`
adds four index-level legs (rebuild equivalence, added/removed fields, a listed
but unchanged field, and the stale-posting control).

Measured on the 5,000-row `UPDATE notes SET n = n + 1` bench
(`experiments/sql_bulk_update.py`):

| run | bulk UPDATE | without the index | index cost |
|---|---|---|---|
| before (2026-12-21l) | 126.7 ms/stmt (7.9/s) | 98.9 ms/stmt | 27.8 ms |
| after | 117.1 ms/stmt (8.5/s) | 103.8 ms/stmt | 13.3 ms |

So the index apply halved (-52%) and the statement improved 7.5% (paired run,
8 statements each). The isolated apply measures 25.8 -> 13.1 ms on 5,000 rows.
The committed receipt (`labs/data/sql_bulk_update.json`, 10 statements) reads
122.6 ms/stmt and 8.2 stmt/s.

**The remaining lever is not the index.** The profile after the change puts
the WAL frame encode at ~0.087 s (one `items` dict per row), `_update`'s own
row loop at ~0.045 s and `_eval` at ~0.060 s (three calls per row) against
~0.083 s for the index. A `put_many` log frame that stored the arrays once
(`keys`, `vectors`, `payloads`) instead of 5,000 per-row dicts is the next
structural task; it changes the WAL record shape, so it needs its own replay
and portable-format round-trip tests.

## 2026-12-21o - a DEFAULT that is an expression, because the consumer's schema is

Task key: `T069-SYN-96MXM`. Lane: synmergia's persistence arm on mycelium.

synmergia's migration `V20260909_001__init_kv.sql` ends with
`updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, and mycelium refused it:
`only literal DEFAULT values are supported`. That single refusal made the
consumer's own schema unappliable, so no bridge could sit behind it.

The default is now ONE temporal default, not a literal folded at CREATE:

- `TemporalDefault(name)` is the parser's marker; `_TEMPORAL_DEFAULT_NAMES` maps
  every spelling (`NOW()`, `CURRENT_TIMESTAMP`, `LOCALTIMESTAMP`, `SYSDATE`,
  `CURRENT_DATE`, `CURRENT_TIME`, `CURTIME`, ...) onto the three names the
  executor's clock already answers, so a default and a `SELECT NOW()` cannot
  disagree about what now is.
- `Engine._column_default(column)` is the ONE reader of a column default; the
  four sites that used to read `column.default` directly (INSERT VALUES,
  the omitted-column loop, `ON CONFLICT DO UPDATE SET c = DEFAULT`, and
  `UPDATE ... SET c = DEFAULT`) all route through it.
- The catalog stores `{"temporal": "<name>"}` and re-arms it on load, so a
  reopened store keeps stamping. A literal default is untouched.
- Anything else non-literal is still refused, and the message now names what is
  supported instead of just saying no.

`tests/test_sql_temporal_default.py` (9 legs) pins the consumer's `kv` DDL
verbatim, proves the default is evaluated PER ROW (a patched clock stamps two
inserts one second apart, which a CREATE-time fold could not do), pins the
`DEFAULT` keyword in an UPDATE, the reopen round-trip, the catalog's recorded
form, and the refusal. SQL slice: 1,911 passed.

## 2026-12-21p - the tree moves to coreforge 1.10.4 (T331-SITE-SPYB4)

`coreforge update` from 1.9.0 to 1.10.4, six conflicts merged by hand, PR #227.

- Adopted: the token-driven docs layout (font/leading tokens, `data-section`,
  `--measure` on prose, the footer row), the shell's `shell-cli.md` and
  `packs/README.md`, `content.css` on both halves, the Inter variable face
  under `docs/assets/fonts/` and `web/public/fonts/`, and `publish.yml`
  re-rendered from this tree's `release:` declaration (`--allow auto` from
  `files`, republish tolerance, `prepublishOnly` before the pack compare).
  `release.yml` stays as the manual mirror - `check-release-lane` allows it.
- Kept: `site.config.js`, `docs-deploy.yml` (its trigger paths are a
  superset), `docs/release-lanes.md` (it documents the two-file lane this
  tree runs), and `web/index.html`'s `?theme=`/`?paint=` capture hook.
- The 1.10 gates found five things 1.9 could not: the theme pack was missing
  `--font-sans/--font-display/--font-mono/--leading-display` (the docs half
  rendered unstyled without them), `docs/connectors.md` collided with this
  tree's `docs/CONNECTORS.md` on `connectors/` (now `publish-connectors/`),
  13 pages were unreachable from the sidebar, `files` did not ship
  `CHANGELOG.md`, and the T329 report's "fastest point" read as an unbacked
  superlative (now "lowest-latency point").
- Verified: `check` 40 gates with LOCK the only red (1.10.4 is not on npm
  yet, so the lock still resolves 1.9.0 - refreshed before the PR leaves
  draft), `doctor` clean otherwise, web build 27/27 with HEAD+SHIPPED, a
  clean jekyll build, and both halves eyeballed in light/bestiary and
  dark/petrol.

## 2026-12-24 - codec discovery follow-ups 1-8 (T341-T348)

Branch `freebuff/codec-followups` from `origin/staging` at `b41725f2`; work is
left uncommitted by request. PRD:
[PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md). Report:
[reports/T341_CODEC_DISCOVERY_FOLLOWUPS.md](reports/T341_CODEC_DISCOVERY_FOLLOWUPS.md).
Follow-up 9 (community seat collection and ballots) was intentionally not
started; no seats, aliases, ballots, votes, or results were invented.

| Task | Work | Status | Evidence |
| --- | --- | --- | --- |
| T341-CORE-VAE5V | Fixed profiles, real-holdout option, flat/exact search profiles, legacy worker parity | done | `mycelium/lane_lab.py`, `experiments/lane_worker.py`, `tests/test_lane_lab_core.py`, `tests/test_lane_worker.py` |
| T342-CORE-WQAXX | Codec scaffold and Python/Node golden parity gate | done | `scripts/codec_scaffold.py`, `scripts/check_codec_parity.py`, `scripts/codec_parity_node.mjs`, `tests/test_codec_scaffold.py` |
| T343-CLI-K345K | Package-native `mycelium lane bench/submit/verify` plus shared validator | done | `mycelium/cli.py`, `experiments/lane_submit.py`, `tests/test_lane_lab_core.py`, `tests/test_cli.py` |
| T344-SITE-H085T | Data-only transform and fit proposals in arena | done | `mycelium/store/algo_registry.py`, `experiments/algo_arena.py`, `schemas/algo_submission.schema.json`, `tests/test_algo_proposals.py` |
| T345-SITE-PG8CQ | Grounded starter hypotheses and `/ideas` negative-results archive | done | `labs/data/codec_ideas.json`, `labs/data/codec_negative_results.json`, `web/src/pages/Ideas.jsx`, `tests/test_ideas_archive.py` |
| T346-DOCS-AP44G | Safe fenced-JSON issue validation and one-label triage workflow | done | `scripts/validate_issue.py`, `.github/workflows/validate-issue.yml`, issue templates, `tests/test_issue_validation.py` |
| T347-WEB-RDWKW | `/lab` custom lane builder, sweep filters, validated browser export | done | `web/public/js/lane-corpus.mjs`, `web/src/pages/Lab.jsx`, `tests/lane_builder.test.mjs`, site build 28/28 |
| T348-CORE-Z14YY | One-command reproduction verifier and docs integration | done | `mycelium/lane_lab.py::verify_submission`, `mycelium lane verify`, `labs/PRD_CODEC_DISCOVERY.md`, docs/PRD updates |

## 2026-12-24 - codec discovery buildout 1-9 (T349-T365)

Branch `freebuff/codec-followups` for PR #234 against `staging` (committed for review).
PRD: [PRD_CODEC_DISCOVERY.md](PRD_CODEC_DISCOVERY.md). Report:
[reports/T349_CODEC_DISCOVERY_BUILDOUT.md](reports/T349_CODEC_DISCOVERY_BUILDOUT.md).
Follow-up 9 from the earlier round stays blocked; no seats, aliases, ballots, or
votes are invented. Final pass: `/lanes` and `/lab` re-checked in a real browser
(500px viewport plus 390px/1280px probes, no overflow), and the JS gzip total is
151,315 bytes (147.769 KB) after the page-facing `releases_ui.json` slice
replaced the full changelog data in the bundle. Details in the report.

| Task | Work | Status | Evidence |
| --- | --- | --- | --- |
| T349-CORE-1VJDB | Base-install public holdout pack with pinned hashes and frozen splits | done | `mycelium/data/holdout/`, `mycelium/lane_lab.py`, `pyproject.toml`, `tests/test_lane_holdout.py` |
| T358-CORE-P4F1F | Multi-seed measurement rigor with variance, confidence, and work counters | done | `mycelium/lane_lab.py` multi-split mean/std/95% CI and counters, `tests/test_lane_holdout.py` |
| T359-CORE-24W72 | Store-backed lane bench profile (flat, IVF, graph with exact rerank) | done | `mycelium/lane_store.py`, `mycelium lane bench --backend store`, `tests/test_lane_store_backend.py` |
| T360-SITE-Q6WNN | Verified candidate ledger and generated Pareto board | done | `scripts/codec_ledger.py`, `labs/data/codec_candidates.json`, `web/src/pages/Lanes.jsx`, `tests/test_codec_ledger.py` |
| T361-SITE-7NNCD | Reviewed transform and fit allowlist on real holdouts | done | `mycelium/store/transforms.py`, `mycelium/store/algo_registry.py`, `experiments/algo_arena.py`, `labs/data/T361_arena_transforms.json`, `tests/test_arena_transforms.py` |
| T362-CLI-EVGPG | One-command codec pilot gate with scaffold, parity, and fail-closed checks | done | `scripts/codec_scaffold.py`, `scripts/check_codec_pilot.py`, `scripts/codec_pilot_node.mjs`, `tests/test_codec_pilot.py` |
| T363-WEB-JDQ7F | Local-data mode in /lab with limits, hash, and local-only evidence | done | `web/public/js/lane-local-data.mjs`, `web/public/js/lane-corpus.mjs`, `web/src/pages/Lab.jsx`, `tests/lane_local_data.test.mjs` |
| T364-CORE-AGMFK | Adaptive lane selection bridge and opt-in first-compact manifest record | done | `mycelium/lane_select.py`, `mycelium/db.py`, `mycelium/store/kv.py`, `mycelium/cli.py`, `tests/test_lane_select_bridge.py` |
| T365-DOCS-T006K | Community intake hardening and negative-result intake | done | `scripts/validate_issue.py`, `scripts/check_issue_actions.py`, `.github/workflows/validate-issue*.yml`, `.github/ISSUE_TEMPLATE/negative_result.md`, `schemas/negative_result.schema.json`, `tests/test_issue_workflow.py` |

## 2026-12-24 - incoming lane PRs and issue follow-ups (T366-OPS-K28D6)

Branch `integration/lanes-2026-12-24` from `staging` at `1974829f`, including the
PR #234 release-data trim committed after the merge (`cd1908f7`). Report:
[reports/T366_INCOMING_LANE_PR_ISSUES.md](reports/T366_INCOMING_LANE_PR_ISSUES.md).
Incoming lane PRs #236-#240 were reviewed and cherry-picked; #238's baseline
path and grid extent and #240's macOS timeout wording were fixed. Issue #235 is
fixed by pinning the baseline plan in `search_perf` and `scale-gate`. Issue #241
is implemented as a trusted-code reproduction and Sigstore attestation workflow
plus a required negative-result `control` block; the workflow never checks out
a submitted commit or runs the issue command. Live Actions attestation posting
is not yet exercised.

| Task | Work | Status | Evidence |
| --- | --- | --- | --- |
| T366-OPS-K28D6 | Incoming lane PRs #236-#242, scale-gate plan pinning, lane-result attestation, negative-result control, timing-free sweep report | done | `experiments/lane_control.py`, `experiments/lane_sweep.py`, `experiments/search_perf.py`, `experiments/search_gate.py`, `.github/workflows/scale-gate.yml`, `.github/workflows/verify-lane-result.yml`, `scripts/verify_lane_issue.py`, `schemas/negative_result.schema.json`, `scripts/validate_issue.py`, `tests/test_lane_attestation.py`, `tests/test_timing_free_report.py`, `labs/reports/T366_INCOMING_LANE_PR_ISSUES.md` |
| T368-SQL-9N3HZ | Comparative pass two: fresh mycelium vs sqlite board, four-engine reference, vector axis status, and a compiled point read (21.07 us to 8.59 us) | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_point_read.py`, `labs/reports/T368_SQL_COMPARATIVE_PASS2.md`, `labs/data/sql_1v1_t368_2eng.json`, `experiments/sql_1v1_scale_probe.py`, `labs/data/sql_1v1_scale_t368.json` |
| T383-SQL-96S90 | Ordered-page tie correctness and index write maintenance: integer tiebreak behind a table prefix, skipped null group, bisect-splice ordered entries (txn_100 44.64 ms to 9.89 ms) | done | `mycelium_ext/adapters/sql/executor.py`, `mycelium/payload_index.py`, `tests/test_sql_order_limit.py`, `labs/reports/T383_SQL_ORDER_TIES_AND_INDEX_WRITES.md`, `labs/data/sql_1v1_t383_2eng.json`, `labs/data/sql_order_limit_t383.json` |
| T391-PERF-9KQ3W | Close the write-lane floor: stage single-row INSERT/UPDATE through the owned door, give the WAL a `struct` vector path and a byte-exact flat-payload JSON writer, and stop sharing a plan's zero vector between staged rows (bulk_insert 48.4k to 64.5k rows/s, bulk_insert_batch 81.3k to 94.5k, txn_100 2.21x to 1.99x, every lane digest unchanged) | done | `mycelium/store/wal.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_wal.py`, `tests/test_sql_insert_fast_path.py`, `labs/data/sql_1v1_t391_2eng.json`, `labs/reports/T391_RELEASE_050.md` |
| T392-SQL-T98SW | Owned triple commit for put-only transactions, tuple-based `_write_batch` apply tail, NOT NULL and payload build merged into the fast insert row loop, `str` numeric spelling in the cached payload writer, and direct `(payload, storage_key)` projectors for ordered pages and typed point reads (point_get 69.1k to 88.4k ops/s, order_limit 9.9k to 15.3k, bulk_insert 64.3k to 72.5k rows/s, bulk_insert_batch 91.5k to 114k, every digest unchanged) | done | `mycelium/store/kv.py`, `mycelium/store/wal.py`, `mycelium/transactions.py`, `mycelium/db.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_wal.py`, `labs/data/sql_1v1_t392_{before,after,repeat}.json`, `labs/reports/T392_SQL_WRITE_READ_FLOOR.md` |
| T393-HTTP-3AC8M | A rejected write must not reset the connection before the peer reads the 403. A pre-body scope rejection closes with the request body unread, so Windows clients see `WinError 10053` instead of the response (`test_http_replication_auth_dim_and_guards` failed once and passed on rerun). The handler now drains a bounded, length-validated body before the close. | done | `mycelium_ext/connectors/http_api_server.py`, `tests/test_http_api.py`, `docs/HTTP_API.md`, `labs/reports/T393_HTTP_REJECTED_BODY_DRAIN.md` |
| T394-SQL-BZVV7 | Point-update fast path: an `UPDATE ... WHERE pk = <typed literal|param>` resolves the row from the storage key instead of walking conjuncts and re-checking the predicate. Merged through PR #247 (`5c9174f`); 50.36 -> 37.87 us per in-transaction update at 100k rows (1.33x, identical rows). | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_point_update.py`, `experiments/sql_point_update.py`, `labs/data/sql_point_update_t394.json`, `labs/data/sql_1v1_t394_after.json`, `labs/reports/T394_SQL_POINT_UPDATE.md` |
| T395-SQL-MCEJ0 | Ordered page: a predicate that is nothing but bounds on the ordering column is read from the SQL tree, so the page no longer translates a filter it then only reads bounds out of, and a tie run of one key is yielded without the sort or the reversal. 100k rows: range page 85.0 -> 55.7 us (1.53x), offset page 141.3 -> 59.0 us (2.39x), BETWEEN 73.6 -> 42.2 us (1.74x), no-predicate page 42.0 -> 33.0 us (1.27x), identical rows. Merged through PR #248 (`6960df6`); the 1v1 `order_limit` lane closes from 2.9x behind sqlite to 1.5x (0.040 versus 0.027 ms). | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_order_page_plan.py`, `experiments/sql_order_page_cost.py`, `labs/data/sql_order_limit_t395_*.json`, `labs/reports/T395_SQL_ORDER_PAGE.md` |
| T396-SQL-ND2DC | Key affinity: a declared column affinity outranks an untyped implicit one, so `WHERE id = '2'` on an INTEGER key resolves instead of comparing text to a number by storage class. `id IN ('10')`, `id > '1'`, and the write path match the stdlib `sqlite3` results; `id = 'abc'` still matches nothing. Merged through PR #249 (`b03b5e4`). | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_key_affinity.py`, `labs/reports/T396_SQL_KEY_AFFINITY.md` |
| T397-SQL-19473 | A quoted real literal reaches an INTEGER key: the point-read and write shortcuts convert a text operand with the key column's declared numeric affinity before building the storage key, so `WHERE id = '2.0'` and the matching `UPDATE` resolve to row 2 instead of looking up the key text `2.0`. Merged through PR #250. | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_key_affinity.py`, `labs/reports/T397_SQL_KEY_TEXT_REAL.md` |
| T398-SQL-KRMX1 | A text literal against a numeric key follows the dialect's own rule: `adapter.cast_value` replaces the SQLite-only gate, so PostgreSQL raises `22P02` for `id = '2.0'` and `id = 'abc'`, MySQL reads `'2.0'` as 2, and SQLite keeps numeric affinity. Merged through PR #251. | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_key_affinity.py`, `labs/reports/T398_SQL_DIALECT_KEY_LITERAL.md` (merged through PR #251) |
| T399-SQL-FSW77 | Ordered-page tie runs select from precomputed sort keys: `PayloadIndex.sort_keys()` caches one tie key per ordered entry, dropped on every mutation, and the page walk carries runs as positions so `nsmallest` indexes the ranks. Low-cardinality page 4.47 -> 2.36 ms (1.89x); unique key and big limit also improve. Merged through PR #252. | done | `mycelium/payload_index.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_order_page_plan.py`, `labs/reports/T399_SQL_TIE_PAGE_SORT_KEYS.md`, `labs/data/sql_tie_page_t399.json` |
| T400-SQL-XD6J6 | Write-lane decision plus one measured win. The profile shows payload encode, frame build, and fsync absent from the top frames, so no `MYCW2` change: the lane is bound by `_insert_fast` (32%), affinity coercion (24%), duplicate-key checks (11%), and an empty-vector copy (6%). Exact-type affinity fast paths cut 1.1M calls per 100k rows and lift the lanes 2.0%/3.6%. Merged through PR #253. | done | `mycelium_ext/adapters/sql/sqlite/affinity.py`, `experiments/sql_write_lanes.py`, `labs/reports/T400_SQL_WRITE_LANES.md`, `labs/data/sql_write_lanes_t400.json` |
| T401-SQL-RTYPK | Write lane bookkeeping: `key_checker()` resolves the duplicate-key chain once per statement (staged operations stay live, a staged delete still reports absent), one zero-vector buffer per batch replaces a per-row `ndarray.copy`, and a text key is not re-stringified. Multi-row lane 119,325 -> 131,797 rows/s (+10.4%); profiled calls 1.5M -> 0.91M. Merged through PR #254. | done | `mycelium/store/kv.py`, `mycelium/db.py`, `mycelium/transactions.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_insert_batch.py`, `labs/reports/T401_SQL_INSERT_BATCH_KEYS.md`, `labs/data/sql_write_lanes_t401.json` |
| T403-SQL-YEF66 | Multi-row insert converts the vector column once per statement instead of once per row, with a guarded fallback to the per-row parser so error codes and messages are unchanged. 100k rows at 64 dims: 67,254 -> 73,656 rows/s (+9.5%); row-at-a-time flat. Also answers the Rust question: the Rust core is codec, CRC, WAL, portable formats, and L2 kernels, not SQL. Merged through PR #255. | done | `mycelium_ext/adapters/sql/executor.py`, `experiments/sql_write_lanes.py`, `labs/reports/T403_SQL_VECTOR_INSERT.md`, `labs/data/sql_write_lanes_t403.json` |
| T404-SQL-D5ABJ | `GREATEST`/`LEAST` evaluated per dialect: PostgreSQL ignores nulls, MySQL propagates them, SQLite rejects the names. Both names were already allowlisted, so the old answer was a wrong `function does not exist`. Corpora 93/93, 92/92, 60/60; shared conformance 15/15. Merged through PR #256. | done | `mycelium_ext/adapters/sql/executor.py`, `sql/corpus/*/corpus.json`, `labs/reports/T404_SQL_GREATEST_LEAST.md` |
| T405-SQL-408C1 | Six dialect decisions moved from executor branches into `Dialect` fields (`length_counts_bytes`, `greatest_nulls`, `ceil_floor_returns_integer`, `concat_nulls_propagate`, `pipe_operator`, `pipe_requires_text`); executor `dialect.name` sites 40 -> 33 with an exact-count ratchet in `tests/test_sql_dialect_census.py`, parser budget recorded at 40. Corpora 93/92/60 and conformance 15/15 unchanged. Merged through PR #257. | done | `mycelium_ext/adapters/sql/dialect.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_dialect_census.py`, `labs/reports/T405_SQL_DIALECT_FIELDS.md` |
| T406-SQL-2BQ0G | Corpus cases carry an optional `lane`: `semantics` (default, every engine lane must agree) or `execution` (a pinned plan another engine may choose differently). The loader rejects other values, the receipt reports both counts, and the eight `EXPLAIN` cases are tagged; a test requires an `execution` tag to be earned by an EXPLAIN step. Corpora 93/92/60, conformance 15/15. Merged through PR #258. | done | `experiments/sql_corpus.py`, `sql/corpus/*/corpus.json`, `tests/test_sql_corpus.py`, `labs/reports/T406_SQL_CORPUS_LANES.md` |
| T411-SQL-2KA2T | SL5: Shadow engine lane: `MYCELIUM_SQL_ENGINE=auto|python|native|shadow` plus a CI matrix that runs every `semantics` corpus case on each engine and compares rows, columns, and error codes. Blocked on SL4. | blocked | `mycelium_ext/adapters/sql/dialect.py`, `.github/workflows/`, `experiments/sql_conformance.py` |
| T412-SQL-9W1PE | Fill the named MySQL and PostgreSQL function gaps recorded in `DOCUMENTED_MISSING` (`test_sql_function_coverage.py`): MySQL `STR_TO_DATE`, `DATE_ADD`/`DATE_SUB`, `TIMESTAMPDIFF`, `UNIX_TIMESTAMP`/`FROM_UNIXTIME`, `SUBSTRING_INDEX`, `FIND_IN_SET`, `TRUNCATE`, `BIN`/`CONV`, `BIT_LENGTH`, `ISNULL`, JSON mutators; PostgreSQL `TO_CHAR`/`TO_DATE`/`TO_TIMESTAMP`, `AGE`, `JSONB_EXTRACT_PATH`, `PG_TYPEOF`, `GEN_RANDOM_UUID`. Each removal from the set needs a corpus case. | todo | `mycelium_ext/adapters/sql/executor.py`, `sql/corpus/*/corpus.json`, `tests/test_sql_function_coverage.py`. Row: MySQL `STR_TO_DATE`, `TIMESTAMPDIFF` (complete units, bare unit keyword), `UNIX_TIMESTAMP`/`FROM_UNIXTIME`, `SUBSTRING_INDEX`, `FIND_IN_SET`, `TRUNCATE`, `BIN`/`CONV`, `BIT_LENGTH`, `ISNULL`, `DAYOFWEEK`/`DAYOFYEAR`/`LAST_DAY`; PostgreSQL `TO_CHAR`/`TO_TIMESTAMP`, `PG_TYPEOF`, `GEN_RANDOM_UUID`, `CLOCK_TIMESTAMP`, `JSONB_EXTRACT_PATH[_TEXT]`. `_text` variants return text. Remaining: `DATE_ADD`/`DATE_SUB` (needs INTERVAL grammar), JSON mutators, `TO_DATE`, `AGE`, and the array functions. Merged through PR #260. | done |
| T413-SQL-5411P | SL6: MySQL `INTERVAL <expr> <unit>` grammar plus `DATE_ADD`/`DATE_SUB`/`ADDDATE`/`SUBDATE`, with month clamping (Jan 31 + 1 MONTH = Feb 28). The remaining T412 gaps stay documented in `DOCUMENTED_MISSING`. | done: merged through PR #261. | `mycelium_ext/adapters/sql/parser.py`, `mycelium_ext/adapters/sql/mysql.py`, `tests/test_sql_interval.py`, `sql/corpus/mysql/corpus.json` |
| T415-SQL-B8DG9 | SL7: MySQL JSON mutators `JSON_SET`/`JSON_REMOVE`/`JSON_KEYS` on a shared `jsonpath.py` walker, closing the MySQL `DOCUMENTED_MISSING` list (now empty). Also fixes `JSON_LENGTH` returning NULL for a one-argument object or array. | done: merged through PR #262. | `mycelium_ext/adapters/sql/jsonpath.py`, `executor.py`, `tests/test_sql_json_mutators.py`, `sql/corpus/mysql/corpus.json` |
| T416-SQL-NQ02W | SL8: PostgreSQL scalar and array completeness. `TO_DATE`, `AGE`, `POSITION(x IN y)`, `interval` literals, `ARRAY[...]` values, `STRING_TO_ARRAY`, `ARRAY_LENGTH`, `ARRAY_AGG`, `ARRAY_TO_JSON`, `ROW_TO_JSON`; `GENERATE_SERIES` waits on a set-returning decision. Done when the PostgreSQL `DOCUMENTED_MISSING` set is empty and every name has a corpus case. | in_progress: first slice (POSITION, TO_DATE, AGE, arrays) merged through PR #263; `ROW_TO_JSON`, `GENERATE_SERIES`, and `::text[]` casts remain. | `mycelium_ext/adapters/sql/postgres.py`, `parser.py`, `executor.py`, `sql/corpus/postgres/corpus.json`, `tests/test_sql_postgres_arrays.py` |
| T417-SQL-6CHQH | SL8 slice 2: PostgreSQL `INTERVAL` literals (`'1 day'`, `'1' DAY`, `'1-2'`, fractional units) and `date`/`timestamp` `+`/`-` interval arithmetic with month-end clamping, plus `interval ± interval`. `interval * n` and `timestamp - timestamp` stay absent. | done: merged through PR #264. | `mycelium_ext/adapters/sql/postgres.py`, `parser.py`, `executor.py`, `tests/test_sql_postgres_interval.py`, `sql/corpus/postgres/corpus.json` |
| T418-SQL-5BQ6Q | SL8 slice 3: PostgreSQL typed literals (`DATE '...'`, `TIMESTAMP '...'`), the `::` cast operator, casts to date/timestamp/int/boolean/json[b] and array casts (`'{1,2}'::int[]`), plus `timestamp - timestamp` returning an interval. `Temporal` carries the kind so subtraction knows what to do; `cast_type()` is a new adapter hook so casts do not disturb DDL storage mapping. | done: merged through PR #265 (`ca0baca`). | `mycelium_ext/adapters/sql/{postgres,parser,executor,base}.py`, `tests/test_sql_postgres_casts.py`, `sql/corpus/postgres/corpus.json` |
| T419-SQL-SCRSP | SL9 design: `labs/PRD_SQL_ROW_VALUES.md` decides that a row value is a transient query value and never a column type (so no format, WAL, payload-index, or schema change), that `RowValue` is not a `list` so arrays cannot accept rows, that row comparison is lexicographic and arity-checked, that target-list SRFs are their own phase, and that `LATERAL` is a non-goal. Records the measured fact that `generate_series`/`unnest`/`json_array_elements` already work in `FROM`, and adds the `row-values` non-goal to the MySQL and SQLite manifests. | done: merged through PR #267 (`a286a08`). | `labs/PRD_SQL_ROW_VALUES.md`, `labs/PRD_SQL_LANES.md` (SL9/SL10), `sql/corpus/{mysql,sqlite}/unsupported.json`, `docs/SQL.md`, `AGENTS.md` |
| T420-SQL-68S4S | Staging health: `labs/data/lane_sweep_report_timing_free.json` predates T403-LANE, which added `queries`, `profile`, and `self_queries` to the corpus block, so `tests/test_timing_free_gate.py` fails on `staging` itself. Regenerated with the hint the checker prints (`experiments.lane_sweep --force --dim 16 --samples 16 --timing-free`); the diff is those three keys. | done: merged through PR #267 (`a286a08`). | `labs/data/lane_sweep_report_timing_free.json` |
| T421-SQL-2K9VD | SL9a: implicit cross join in the `FROM` list. `FROM a, b` had never parsed in `SELECT`; every comma was `42601`, so the commonest cross join in SQL was unavailable. `parse_select` now folds comma-separated items into `Join(..., "cross")`, mirroring `UPDATE ... FROM`. Adds `json_each`, `json_each_text`, and `json_object_keys` next to the `jsonb_` spellings. Corrects two wrong claims in the SL9 PRD: LATERAL is supported (the real divergence is that a table function is implicitly lateral), and the comma join was broken for tables too. | done: merged through PR #272 (`c53656e`). | `mycelium_ext/adapters/sql/{parser,executor}.py`, `tests/test_sql_table_functions.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md`, `labs/PRD_SQL_ROW_VALUES.md` |
| T422-SQL-7YQ4M | SL9b: PostgreSQL row values. `ROW(a, b)` and `(a, b)` build a `RowValue`; `(expr).f1` reads a field; comparison is lexicographic with SQL null semantics through the single `_compare3` funnel, so `=`, `<>`, `<`, `<=`, `>`, `>=`, `IN`, `ORDER BY`, and `DISTINCT` all gain rows. `::text` renders record text. D1 gate: a row is never stored, and three silent routes (untyped payload, primary key, integer assignment coercion) had to be closed with `42804`. | done: merged through PR #275 (`5aa00d7`). | `mycelium_ext/adapters/sql/{parser,executor,base,postgres,values}.py`, `tests/test_sql_row_values.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md` |
| T423-SQL-R8W2D | SL9c: PostgreSQL row JSON. `ROW_TO_JSON` renders an anonymous row as `f1`/`f2` fields and a table alias as column-named fields in declared order; a bare alias is a row value, so `SELECT d` prints record text. `json_build_object`/`json_build_array` (and `jsonb` forms) build nested JSON through `JsonRaw`, and `json_agg`/`jsonb_agg` keep `NULL`, honour `DISTINCT`, aggregate `ORDER BY`, `GROUP BY`, and window frames. Fixes two pre-existing bugs: window `array_agg`/`json_agg` raised `UnboundLocalError`, and nested JSON was quoted. | done: merged through PR #276 (`2dbbdb5`). | `mycelium_ext/adapters/sql/{executor,values,dialect}.py`, `tests/test_sql_row_values.py`, `tests/test_sql_function_coverage.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md` |
| T424-SQL-11M55 | Row field access on table rows: `(expr).field` parses after any parenthesised column reference, so `(d).id`, an aliased table, a CTE source, and a derived table all read fields; a scalar operand raises `42809` with PostgreSQL's wording and the result column takes the field name. `(expr).*` and `(1 + 1).f1` stay documented divergences. | done: merged through PR #277 (`99e376c`). | `mycelium_ext/adapters/sql/{parser,executor}.py`, `tests/test_sql_row_values.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md`, `labs/PRD_SQL_ROW_VALUES.md` |
| T425-SQL-TMHM3 | SL9d: target-list set-returning functions. `_table_function_values` is shared with `FROM`; `_project_rows_raw` expands 1:N, applies LIMIT/OFFSET to expanded rows, pads lockstep results with NULL, drops a row only when every SRF is empty, and disables the scan limit pushdown plus `_distinct_stop`. Misplaced SRFs raise 0A000, SRF inside an aggregate 42803, multi-column SRFs and ordering by an expanded alias 0A000; MySQL/SQLite 42883 through `Dialect.select_srf`. `generate_series` clamps to the remaining row budget, so `LIMIT 5` over 1M drops from 213 ms to 0.03 ms. | done: merged through PR #278 (`9197f20`). | `mycelium_ext/adapters/sql/{executor,dialect}.py`, `tests/test_sql_table_functions.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md`, `labs/PRD_SQL_ROW_VALUES.md` |
| T426-SQL-XNGXF | D3 follow-up: `(expr).*` row expansion. A row constructor expands to `f1`..`fn`; a parenthesised table alias rewrites to `t.*` with a `Star.composite` flag so a scalar column answers 42809 instead of 42P01. `AS` on an expansion and `(ROW()).*` are 42601. The rewrite is in the select-item parser, so no projection path sees a new node. | done: merged through PR #279 (`e5294b3`). | `mycelium_ext/adapters/sql/{parser,executor}.py`, `tests/test_sql_row_values.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md`, `labs/PRD_SQL_ROW_VALUES.md` |
| T427-OPS-BVN5J | Branch prune audit: 73 remote heads checked against their PRs, merge state, and `compare/staging`; tips compared with PR head SHAs to catch post-merge commits. Dropped 71 remote heads (66 merged, 6 closed-but-re-landed) and 24 local branches. One orphan commit (`freebuff/codec-followups` `cd1908f7`) proved byte-identical to staging before deletion. | done | `.github` remotes, `labs/reports/T427_OPS_BRANCH_PRUNE.md` |
| T428-SQL-BJJMJ | Table functions in a derived table or CTE `FROM` (`_source_columns` had no `TableFunctionRef` branch) through a static `TABLE_FUNCTION_SCHEMA`; a derived table may name its columns (`FROM (SELECT 1, 2) s(a, b)`), mismatch 42P10. Closes the SRF-in-subquery gap left by T425. | done: merged through PR #280 (`88b3cb2`). | `mycelium_ext/adapters/sql/{parser,executor}.py`, `tests/test_sql_table_functions.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md` |
| T430-SQL-1M32T | `ROWS FROM (f(...), g(...))` for PostgreSQL: a `RowsFromRef` node, row-by-row zip with `NULL` padding, `AS (a, b)` labels, `WITH ORDINALITY`, outer alias column list, and `TABLE_FUNCTION_SCHEMA` for the pre-row shape. `Dialect.rows_from` keeps the parser dialect budget at 48. A duplicate function name is `42702` and names the fix, which is stricter than PostgreSQL's positional split because a row is keyed by name. | done: merged through PR #282 (`9fad8ad`). | `mycelium_ext/adapters/sql/{parser,executor,dialect}.py`, `tests/test_sql_table_functions.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md` |
| T432-SQL-JD7Q2 | `generate_series(start, stop, interval)` over `date`/`timestamp`: steps with `shift_temporal` so month ends clamp, follows a negative step downwards, returns rows only in the step's direction, rejects a zero step with `22023`, and needs a step (`42883`). Works in `FROM`, `WITH ORDINALITY`, `ROWS FROM`, derived tables, and CTEs, with `now()` and timestamp arithmetic as arguments. Two latent bugs fixed: a negative step was negated twice into the row cap, and `interval '1 day -2 hours'` parsed as year-month while `Interval` printed a different value than it held. `Interval` now normalizes days and time to one sign at construction. | done: merged through PR #283 (`d5094d6`). | `mycelium_ext/adapters/sql/{executor,postgres}.py`, `tests/test_sql_table_functions.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md` |
| T433-SQL-CATX1 | `INTERVAL '90'`: PostgreSQL reads a bare trailing number as seconds, so `'0'` is `00:00:00`, `'90'` is `00:01:30`, `'-3'` is `-00:00:03`, and `'1 day 3'` is `1 day 00:00:03`. `missing unit in interval` stays for a trailing word that is not a unit. | done: merged through PR #284 (`ab3b0ac`). | `mycelium_ext/adapters/sql/postgres.py`, `tests/test_sql_postgres_interval.py`, `sql/corpus/postgres/corpus.json`, `docs/SQL.md` |
| T435-SQL-AXEP7 | ANY/ALL over a subquery: `x op ANY (SELECT ...)` and `x op ALL (SELECT ...)` parse, run correlated against the outer row, and fold with three-valued logic; the IN-subquery column check is shared (`_subquery_column`), so a multi-column subquery is `42601` for both forms. An empty set now decides before the scalar `NULL` (`NULL = ANY (array[])` is `FALSE`). Corpus 109/109; `array-any-subquery` left the manifest. Report: `labs/reports/T435_SQL_ANY_SUBQUERY.md`. Merged in PR #288 at `f06e8d6`. | done | `mycelium_ext/adapters/sql/{parser,executor}.py`, `sql/corpus/postgres/{corpus,unsupported}.json`, `docs/SQL.md`, `tests/test_sql_postgres_arrays.py` |
| T440-SQL-2K4H5 | `VALUES (1, 'a'), (2, 'b')` is a query: `SelectStatement.values` holds the rows and the executor answers them through `_select_values()`, with `ORDER BY`, `LIMIT`, `OFFSET`, and set operations. `FROM (VALUES ...) AS t(a, b)` is a table source (WHERE, JOIN, CTE body, `INSERT ... SELECT`). `Dialect.values_rows`/`values_columns` carry the MySQL `ROW(...)` spelling and the generated names (`column1` vs `column_0`), so the parser dialect-site census stays at 48. Width mismatch and an empty row are `42601`, extra alias columns `42P10`, `EXPLAIN` reports `strategy: "values"`. Corpora PostgreSQL 110/110, MySQL 98/98, SQLite 61/61. Tests: `tests/test_sql_values.py`; report: `labs/reports/T440_SQL_VALUES_ROWS.md`. Merged in PR #291 at `5bd90bc`. | done |
| T441-SQL-HB1TX | Named `WINDOW` clause: `WINDOW name AS (spec) [, ...]` defines a window that `OVER name` reuses, and a definition may build on another name (`w AS (base PARTITION BY ...)`). An unknown or forward name is `42P20`, a duplicate is `42710`, and an unused definition is accepted, as PostgreSQL accepts it. Works in every dialect that has window functions. Tests: `tests/test_sql_named_windows.py` (18); corpus case `postgres-named-window`, `mysql-window-named-and-grouping`. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`. | done | `mycelium_ext/adapters/sql/parser.py` (`parse_window_clause`, name resolution), `executor.py` |
| T442-SQL-T0HGS | Grouping sets: `GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP`, and `CUBE` expand to one grouped pass per set, a column outside the current set reads `NULL`, and `GROUPING(column)` answers 1 for those rows. `HAVING`/`ORDER BY`/`FILTER`/windows see the expanded rows. PostgreSQL only: MySQL keeps `WITH ROLLUP`, and MySQL + SQLite reject the forms with `42601` and record `grouping-sets` in `unsupported.json`. Tests: `tests/test_sql_grouping_sets.py` (17); corpus case `postgres-grouping-sets`. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`. | done | `mycelium_ext/adapters/sql/parser.py` (`GroupingConstruct`), `executor.py` (`_construct_grouping_sets`, `_grouped_sets`, `GROUPING()`) |
| T443-SQL-A6AXP | Locking clauses: `SELECT ... FOR UPDATE`, `FOR NO KEY UPDATE`, `FOR SHARE`, and `FOR KEY SHARE` parse after `ORDER BY`/`LIMIT` with `NOWAIT`, `SKIP LOCKED`, and PostgreSQL `OF table`. The engine keeps one writer per path and has no row locks, so the clause is accepted and locks nothing, which `docs/SQL.md` states. `supports_locking_clause()` is true for PostgreSQL and MySQL; `supports_locking_of()` is PostgreSQL only; SQLite and set operations answer `42601`. Tests: `tests/test_sql_locking_clause.py` (22); corpus cases `postgres-locking-clause`, `mysql-locking-clause`. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`. | done | `mycelium_ext/adapters/sql/parser.py` (`parse_locking_clause`), `base.py`, `postgres.py`, `mysql.py`, `sqlite/` |
| T444-SQL-ZKH67 | `CREATE TEMPORARY TABLE` / `CREATE TEMP TABLE`: a normal table for the session (catalog, reads, writes, `information_schema.tables`, `sqlite_master`), never written to `<database>.schema.json`. `Engine.close()` deletes its rows and entry at every session end (pgwire, MySQL wire, `sql.embedded`, the D1 per-request fork), and `DROP [TEMPORARY] TABLE` removes it early (MySQL spelling gated by `supports_drop_temporary_table()`). DDL inside a transaction stays `0A000`, recorded as `temp-table-in-transaction`. Tests: `tests/test_sql_temporary_table.py` (13); corpus cases `postgres-temp-table`, `mysql-temp-table`, `sqlite-temp-table`. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`. | done | `mycelium_ext/adapters/sql/parser.py`, `catalog.py` (`Table.temporary`), `executor.py` (`_purge_table`, `close`), `connectors/sql/{pgwire_server,mysql_wire_server,embedded,d1_http}.py` |
| T445-SQL-P17Q2 | `DEFAULT` inside `INSERT ... VALUES`: verified already working in all three dialects (value list, multi-row, mixed with literals, omitted column, `UPDATE ... SET ... = DEFAULT`), so this batch pins it rather than re-implementing it. `DEFAULT` on a `NOT NULL` column without a default is `23502`, `DEFAULT` in a `SELECT` list is `42601`, and `INSERT ... DEFAULT VALUES` stays `23502` because a table needs a key. Tests: `tests/test_sql_insert_default.py` (14); corpus cases `postgres-insert-default`, `mysql-insert-default-and-values-subquery`, `sqlite-insert-default`. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`. | done | `tests/test_sql_insert_default.py`, `sql/corpus/*/corpus.json` |
| T446-SQL-VM51H | `VALUES` as an expression: `SELECT (VALUES (1))` is a scalar subquery over a `VALUES` list (runs per outer row when correlated, more than one row is `21000`), and `(a, b) IN (VALUES (1, 2))` compares whole rows with SQL null semantics (a `NULL` member is unknown, an empty list is false, a scalar over a multi-column subquery and a width mismatch are `42601`). MySQL spells both with `VALUES ROW(...)`; SQLite rejects row membership (`row-values`). Closes the two gaps T440 recorded. Tests: `tests/test_sql_values_subquery.py` (14); corpus cases `postgres-values-subquery`, `sqlite-values-subquery`, `mysql-insert-default-and-values-subquery`. Report: `labs/reports/T441_SQL_GRAMMAR_COMPLETION.md`. | done | `mycelium_ext/adapters/sql/parser.py`, `executor.py` (`_subquery_members`) |
| T447-PERF-VBXB2 | Multi-row INSERT fast path: track scalar payload values in the row loop and call `_reject_row_values` only for non-scalar payloads, keeping NOT NULL and row-value error order. 100k-row profile: `_reject_row_values` leaves the top frames; paired 1000-row batches median 83,945 -> 91,141 rows/s (+8.6%) with the single-row lane flat on a noisy host; integrated 1v1 `txn_100` p50 17.381 -> 12.264 ms, all lane digests equal. | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_row_values.py`, `labs/reports/T447_PERF_VBXB2_INSERT_VALUES.md`, `labs/data/sql_write_lanes_t447_vbxb2.json`, `labs/data/sql_1v1_integrated_151.json` |
| T448-PERF-9HTKV | Payload-index batch replacement: single ordered remove+add pass and changed-field hints through transaction commit. Sparse 100-row patch on 100k rows 9.47 -> 4.91 ms (1.93x), full-diff patch 11.83 -> 4.31 ms (2.74x); integrated into single-row and compiled UPDATE staging. | done | `mycelium/payload_index.py`, `mycelium/transactions.py`, `mycelium/db.py`, `mycelium/store/kv.py`, `tests/test_payload_index_replace_t448.py`, `labs/reports/T448_PERF_9HTKV_INDEX_REPLACE.md`, `labs/data/payload_index_replace_t448_9htkv.json` |
| T449-PERF-H3P8P | SQL point UPDATE shape: compiled `_PointUpdate` plan with schema-generation cache and general-path fallback. Paired 100k-row execute+stage 30.89 -> 12.14 us/op (2.54x), total including commit 54.85 -> 32.51 us/op (1.69x), digests agree. | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_point_update.py`, `labs/reports/T449_PERF_H3P8P_UPDATE_PLAN.md`, `labs/data/sql_update_plan_integrated_151.json` |
| T450-OPS-DGBNV | Release readiness for 0.5.1: fold 48 fragments into a dated section, fix the invalid fragment heading, bump all version surfaces and docs frontmatter, regenerate releases, live frame, timing-free sweep and search-perf baseline, and pass doctor and build. | done | `CHANGELOG.md`, version surfaces, `web/src/data/releases*.json`, `labs/reports/T450_OPS_DGBNV_RELEASE_READINESS.md`, `labs/data/lane_sweep_report_timing_free.json`, `labs/data/search_perf_baseline_20k.json` |
| T451-PERF-S5FCQ | INSERT fast path: SQLite affinity coercer passthrough for exact types, precomputed fast plan fields, and single-row quick descriptor cache; exact coercion/error behavior preserved. Paired 100k rows: single-row `bulk_insert` 50,004 -> 60,945 rows/s (1.22x, overlapping ranges), batch 82,771 -> 87,491 (1.06x, noisy); integrated 48,432 -> 79,610 (1.64x; one candidate outlier, ranges overlap) and 81,442 -> 99,907 (1.23x; slight overlap). Digests equal. | done | `mycelium_ext/adapters/sql/executor.py`, `mycelium_ext/adapters/sql/sqlite/affinity.py`, `tests/test_sql_insert_fast_cache.py`, `experiments/sql_insert_fast_speed.py`, `labs/reports/T451_PERF_S5FCQ_INSERT_FAST.md`, `labs/data/sql_insert_fast_t451_s5fcq.json`, `labs/data/sql_insert_fast_t451_s5fcq_integrated.json` |
| T452-PERF-GCFV8 | Staged all-put transaction commit: mapping passed straight to the store, one apply loop with one cache invalidation and index batch, cached key checker, compact/mixed fallback. Paired individual: bulk_insert 1.35x, batch 1.36x, commit 1.65-1.78x; integrated: bulk_insert total 1,893 -> 1,270 ms (1.49x) and commit 968 -> 598 ms (1.62x), batch total 1,220 -> 952 ms (1.28x), commit 867 -> 534 ms (1.63x), txn_100 median 8.83 -> 4.19 ms (2.11x), commit 7.56 -> 2.98 ms (2.54x); stage lanes overlap/noisy. Digests equal. | done | `mycelium/transactions.py`, `mycelium/store/kv.py`, `mycelium/db.py`, `tests/test_transaction_staged_puts_t452.py`, `experiments/txn_commit_speed.py`, `labs/reports/T452_PERF_GCFV8_TXN_COMMIT.md`, `labs/data/txn_commit_t452_gcfv8.json`, `labs/data/txn_commit_t452_gcfv8_integrated.json` |
| T453-PERF-X9GND | Deferred/coalesced ordered-view deltas in PayloadIndex: postings stay current, one merged sorted replacement on materialization. Paired direct write+read 17.05 -> 5.67 ms (3.01x) and write-only 10.31x; integrated direct total 18.50 -> 6.17 ms (3.00x) non-overlap; SQL txn_100 median 13.00 -> 4.51 ms (2.88x) and total+read 281 -> 177 ms (1.58x) non-overlap, but first ordered read 8.64 -> 23.50 ms (0.37x, clear regression at materialization). Digests/rebuild match. | done | `mycelium/payload_index.py`, `tests/test_payload_index_ordered_t453.py`, `experiments/payload_index_ordered_speed.py`, `labs/reports/T453_PERF_X9GND_INDEX_ORDER.md`, `labs/data/payload_index_ordered_t453_x9gnd.json`, `labs/data/payload_index_ordered_t453_x9gnd_integrated.json` |
| T454-PERF-CK65X | Point read fast path: cached statement-level point plan, payload-only projections via `_payload_ref`, list params, `map(type)` row-column shapes, and schema invalidation for view/attach changes. Paired 100k rows: point_get 10.51 -> 4.25 us/query (2.47x), ops/s 95,148 -> 235,294, ranges non-overlap; digests equal. | done | `mycelium_ext/adapters/sql/executor.py`, `mycelium/db.py`, `mycelium/transactions.py`, `tests/test_sql_point_read.py`, `experiments/sql_point_read_speed.py`, `labs/reports/T454_PERF_CK65X_POINT_READ.md`, `labs/data/sql_point_read_t454_ck65x.json` |
| T437-SQL-JKZB3 | Partial AND pushdown: `to_json_filter_parts()` reports the translatable conjuncts and whether the filter is the whole predicate; `SelectPlan.where_partial` carries the superset in its own field, the scan narrows its candidates with it, and the compiled predicate still guards every row, so the order/limit/stop paths keep treating `plan.where` as the only complete plan. A partial must at least halve the scan (`PARTIAL_SCAN_DIVISOR`), or the plain ordered scan stays. 50k rows: filtered page 259 -> 14.6 ms (17.7x), count 263 -> 14.2 ms (18.6x), ordered page 100 -> 6.6 ms (15.2x), `DISTINCT` 99 -> 7.5 ms (13.2x), all answers identical. Report: `labs/reports/T437_SQL_PARTIAL_PUSHDOWN.md`; receipt: `labs/data/sql_partial_pushdown_t437.json`. Merged in PR #288 at `f06e8d6`. | done | `mycelium_ext/adapters/sql/{planner,executor}.py`, `docs/SQL.md`, `tests/test_sql_planner.py`, `tests/test_sql_order_limit.py` |
| T434-SQL-BMWA6 | Array element access: `arr[1]`/`arr[2][1]` (1-based, `NULL` out of range), slices `arr[1:2]`/`arr[:2]`/`arr[2:]`/`arr[:]` with clamped bounds, `x op ANY/ALL/SOME (array)` with three-valued logic, `||` concat on either side, and `unnest(a, b)` zip with `NULL` padding. `any_all` is a `Dialect` field so the parser ratchet stays at 48; the tokenizer treats `:` inside brackets as a slice delimiter. A dropped-conjunct `AND` pushdown was tried and reverted: the order/limit fast paths treat an exact plan as the whole predicate, so partial pushdown needs its own task. | done: merged through PR #286 (`bc97693`). | `mycelium_ext/adapters/sql/{parser,executor,dialect}.py`, `tests/test_sql_postgres_arrays.py`, `tests/test_sql_table_functions.py`, `sql/corpus/postgres/{corpus,unsupported}.json`, `docs/SQL.md`, `labs/PRD_SQL_ROW_VALUES.md` |
| T410-SQL-BXQ8F | SL4: Execution seam: `plan -> rows` and `expr -> value` become named, typed functions with unit tests, so a second engine replaces two functions instead of a 17.9k-line file. Blocked on the second-engine decision. | blocked | `mycelium_ext/adapters/sql/executor.py` |
| T409-SQL-0DGSF | SL3: Parser dialect fields: `RETURNING`, keyword and function tables, and parameter style become fields, lowering the recorded parser budget from 40 name-sites. | todo | `mycelium_ext/adapters/sql/parser.py`, `tests/test_sql_dialect_census.py` |
| T408-SQL-K85E2 | SL2: Ratchet batch 2: numeric rules (`round`/`power`/`mod`/`div`) and string-aggregate capability checks become `Dialect` fields, lowering the executor name-site count from 33. | todo | `mycelium_ext/adapters/sql/dialect.py`, `tests/test_sql_dialect_census.py` |
| T407-SQL-6NXZT | SL1: Allowlist coverage sweep: every name in `Dialect.functions` evaluates for at least one documented argument shape, and any name that does not is either implemented or removed from the allowlist. T404 (`greatest`/`least`) was this bug class reaching a user. Merged through PR #259. | done | `tests/test_sql_function_coverage.py`, `labs/reports/SL1_SQL_FUNCTION_COVERAGE.md` |
| T390-PERF-RFRS2 | Refresh the search-perf baseline after the write-path merge; the T379 provenance guard failed closed because `kv.py` and `db.py` changed (local gate: 0 failures) | done | `labs/data/search_perf_baseline_20k.json` |
| T389-OPS-WNPG4 | Fix the Windows-only preflight test: `_normalize_path` reports a repository-relative path in posix form, so compare through `Path` instead of the platform separator | done | `tests/test_preflight.py` |
| T388-SQL-MRG24 | Merge PR #244 (T375-T382) and consolidate the duplicate owned-batch doorways into one `_write_batch(owned=)` body with two thin doors; keep the PR's tombstones, schema-generation plan invalidation, and bigint rowid fix alongside the T387 multi-row fast path (delete 4,962 to 10,641 ops/s; bulk lanes +4-5%; every lane digest unchanged) | done | `mycelium/store/kv.py`, `mycelium/db.py`, `mycelium/transactions.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_insert_batch.py`, `tests/test_sql_insert_fast_path.py`, `labs/data/sql_1v1_merged_2eng.json` |
| T387-SQL-8GVFV | Write path: skip the second vector validation and payload clone on the transaction commit, generalize the pre-bound row layout to a multi-row INSERT, keep statement atomicity (bulk_insert 34,916 to 46,082 rows/s; bulk_insert_batch 37,441 to 78,408 rows/s, 28.3x to 13.5x behind sqlite) | done | `mycelium/store/kv.py`, `mycelium/db.py`, `mycelium/transactions.py`, `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_insert_batch.py`, `tests/test_sql_insert_fast_path.py`, `labs/reports/T387_SQL_WRITE_PATH.md`, `labs/data/sql_1v1_t387_2eng.json` |
| T385-SQL-KP3P4 | Compiled ordered page: one-time compile of the ORDER BY + LIMIT shape, projection pushdown, bounded tie sort (order_limit 0.206 ms to 0.089 ms) | done | `mycelium_ext/adapters/sql/executor.py`, `tests/test_sql_order_limit.py`, `labs/reports/T385_SQL_COMPILED_ORDER_PAGE.md`, `labs/data/sql_1v1_t385_2eng.json` |

## 2026-12-24 - post-PR #243 follow-ups (T375-T382)

Follow-up work after PR #243. Parallel workstreams owned separate files; the
integrated tree passed the focused checks and a Freebuff preview review of
`/lanes` and `/ideas`. Live GitHub Actions attestation, PR-contract, and
timing-free workflows remain unverified on GitHub.

| Task | Work | Status | Evidence |
| --- | --- | --- | --- |
| T375-OPS-6MA80 | Edit-safe lane attestation, issue body hash, dedupe, artifact upload, and `workflow_dispatch` self-test | done | `scripts/verify_lane_issue.py`, `.github/workflows/verify-lane-result.yml`, `tests/test_lane_attestation.py`, `labs/reports/T375_ATTESTATION_HARDENING.md` |
| T376-OPS-NAP9Q | Agent preflight, PR contract check, and named CI failure gates | done | `scripts/preflight.py`, `scripts/pr_contract.py`, `scripts/run_gate.py`, `.github/workflows/pr-contract.yml`, `.github/workflows/test.yml`, `labs/reports/T376_PREFLIGHT_PR_CONTRACT_GATES.md` |
| T377-WEB-5X3FD | Verified lane results ledger and rate-floor/cost board on `/lanes` and `/ideas` | done | `scripts/lane_evidence.py`, `labs/data/verified_lane_results.json`, `web/src/pages/Lanes.jsx`, `web/src/pages/Ideas.jsx`, `labs/reports/T377_VERIFIED_LANE_BOARD.md` |
| T378-PERF-CQ9QX | Rate-floor fields, timing-free sweep gate, frontier data, and data-only experiment planner | done | `scripts/lane_rate_floor.py`, `experiments/lane_sweep.py`, `scripts/check_timing_free_report.py`, `scripts/lane_frontier.py`, `experiments/lane_plan.py`, `.github/workflows/timing-free.yml`, `labs/reports/T378_LANE_FRONTIER_PLANNER.md` |
| T379-PERF-4FKEJ | Search baseline provenance and fail-closed stale-baseline guard | done | `experiments/search_perf.py`, `experiments/search_gate.py`, `.github/workflows/scale-gate.yml`, `labs/data/search_perf_baseline_20k.json`, `labs/reports/T379_SEARCH_BASELINE_PROVENANCE.md` |
| T380-CORE-67ZBV | Full LaneSpec browser-path conformance grid (224 lanes) | done | `experiments/lane_browser_conformance.mjs`, `tests/test_lane_browser_conformance.py`, `tests/lane_browser_grid.test.mjs`, `labs/reports/T380_BROWSER_GRID_CONFORMANCE.md` |
| T381-DOCS-CVP4T | Changelog fragments and parallel-doc bookkeeping conventions | done | `changelog.d/`, `CHANGELOG.md`, `CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `tests/test_changelog_fragments.py`, `labs/reports/T381_CHANGELOG_FRAGMENTS.md` |
| T382-SQL-945Z0 | SQL insert-plan cache, owned transaction batches, and ordered tombstone point delete | done | `mycelium_ext/adapters/sql/executor.py`, `mycelium/store/kv.py`, `mycelium/db.py`, `docs/SQL.md`, `labs/data/sql_read_write_floor_t382.json`, `labs/data/sql_1v1_t382.json`, `labs/reports/T382_SQL_FLOORS.md` |

## 2026-12-26 - docs, CLI help, and root-doc accuracy (T428-DOCS-6YJ0Y)

| Task | Work | Status | Evidence |
| --- | --- | --- | --- |
| T428-DOCS-6YJ0Y | Document every CLI command, option, and lane profile; add the forage contract page and fix stale root-doc facts (28 routes, current corpus counts, current work state, forage links). | done | `docs/CLI.md`, `docs/FORAGE.md`, `docs/LANES.md`, `docs/index.md`, `docs/_data/nav.yml`, `README.md`, `HUMANS.md`, `AGENTS.md`, `tests/test_cli_docs_coverage.py` |

## 2026-12-26 - site menu and docs coverage pass (T429-DOCS-NRVWR)

| Task | Work | Status | Evidence |
| --- | --- | --- | --- |
| T429-DOCS-NRVWR | Link every site route in the menu, document every Node CLI command and option, guard docs and site navigation coverage, fix stale root-doc facts, refresh the release registry snapshot, and resume the local 24-hour soak. | done | `web/src/pages/nav.js`, `docs/CLI.md`, `tests/test_cli_docs_coverage.py`, `tests/test_nav_coverage.py`, `README.md`, `HUMANS.md`, `DEPLOY.md`, `labs/README.md`, `labs/COREFORGE_MIGRATION.md`, `web/src/data/releases.json`, `web/src/data/releases_ui.json`, `web/public/data/live-frame.json`, `docs/_data/live_frame.json`, `AGENTS.md` |
