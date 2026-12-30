# Changelog

All notable changes to Mycelium are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

New entries are files in `changelog.d/`, not lines under `[Unreleased]`. A
fragment has a `### Added`, `### Changed`, `### Fixed`, or other Keep a Changelog
type heading and at least one bullet. `coreforge release cut <version> --date
YYYY-MM-DD` folds open fragments into the dated section. This keeps parallel
pull requests from editing the same lines; `[Unreleased]` stays empty.

## [Unreleased]

## [0.5.2] - 2026-12-30

### Added
- SQL `to_json`/`to_jsonb` render one value as JSON text (a scalar, `NULL`, an array, a `ROW(...)` value, a column, or a table alias) on the PostgreSQL dialect; MySQL and SQLite answer `42883`.
- SQLite `json_group_array` and `json_group_object` aggregate values into a JSON array or object with `DISTINCT`, `FILTER`, aggregate `ORDER BY`, and `GROUP BY`; the array form also works as a window aggregate. PostgreSQL and MySQL answer `42883`.
- `ROWS FROM (f(...), g(...))` accepts a duplicate function name when the alias column list renames the columns; an unaliased duplicate still raises `42702`. Corpora: PostgreSQL 123/123, MySQL 107/107, SQLite 70/70.

### Fixed
- `packed-residual-e8`, `packed-residual-e8-hp`, and `packed-residual-e8-e8` reject a code whose stored float32 residual scale or decoded value is non-finite instead of returning `NaN`/`Inf`, in Python (pure and native) and in the shared JavaScript core. `MyceliumDB.verify()` decodes stored compact codes in bounded chunks and names the first key that does not decode, so a corrupt row can no longer pass as `ok`.

## [0.5.1] - 2026-12-28

### Added
- `scripts/check_docs.py` now rejects stale corpus counts against `sql/corpus/<dialect>/corpus.json`, stale coreforge versions against `package.json`, and stale site route counts against `site.config.js` in active docs. `tests/test_docs_links.py` covers the checks, and `docs/SQL.md` and `AGENTS.md` name the source of truth.
- `labs/TASKS.md` now carries a docs coverage ledger recording which `docs/` pages were checked and when.
- Node/JS API drift tests in `tests/test_node_api_docs.py` compare package exports, method names, constructor options, and README/docs examples with the real `mycelium-db` modules and run the documented snapshot append options. Deliberate break: renaming `searchBatch` and `compact_records` failed the checks; restored.
- SQL support drift tests in `tests/test_sql_docs.py` compare documented scalar and JSON functions with dialect allowlists and the engine, exercise documented operators and clauses across PostgreSQL, MySQL, and SQLite, and probe the unsupported markers.
- Docs tree test `tests/test_docs_tree.py` checks that every page under `docs/` appears in `docs/_data/nav.yml` exactly once, every nav entry points at a real page, no page is orphaned, and frontmatter has a title and description unique across the tree.
- Code-sample drift test `tests/test_docs_code_samples.py` checks that every documented `mycelium`/`mycelium_ext` import names a real attribute and every `mycelium` or SQL shell command uses flags present in `--help`. Deliberate breaks: a ghost import in `docs/DB.md` failed as a missing attribute, and `--dims` in `docs/CLI.md` failed against `--help`; both restored. The real checks found zero gaps (73 pages, 34 import blocks, 168 commands), so no page needed a check-driven correction.
- Split the 1315-line `docs/SQL.md` into a 69-line overview plus short pages: `SQL_GRAMMAR.md`, `SQL_FUNCTIONS.md`, `SQL_DIALECTS.md`, `SQL_SQLITE.md`, `SQL_ERRORS.md`, `SQL_PLANNER.md`, `SQL_SERVING.md`, and `SQL_CORPUS.md`; added the nested SQL group to `docs/_data/nav.yml`, updated links and the ledger, and expanded `tests/test_sql_docs.py` to pin the split pages and exact function allowlists.
- Added `docs/SITE_CONFIG.md` with all 51 tracked `web/src/site.config.js` leaf keys, parent objects, and 12 optional coreforge keys, plus its nav entry.
- Added `tests/test_docs_env_config.py`: documented `MYCELIUM_*` names must exist in code, every runtime env read must be documented, documented config paths must exist in site config/coreforge, and the config reference must cover all tracked and optional keys.
- Split the 545-line `docs/FORMAT.md` into a 27-line overview plus six topic pages: `FORMAT_RULES.md`, `FORMAT_PORTABLE.md`, `FORMAT_CODECS.md`, `FORMAT_JOURNALS.md`, `FORMAT_SHARDS.md`, and `FORMAT_GOLDEN.md`; added the nested Mycelium byte formats group to `docs/_data/nav.yml`, updated links and the ledger, and kept section numbers across pages.
- Added heading-anchor checking to `scripts/check_docs.py`: local `page.md#heading` links must match a heading on the target page, and `docs/` pages must not repeat a heading anchor. Added tests in `tests/test_docs_links.py` and proved the check with a deliberate broken anchor.

### Changed
- Trimmed the next five long docs pages: `docs/DB.md` 276 -> 255, `docs/FORMAT_PLAN.md` 248 -> 225, `docs/SHARDING.md` 222 -> 206, `docs/AUDIT.md` 217 -> 201, `docs/SOAK.md` 215 -> 199.
- Parallel accuracy sweep of the 47 `docs/` pages last passes did not open, plus a re-check of `docs/SOAK.md`: fixed stale claims in 24 pages covering SQL adapters, algorithms, branches, budget, changefeed, filters, cost, high-recall, package timings, lane receipts, site/security/remote behavior, transactions, updates, upgrading, vector shards, connector contracts, and `/srv` runtimes.
- Adopted the four refreshed `/community` CI visual baselines after regenerating the community snapshot for the `docs/PROMOTION.md` hash change.
- Rebuilt the docs coverage ledger as one row per `docs/*.md` page with last-checked date and source; rechecked the 25 older pages against code, receipts, and the live site, and fixed stale claims in 19 pages.
- Trimmed the next five longest docs pages without dropping facts: `docs/SQL.md` 1488 -> 1373, `docs/FORMAT.md` 783 -> 744, `docs/FINDINGS.md` 522 -> 462, `docs/CLI.md` 510 -> 474, `docs/PUBLISHING.md` 368 -> 332.
- Audited `CHANGELOG.md`: removed duplicate blocks copied from older sections, fixed the wrong release date and coreforge version references, corrected the SQL locking-clause entry, removed the redundant `sql-window-locking-spec.md` fragment, and regenerated the release data.
- Added CLI help drift tests against `docs/CLI.md` covering every command, flag, and documented default, plus a `--help` run for every command; aligned the CLI exit-code and SRV error-code tables with code constants; trimmed the next five longest docs pages; shortened published help and error text and added docs links.
- Added route and body-field drift tests for the JSON HTTP API and API/config drift tests for the Python reference, aligned documented names and defaults with code, trimmed five more docs pages, and fixed contributor setup, docs-page, changelog, and PR steps.
- MySQL now rejects grouping sets, `ROLLUP`, `CUBE`, and `GROUPING()` with `42601` (PostgreSQL-only); corrected `docs/SQL.md` to limit aggregate `FILTER` to PostgreSQL and SQLite, clarify locking forms and error codes, and updated the MySQL unsupported marker.
- Fixed Node doc drift: package README `snapshot.append`, API docs `search()`, FINDINGS, and adapter append receiver.
- Merged duplicated docs text to one home with links: install quickstart to README, docs intro to README, Node codec rewrite sentence to CLI, publish steps to COMMUNITY, T52 status to VOTES, manifest validation rules to EXTENSIONS, and vector fanout to VECTOR_SHARDS.
- Trimmed the next five longest docs pages: `docs/SRV.md` 206 -> 182, `docs/SHARDING.md` 206 -> 186, `docs/BENCHMARK.md` 205 -> 185, `docs/BROWSER_COMPUTE.md` 201 -> 182, and `docs/AUDIT.md` 201 -> 185; updated their coverage ledger rows.
- Trimmed the next five longest docs pages: `docs/SQL.md` 1375 -> 1315, `docs/FORMAT.md` 744 -> 705, `docs/CLI.md` 474 -> 451, `docs/FINDINGS.md` 462 -> 425, and `docs/LANES.md` 320 -> 299; updated their coverage ledger rows.
- Documented `MYCELIUM_SRV_*` in `docs/SRV.md`, `MYCELIUM_SIFT_SHA256` in `docs/AUDIT.md`, the native decode baseline/candidate variables in `docs/BENCHMARK.md`, and `MYCELIUM_URL`/`MYCELIUM_SKIP_EXPORT` in `integrations/vant/README.md`.
- Trimmed the next five longest docs pages: `docs/FORMAT.md` 705 -> 545, `docs/CLI.md` 451 -> 389, `docs/FINDINGS.md` 425 -> 379, `docs/PUBLISHING.md` 305 -> 210, and `docs/LANES.md` 299 -> 253; updated their ledger rows and all changed pages.
- Trimmed the next five longest docs pages: `docs/CLI.md` 389 -> 347, `docs/FINDINGS.md` 379 -> 326, `docs/SQL_GRAMMAR.md` 306 -> 261, `docs/VOTES.md` 295 -> 255, and `docs/HTTP_API.md` 288 -> 260; updated their ledger rows and all changed pages.
- The community nomination path moved off the closed collection thread: `docs/VOTES.md`, `docs/PROMOTION.md`, `docs/COMMUNITY.md`, `README.md`, the lab PRDs, the `/community` page, `labs/data/lane_vote_packet.json`, and the simulated vote receipt now point at the `lane_vote_nomination` issue template. The roster stays empty and ballots stay closed; nothing about the recorded maintainer decision changes.
- The site rig moves to coreforge 1.11.3. `package.json`, `package-lock.json`, and `.coreforge/stamp.json` carry the exact pin, and `coreforge update --check` reports up to date.
- `coreforge publish declare` re-renders `.github/workflows/publish.yml` from the 1.11.3 renderer, which adopts the npm publisher's registry-state probe: it reads `versions` and `time` together, refuses a version that exists only as a tombstone instead of reporting a green skip, and settles a refused upload by asking the registry whether the version is installable now. `publish declare --check` PASSes against the committed lane.
- Five shell doc pages stay site-owned and were kept rather than taken from the update: `docs/apps.md`, `docs/connectors.md` (which keeps its `publish-connectors/` permalink so it cannot collide with the product `/connectors` page), `docs/release-lanes.md` (which keeps its nav order and version line), `docs/theme.md` (which keeps this tree's four-scheme shape), and `packs/README.md` (which keeps this tree's pack section).
- Coreforge 1.11.3 claims replace 1.11.0 in `AGENTS.md`, `DEPLOY.md`, `HUMANS.md`, `README.md`, `docs/PUBLISHING.md`, `labs/PRD_INDEX.md`, and `labs/README.md`.
- Dependency sweep. Root: `packstruct` 1.1.5 -> 1.2.0, `poststruct` 1.6.0 -> 1.7.0, `wrangler` 4.176.0 -> 4.177.0 (workerd 20261217.1). Web: `vite` 8.4.4 -> 8.4.6, `@vitejs/plugin-react` 6.3.1 -> 6.4.0. All pins stay exact.
- The docs lane moves to freestruct v1.7.0, which is the pin the coreforge 1.11.3 template carries: the engine now validates the site identity through `site-identity`, and the docs header carries the suite launcher.
- `tests/test_content_gates.py` holds the new `packstruct` and `poststruct` pins.
- Gates on the bump: `build` 31 pages with HEAD and SHIPPED PASS, `content` 42 gates, `doctor` 52 gates, `eyes:check` 24 slots on unchanged baselines, and the Node suite at 391 passed / 1 skipped.

### Fixed
- Replaced fake documentation example variables `MYCELIUM_HTTP_TOKEN` and `MYCELIUM_SITE_TOKEN` with shell-local token variables in `docs/HTTP_API.md` and `docs/SITE.md`.
- Added `#define MYCELIUM_CAPI 1` in `capi/include/myc.h` to match `docs/ENGINES.md`.
- Updated cross-links to moved format sections in `docs/FORMAT_PLAN.md`, `docs/LANE_RECEIPT.md`, `docs/GIT_DELTA.md`, `docs/LANES.md`, `docs/DB.md`, `docs/CODECS.md`, and `docs/CODEC_PROPOSALS.md`.
- `scripts/pr_contract.py` no longer calls a task-key span malformed. A title such as `post-PR #243 follow-ups (T375-T382)` names a range, so the gate now reports the missing declaration and its remedy instead of pointing at the title. Legacy `T1-T254` spans behave the same way.

### Added

- Short count-source note in `docs/SQL.md`: corpus totals come from the `cases` list in each `sql/corpus/<dialect>/corpus.json` and the matching `labs/data/sql_corpus_*_receipt.json`.
- PostgreSQL ordered-set aggregates: `percentile_cont(fraction)`, `percentile_disc(fraction)`, and `mode()` with `WITHIN GROUP (ORDER BY expr [ASC|DESC] [NULLS FIRST|NULLS LAST])`, so the p50/p95 and most-frequent-value queries monitoring dashboards emit now run. `percentile_cont` interpolates between neighbouring values, `percentile_disc` returns an input value, and `mode` returns the most frequent value. Null inputs are ignored, an empty group or null fraction answers null, and an array fraction such as `percentile_cont(ARRAY[0.5, 0.9])` answers one value per element. Aggregate `FILTER`, `GROUP BY`, and `HAVING` apply.

- PostgreSQL standard paging: `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`, and `OFFSET` before `LIMIT`, so the statements JDBC and ORM dialects emit now parse. `OFFSET` keeps working without the `ROW`/`ROWS` unit, `FETCH` without a count means one row, and the paging clauses apply to plain selects, `VALUES` lists, set operations, grouped queries, subqueries, and vector ordering alike. MySQL's `LIMIT offset, count` is unchanged.
- `scripts/vendor_qos.mjs` (`npm run vendor:qos`, `npm run vendor:qos:check`) copies and verifies the vendored qos files against the pinned devDependency; tests pin their SHA-256 hashes, retry, timeout, and circuit breaker behavior.
- A browser sync client and colony view at `/colony` (`web/public/js/gistory-codec.mjs`, `web/public/js/colony-client.mjs`): the same PBKDF2-SHA256 + AES-256-GCM + raw-DEFLATE Gistory chain as the CLI, with handshake, push, pull, and status. A read uses `status` and `pull` only; a join pushes one encrypted device snapshot. Credentials stay in memory, and the relay is contacted only when the user presses a button.
- Local haul progress on the pools page (`web/public/js/forage-progress.mjs`): pick a haul folder or receipt files in the tab to see units done, left, signed, and unsigned per official pool, the same view as `forage pools --dir`. No token is needed and files never leave the browser.
- `Colony` is linked from the site menu, and `docs/FORAGE.md` links the pools and colony views with what is local and what needs a token.
- A multi-column subquery is a row value in the PostgreSQL dialect: `(a, b) = (SELECT x, y ...)`, `SELECT (SELECT 1, 2)`, `IS [NOT] DISTINCT FROM`, and `x op ANY|ALL (SELECT ...)` all compare whole rows, with the scalar-subquery rules kept (one row at most, `21000`; an empty result compares as unknown; a mismatched column count is `42601`). MySQL and SQLite stay scalar-only.
- Multiple-column assignment in the PostgreSQL dialect: `UPDATE t SET (a, b) = <row>` fills several columns from one row-valued source, so a multi-column subquery, `ROW(1, 2)`, and a bare `(1, 2)` list all work, including `INSERT ... ON CONFLICT ... DO UPDATE SET (a, b) = ...`. Primary-key changes, vector columns, `NOT NULL`, duplicate targets, and `RETURNING` behave exactly as they do for the equivalent list of plain assignments. A non-row source and a column-count mismatch are `42601`. MySQL and SQLite answer `42601 multiple-column assignment is not supported by the <dialect> dialect`.
- Every site route is linked from the site menu (`web/src/pages/nav.js`), including the research, geometry, benchmark, and style-guide pages.
- `docs/FORAGE.md` documents pinned forays, signed receipts, and colony sync. `docs/CLI.md` documents the Python lane and forage commands plus the full Node CLI.
- `mycelium forage symbiont`: a bounded, opt-in idle-cycle loop for a pinned foray, with a separate compute identity, `--share` duty cycle, active-time cap, and signed receipts; it runs locally by default, `--publish` sends receipts to a compute colony, and `--no-publish` forces local.
- `search` is a foray grid axis, so a shard can name a registered search policy rather than always running flat search.
- `gistory-sync>=1.3.0` is the transport; Mycelium keeps the relay env, bounded 429/503 retries, and own-read semantics.
- `python -m experiments.lane_sweep --profile fixed-128-lg` runs the sweep on a named profile with its held-out queries, records the profile name and pinned hash in the report, and writes to `labs/data/lane_sweep_<profile>.json` unless `--out` names another path.
- `mycelium lane profiles` lists every named profile and its pinned digest; `mycelium lane profiles --check` rebuilds them and exits non-zero on drift, marking an optional profile as skipped when its dependency is missing.
- `mycelium forage run foray.json --out receipts/` expands a pinned grid of lane specs, evaluates each unit on the pinned corpus profile, and writes one content-addressed receipt per unit; `mycelium forage verify receipts/` recomputes every receipt and fails on a mismatch. The receipts need no signing key; signing and colony sync build on them in this release.
- `GREATEST` and `LEAST` are evaluated per dialect: PostgreSQL ignores null arguments and returns null only when every argument is null, MySQL propagates a null from any argument, and SQLite rejects both names as it has no such function. The PostgreSQL and MySQL corpora cover both rules and SQLite covers the rejection.
- `mycelium forage join|status|publish` carry a colony over a Gistory chain: the Python client derives the chain key with PBKDF2, encodes the `iv.ciphertext` payload with the `0x01`/`0x02` tags, and exposes handshake, push, and pull without Node or npm. The pairing token and passphrase are read from environment variables and never written to disk. `publish` merges a forage directory's receipts into the colony. Installing `mycelium-db[forage]` adds `cryptography`.
- `mycelium forage keygen`, `run --sign`, `verify --require-signature`, and `publish --require-signature`: receipts carry an Ed25519 signature over their content hash, and verification reports unsigned receipts separately. The signing seed is read from `MYCELIUM_FORAGE_KEY` and is never written to disk.
- `mycelium forage claim` and `run --shard`: a device claims free shards by its hash priority with a lease that expires, skips live claims, and runs only the shards it claimed. Two devices on the same foray claim different shards in the test relay.
- Corpus cases carry an optional `lane`: `semantics` (the default) means every engine lane must answer identically, while `execution` marks a case that pins a plan or scan shape another engine may choose differently. The loader rejects any other value, the case receipt reports both counts, and the eight `EXPLAIN` cases are now tagged `execution`.
- `MYCELIUM_FORAGE_RELAY` overrides the default relay for every `forage` command, and `--relay` still wins. The self-hosted relay is `dhaupin/mycelium-sync` at `https://mycelium-sync.creadev.org`.
- `forage status` and `forage join` read the Gistory `serverSeq` and `devices` fields, so the CLI matches the relay's actual response shape.
- MySQL `DATE_FORMAT` with the documented token set (including the unpadded `%c`/`%e`/`%k`/`%l` and `%D` ordinals), `DATEDIFF`, and the `YEAR`/`MONTH`/`DAY`/`DAYOFMONTH`/`HOUR`/`MINUTE`/`SECOND` extractors. An unknown `DATE_FORMAT` specifier is `22007` rather than a silent literal.
- `tests/test_sql_function_coverage.py` sweeps every name in the PostgreSQL and MySQL allowlists and fails if any name is entirely undefined, then holds a curated client-name list to "supported or recorded as missing". The second half names the gaps that remain instead of leaving them to be discovered by a user.
- MySQL scalar functions: `STR_TO_DATE`, `TIMESTAMPDIFF` (complete-unit semantics, bare unit keyword), `UNIX_TIMESTAMP`, `FROM_UNIXTIME`, `SUBSTRING_INDEX`, `FIND_IN_SET`, `ISNULL`, `TRUNCATE`, `BIN`, `CONV`, `BIT_LENGTH`, `DAYOFWEEK`, `DAYOFYEAR`, and `LAST_DAY`.
- PostgreSQL scalar functions: `TO_CHAR` (documented pattern subset with `FM` fill mode and quoted literals), `TO_TIMESTAMP`, `PG_TYPEOF`, `GEN_RANDOM_UUID`, `CLOCK_TIMESTAMP`, and the `JSONB_EXTRACT_PATH` pair.
- `json_extract_path_text` and `jsonb_extract_path_text` return text, matching PostgreSQL.
- MySQL date arithmetic: `DATE_ADD`/`DATE_SUB` with `INTERVAL <expr> <unit>` (`SECOND` through `YEAR`), plus the two-argument `ADDDATE`/`SUBDATE` day forms. Month, quarter, and year steps clamp to the end of the month, so `2024-01-31 + INTERVAL 1 MONTH` is `2024-02-29`, and a date-only argument stays a date.
- `INTERVAL` outside those calls is a syntax error naming the supported functions, and an unknown unit is `42000`.
- MySQL `JSON_SET`, `JSON_REMOVE`, and `JSON_KEYS` on a shared path walker (`mycelium_ext/adapters/sql/jsonpath.py`). A mutator only touches paths that exist, as MySQL does, refuses a wildcard with `42000`, and returns a new document instead of mutating its input.
- PostgreSQL arrays: `ARRAY[...]` literals (the lexer now emits `[` and `]`), `STRING_TO_ARRAY` (including the NULL-string form), `ARRAY_LENGTH`, and `ARRAY_TO_JSON`.
- PostgreSQL `ARRAY_AGG` joins the aggregate path with `DISTINCT`, `ORDER BY`, and `FILTER`; unlike the other aggregates it keeps NULL elements, as PostgreSQL does.
- PostgreSQL `POSITION(x IN y)` through the grammar, lowered to the existing `strpos`; a plain `position('a')` call is a syntax error rather than a missing function, and the coverage test records that distinction in `SYNTAX_ONLY`.
- PostgreSQL `TO_DATE` (inverse of the documented `TO_CHAR` subset, including `Mon`/`MONTH`, `HH12`/`AM`, and quoted literals) and `AGE` with PostgreSQL's `1 year 2 mons 14 days` interval text.
- PostgreSQL `INTERVAL` literals: `INTERVAL '1 day'`, the qualifier form `INTERVAL '2' DAY`, the year-month form `'1-2'`, multi-unit text (`'2 hours 30 minutes'`), negative values, and fractional units that carry into time (`'1.25 days'` is `1 day 06:00:00`).
- `date`/`timestamp` `+`/`-` interval arithmetic, and `interval ± interval`. Month steps clamp through `calendar.monthrange`, a date-only operand stays a date unless the result carries a time, and `interval * n` is refused with `42883`.
- PostgreSQL typed literals `DATE '...'` and `TIMESTAMP '...'`, and the `::` cast operator, which the lexer now tokenizes as one punctuation token instead of failing on the first colon.
- Casts to `date`, `timestamp`, `int`, `boolean`, and `json`/`jsonb`, with `22007`/`22P02` on bad input instead of passing the text through.
- Array casts: `'{1,2,3}'::int[]` and `ARRAY[1,2]::text[]` through a PostgreSQL array-literal reader.
- `timestamp - timestamp` and `date - date` return an interval; `Temporal` remembers that a value is temporal so subtraction does not have to guess.
- Implicit cross joins in the `FROM` list. `SELECT ... FROM a, b` and longer chains now parse and join in order; before this, any comma in a `FROM` list was a syntax error, so the commonest way to write a cross join never worked. The change mirrors what `UPDATE ... FROM` and `DELETE ... USING` already did.
- `json_each`, `json_each_text`, and `json_object_keys` as table functions, matching the existing `jsonb_` spellings.
- PostgreSQL row values. `ROW(a, b)` and `(a, b)` build a transient row value, `(expr).f1` reads a field, comparison is lexicographic with SQL null semantics, `IN` accepts rows, and `::text` renders record text such as `(1,a)`.
- PostgreSQL row JSON: `ROW_TO_JSON` over anonymous rows (`f1`/`f2` names) and over table aliases (`ROW_TO_JSON(d)` uses the column names in declared order), plus `json_build_object`, `json_build_array`, and `json_agg` with `DISTINCT`, aggregate `ORDER BY`, and window frames.
- A bare table alias is a row value, so `SELECT d FROM documents d` prints record text and `ROW_TO_JSON(d)` renders the whole row.
- `(expr).field` reads a field of any row value, not only a row constructor: `(d).id` reads the primary key of a table row, including aliases, CTEs, and derived tables, and the result column takes the field name.
- A scalar operand raises `42809` with PostgreSQL's wording instead of `42804`.
- PostgreSQL target-list set-returning functions: `SELECT generate_series(1, 3)` and the same family (including `unnest`) expand one input row into several output rows, expand in lockstep with `NULL` padding, honour `LIMIT`/`OFFSET` on expanded rows, and deduplicate under `DISTINCT`.
- `Dialect.select_srf` records the capability, so the executor's dialect-site ratchet does not grow.
- PostgreSQL `(expr).*` row expansion: `SELECT (ROW(1, 'a')).*` yields columns `f1`/`f2`, and a parenthesised table row expands like `t.*`. A scalar operand raises `42809` and an unknown name `42P01`; `AS` cannot rename an expansion.
- A table function works in a derived table or CTE `FROM`, so `SELECT (SELECT count(*) FROM generate_series(1, 3))` and a CTE over `json_each` are valid. The result shape comes from a static table-function schema, which is what lets the arguments reference outer rows.
- A derived table may name its columns: `FROM (SELECT 1, 2) s(a, b)`. A mismatch raises `42P10`.
- PostgreSQL `ROWS FROM (f(...), g(...))`: the functions are zipped row by row and a shorter one is padded with `NULL`. `AS (a, b)` labels and `WITH ORDINALITY` are supported. Two functions of one name raise `42702` (label them), which is stricter than PostgreSQL's positional disambiguation because a row is read by name here.
- PostgreSQL `generate_series(start, stop, interval)` over `date`, `timestamp`, and `timestamptz`-style values: month-end clamping, descending steps, `now()` and timestamp arithmetic as arguments, `22023 step size cannot equal zero`, and the existing 1,000,000-row cap. A `date` step renders as a midnight timestamp.
- PostgreSQL array element access and slicing: `arr[1]` (1-based, `NULL` outside), `arr[2][1]` for nested arrays, and `arr[1:2]` / `arr[:2]` / `arr[2:]` / `arr[:]` with clamped bounds.
- `x op ANY (array)` and `x op ALL (array)` with `SOME` as an alias, using PostgreSQL's three-valued logic, over array literals, typed array literals, and payload JSON arrays.
- `||` array concatenation on either side (`ARRAY[1] || 2` is `{1,2}`).
- `unnest(a, b)` zips several arrays, padding the shorter ones with `NULL`, and keeps `WITH ORDINALITY`, derived tables, and CTEs working.
- Array lower-bound metadata is recorded as `never` in the PostgreSQL unsupported manifest.
- PostgreSQL `x op ANY (SELECT ...)` and `x op ALL (SELECT ...)`: the subquery runs with the outer row in scope, folds a single column, and shares the `IN (SELECT ...)` column check, so a two-column subquery is `42601` for both forms. `=`/`<>`/`<`/`<=`/`>`/`>=` with `ANY`, `ALL`, and `SOME` are covered, and a correlated form such as `WHERE price = ANY(SELECT price FROM documents WHERE tenant = documents.tenant)` works.
- A SQL predicate that does not translate whole now narrows its scan. The planner splits the top-level `AND` tree and keeps the conjuncts that translate as a new `where_partial` plan field, and the executor reads those payload-index candidates while still applying the whole predicate to every row. 50k rows: a filtered page falls from 259 to 14.6 ms (17.7x), a filtered count from 263 to 14.2 ms (18.6x), an ordered filtered page from 100 to 6.6 ms (15.2x), and a filtered `DISTINCT` page from 99 to 7.5 ms (13.2x) with identical results. `EXPLAIN` shows the partial filter next to `where_pushdown: false`.
- The partial candidates must at least halve the scan. A conjunct set that keeps most rows is not worth its candidate set, so that plan keeps the plain ordered scan and shows no `where_partial`.
- Official pools: a shipped `mycelium-pools@1` catalog, `forage pools`, and `forage symbiont --pool '*'` as the catch-all. A symbiont runs locally by default; `--publish` sends receipts to a compute colony. A pool selects work and is not a chain, membership, or credential.
- `mycelium forage work [DIR]` groups local receipts by foray and official pool. `mycelium forage pools --dir DIR` adds distinct-shard progress. Both are read-only and local.
- `mycelium forage devices` reads a colony roster and shows each device's name, last-seen time, current shard, claims, and receipts. It marks this device and grants no access.
- The site now has an `/pools` page generated from `web/public/data/pools.json`, mirroring the shipped `mycelium-pools@1` catalog.
- `VALUES (1, 'a'), (2, 'b')` is a query: it answers its rows directly, names the columns by dialect (`column1`/`column2` in PostgreSQL and SQLite, `column_0`/`column_1` in MySQL), and accepts `ORDER BY`, `LIMIT`, `OFFSET`, and set operations. MySQL spells each row `ROW(...)`, and a bare `(1, 'a')` there is `42601`.
- `FROM (VALUES ...) AS t(a, b)` is a table source, so a `VALUES` list works with `WHERE`, `JOIN`, a CTE body, and `INSERT ... SELECT`. Without the alias column list the generated names stand. Rows of different widths and an empty row are `42601`, and more alias columns than values is `42P10`. `EXPLAIN` reports `strategy: "values"`.
- Named windows: `WINDOW name AS (spec) [, ...]` defines a window that `OVER name` reuses, and a definition can build on another name (`w AS (base PARTITION BY ...)`). An unknown name is `42P20`, a duplicate name is `42710`, and an unused definition is accepted, as PostgreSQL accepts it. Works in every dialect that has window functions.
- Grouping sets: `GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP (a, b)`, and `CUBE (a, b)` expand to one grouped pass per set, with `NULL` standing in for a column outside the current set and `GROUPING(column)` answering 1 for those rows. PostgreSQL only; MySQL keeps `WITH ROLLUP`, and both MySQL and SQLite reject the forms with `42601` and record it in `unsupported.json`.
- `CREATE TEMPORARY TABLE` / `CREATE TEMP TABLE`, with `DROP [TEMPORARY] TABLE`. A temporary table is a normal table for the session: it reads, writes, and shows up in the catalog, is never written to `<database>.schema.json`, and closing the session deletes its rows and its entry, so a reopen does not see it. `DROP TEMPORARY TABLE` is the MySQL spelling.
- `VALUES` as an expression: `SELECT (VALUES (1))` is a scalar subquery over a `VALUES` list, and `(a, b) IN (VALUES (1, 2))` compares whole rows. More than one row in the scalar form is `21000`, a width mismatch is `42601`, a `NULL` member keeps SQL null semantics, and an empty list answers false. MySQL spells both with `ROW(...)`.

### Changed

- Swept corpus counts to PostgreSQL 121/121, MySQL 107/107, and SQLite 69/69 across `README.md`, lab docs, `docs/SQL.md`, tests, and regenerated `labs/data/sqlite_corpus_plan.json` (69 cases, 202 steps) after merging staging T464 paging, release fold, T465 ordered-set, and audit work.
- Trimmed the next five long docs pages (`docs/LANES.md`, `VOTES.md`, `CODECS.md`, `HTTP_API.md`, `CODEC_PROPOSALS.md`) without dropping facts.
- Coverage fixes on newest-work pages: soak fresh-run wording and latency estimate, colony pages' local-receipt vs `--publish`/credential wording, and forage/symbiont/install notes for signing, shards, and the checkout-only `forage` extra.
- README onboarding: complete first Python query, `mycelium --version` first command, matching Node search command, and clear source-quickstart ordering.
- MySQL and SQLite reject `WITHIN GROUP` with `42601` (`Dialect.within_group`). In PostgreSQL, `WITHIN GROUP` on any other aggregate raises `42809`, the three aggregates without the clause raise `42883`, a column in the direct argument raises `42803`, `DISTINCT` raises `0A000`, more than one ordering expression raises `42883`, a fraction outside `[0, 1]` raises `22003`, and a window frame (`OVER`) raises `0A000`. A statement-level check runs before plan selection, so the aggregate fast paths cannot answer a `WITHIN GROUP` query without the ordered input.

- MySQL and SQLite reject `LIMIT ALL` and `FETCH` with `42601` (`Dialect.limit_all` and `Dialect.fetch_clause`), and keep the plain `LIMIT`/`OFFSET` forms. `FETCH ... WITH TIES` answers `0A000` in every dialect: the tie extension needs the last returned row's sort key, which the set-operation, `DISTINCT`, and vector plans do not carry. The words `FETCH`, `FIRST`, `NEXT`, `ONLY`, and `TIES` are not reserved, so they remain usable as identifiers and aliases.
- Docs, root guides, the CLI reference, and lab notes are shorter and easier to scan: `AGENTS.md` keeps durable rules and lessons while the prior text is archived at `labs/AGENTS_ARCHIVE.txt`, completed task narrative is archived at `labs/TASKS_ARCHIVE.txt`, and `labs/TASKS.md` is a compact task ledger with the live state at the top.
- Root docs and lab pages now match the current tree: 30 site routes on coreforge 1.11.0, SQL corpora at PostgreSQL 121/121, MySQL 107/107, and SQLite 69/69, the `gistory-sync` base dependency, and links for official pools, symbiont mode, and local forage views.
- The browser colony client (`web/public/js/colony-client.mjs`) now uses the vendored `@creadev.org/qos` `0.7.2` helpers (`web/public/js/vendor/creadev-qos/`): a fresh per-attempt `timeoutSignal` (15 s default), `withRetry` for idempotent GETs only (2 retries, exponential backoff, `Retry-After` honored), and a `CircuitBreaker` around each request that fails fast with `ColonyError('circuit_open')`. `POST /sync/handshake` and `/sync/push` stay single-attempt, matching `qosFetch`'s unsafe-method rule. Definite client answers such as 404 do not count as circuit failures.
- Speed up the SQL INSERT fast path with SQLite affinity coercer passthrough for exact scalar types, precomputed plan fields, and a per-target single-row plan cache (T451-PERF-S5FCQ).
- Commit all-put transactions through a staged mapping path with one apply loop, one cache invalidation, one payload-index batch update, and a cached key checker; compact and mixed transactions keep their existing path (T452-PERF-GCFV8).
- Defer and coalesce payload-index ordered-view updates for bulk write batches, materializing one merged sorted replacement when an ordered read needs it (T453-PERF-X9GND).
- Speed up parameterized primary-key point reads with a cached statement-level plan path, payload-only projections, list parameter support, and cached result-column shapes (T454-PERF-CK65X).
- Read ordered pages directly from the payload-index base list plus pending deltas, so the first ordered read after bulk updates no longer rebuilds the full sorted list while writes stay deferred (T455-PERF-77FYF).
- Push exact SQL payload filters into non-point UPDATE and DELETE candidate scans, using selective payload-index key sets so equality, OR, and range writes skip full-table row scans while the compiled predicate still guards every row (T458-PERF-FB6D3).
- Use exact base payload-index candidates and the staged overlay for filtered and paged transaction scans, avoiding a full records dictionary and vector copies for every base row (T459-PERF-3A8K7).
- Specialize compiled payload-filter predicates for scalar equality, membership, and multi-operator ranges while keeping missing-value, bool/number, and nested-value semantics exact (T460-PERF-0PBFP).
- Drop overlapping paired timing claims from the T451-T461 engine reports, TASKS, and integration notes; keep the raw receipts and add a range/claim guard test (T461-OPS-63WPQ).
- Record the owner rule that agents merge their own PR once CI is green instead of waiting for the owner (T461-OPS-63WPQ).
- Serve small-limit transaction scan pages from the cached ordered key list or bounded selection over exact candidates instead of copying and sorting every key, while preserving cursors, prefixes, reverse order, staged overlay, and exact fallback semantics (T461-PERF-4CAAA).
- Recorded the completed local 24-hour soak in `labs/reports/T461_SOAK_24H.md` and linked it from `docs/SOAK.md`; added clear skip comments and dialect notes for the last 12 skipped tests; checked colony/shell routes, commands, and menu; trimmed five long docs pages.
- Count compound payload filters directly from payload-index postings and ordered slices without materializing candidate key sets, preserving exact fallback behavior for unsupported shapes (T462-PERF-56D3A).
- Stop simple single-table filtered `SELECT ... LIMIT` scans after `OFFSET + LIMIT` matching rows when the filter cannot be pushed into the store, preserving key order and exact SQL predicate results (T463-PERF-Y5D3C).
- The SQL write path commits a put-only transaction as owned `(key, vector, payload)` triples instead of building and re-validating a mapping per row: `bulk_insert` 64.3k to 72.5k rows/s and `bulk_insert_batch` 91.5k to 114k rows/s, every lane digest unchanged.
- An `ORDER BY ... LIMIT` page and a typed primary-key read project straight from the stored payload: `order_limit` 9.9k to 15.3k ops/s and `point_get` 69.1k to 88.4k ops/s. Report: `labs/reports/T392_SQL_WRITE_READ_FLOOR.md`.
- A point `UPDATE ... WHERE primary_key = <typed value>` now resolves its row from the storage key instead of walking the predicate conjuncts and re-checking a match the key already proved. 100k rows: 50.36 to 37.87 us per in-transaction update (1.33x) with identical rows; coercing, composite, qualified, and wider predicates keep the general path.
- An ordered page reads a predicate that is nothing but bounds on the ordering column straight from the SQL tree instead of translating the filter and reading the bounds back out of it, and a tie run of one key is yielded without the sort or the reversal. 100k rows: `ORDER BY price DESC, id ASC LIMIT 10` 85.0 to 55.7 us (1.53x), `LIMIT 10 OFFSET 100` 141.3 to 59.0 us (2.39x), a `BETWEEN` range 73.6 to 42.2 us (1.74x), the same page with no predicate 42.0 to 33.0 us (1.27x), all with identical rows.
- An ordered page no longer decorates every key of a tie run on every execution. The payload index keeps one precomputed tie sort key per ordered entry, dropped whenever the index mutates, so `ORDER BY qty DESC, id ASC LIMIT 10` on a low-cardinality column falls from 4.47 ms to 2.36 ms (1.89x) with identical rows; a unique ordering key and a limit larger than the run improve too (1.07x and 1.20x), so nothing regresses.
- A batch insert skips the affinity ladder when a value already has the column's class, so a 100k-row load makes 1.1 million fewer calls and runs 3.6% faster through the multi-row lane and 2% through row-at-a-time. The write lanes are bound by per-row Python work, not by payload encoding or the WAL, so no frame format changed.
- A multi-row insert resolves its duplicate-key check once per statement and shares one zero-vector buffer across the batch, so a 100k-row load runs 10% faster through the multi-row lane (119,325 to 131,797 rows/s) with unchanged duplicate detection: a key staged by an earlier statement, a staged delete, and a collision part-way still answer as before.
- Add the `fixed-128-lg` profile (128D, 512 fit vectors, 128 held-out queries) so a 128D recall claim can rest on more than 24 queries. The shared SplitMix32 generator pins hash `74acfcd3...` in Python and the browser builder.
- A multi-row insert converts its vector column once per statement instead of once per row: one `np.asarray` over the whole batch, one dimension check, one finiteness pass. A 100k-row load with 64-dimensional vectors runs 9.5% faster through the multi-row lane (67,254 to 73,656 rows/s), and a value that is not a plain list of numbers still falls back to the per-row parser so the error code and message are unchanged.
- Six dialect decisions moved out of executor branches and into `Dialect` fields: `length_counts_bytes`, `greatest_nulls`, `ceil_floor_returns_integer`, `concat_nulls_propagate`, `pipe_operator`, and `pipe_requires_text`. The executor's `dialect.name` branches fall from 40 to 33, and `tests/test_sql_dialect_census.py` makes that count an exact ratchet so a new branch has to be a deliberate, reviewable change.
- MySQL and PostgreSQL scalar helpers live in `mysql.py` and `postgres.py`; the executor keeps thin branches and the duplicate date-format table is gone.
- The `INTERVAL` unit vocabulary lives in `dialect.INTERVAL_UNITS`, so the parser only consumes a real unit word and a following `AS` or `FROM` is never mistaken for a qualifier.
- `Adapter.cast_type()` is a new hook defaulting to `column_type()`. PostgreSQL overrides it so a cast keeps `date`/`timestamp`/`[]` instead of folding them to `text`, while DDL storage mapping is unchanged.
- `Dialect` carries `values_rows` and `values_columns`, so the row spelling and the generated column names are table data rather than executor branches; the parser dialect-site census stays at 48.
- `SELECT ... FOR UPDATE`, `FOR NO KEY UPDATE`, `FOR SHARE`, and `FOR KEY SHARE` parse and are accepted after `ORDER BY`/`LIMIT`, with `NOWAIT`, `SKIP LOCKED`, and PostgreSQL `OF table`. PostgreSQL accepts all four forms; MySQL accepts `FOR UPDATE` and `FOR SHARE` and rejects `FOR NO KEY UPDATE`, `FOR KEY SHARE`, and `OF` with `42601`; SQLite and set operations reject locking clauses with `42601`. The engine keeps one writer per path and has no row locks, so an accepted clause locks nothing.
- `DEFAULT` inside `INSERT ... VALUES` and `UPDATE ... SET` is covered by tests and by all three corpora. It already resolved through the column default; the coverage pins it.
- Payload-index batch replacement now updates each affected ordered list in one pass and passes changed-field hints through the owned transaction commit. On 100,000 rows, a sparse 100-row patch falls from 9.47 to 4.91 ms (1.93x) and a full-diff patch from 11.83 to 4.31 ms (2.74x), with matching index digests. Report: `labs/reports/T448_PERF_9HTKV_INDEX_REPLACE.md`.
- Point `UPDATE ... WHERE primary_key = <typed value>` compiles to a cached plan keyed by schema generation and falls back to the general path for other shapes. The paired 100k-row result is 30.89 to 12.14 us per execute-and-stage operation (2.54x) and 54.85 to 32.51 us including commit (1.69x), with matching digests. Report: `labs/reports/T449_PERF_H3P8P_UPDATE_PLAN.md`.

### Fixed

- SQL parser rejects a missing keyword that was only present as an identifier, and set operations keep duplicate output columns distinct from internal row keys. Missing bind parameters now fail with `42P02` before row evaluation, triggers on temporary tables stay session-local, and schema changes clear the cached SQLite affinity.
- Storage loaders wrap corrupt, deep, non-UTF-8, or unreadable JSON as their documented errors. Failed vector shard creation removes only new files and never flushes a partial manifest.
- HTTP rejects any `Transfer-Encoding` on every routed method. The MySQL wire server decodes unsigned integer parameters correctly, rejects an SSL request with extra bytes and an invalid parameter-bound flag, and clears temporary objects on `COM_RESET_CONNECTION`.
- Edge lane helpers match Python JSON escaping and code-point ordering, use strict JSON content-type checks and string corpus hashes, reject duplicate payload-index entries, decode payload-index text as fatal UTF-8, keep empty-string postings, and validate MYCS4 manifests and codec descriptors.
- Named `WINDOW` definitions can now build on an earlier window name, inheriting its partition and adding `ORDER BY` or a frame when the base lacks them; unknown, forward, and self names fail with `42P20`.
- MySQL now rejects the PostgreSQL-only `FOR NO KEY UPDATE` and `FOR KEY SHARE` locking strengths with `42601`, matching the documented dialect matrix.

- Hardened HTTP SQL read paths, request parsing, and the MySQL wire binary protocol against concurrency, smuggling, and malformed input.
- Fixed SQL session temporary objects, cross-session plan invalidation, INSERT parameter bounds, row membership and precedence rules, JSON subscripts, ORDER BY handling, row caps, and MySQL temporary-table drops.
- Fixed storage and format edges: sharded vector writes, cache increments, manifest and symlink checks, portable codec selection, colony merge validation, deep JSON handling, and pool ID matching.
- Fixed Node payload-index integer and key handling, snapshot validation before allocation, edge lane validation, task-ID canonicalization, issue-workflow checks, and base-aware delta merging.
- Audited the shortened guides against their archives and restored working rules; corrected stale CLI, API, HTTP API, SQL, app-provider, install-extra, and release-status text, and added the missing release notes for payload-index batch replacement and compiled point UPDATE.
- `mycelium forage devices` now shows each device's current shard from its newest live claim instead of always `-`. An explicit `currentShard` on the device record still wins.
- Confirmed the coreforge shell docs against the installed 1.11.0 package; updated `theme`, `connectors`, `release-lanes`, and the shared `what`/`how`/`why` pages for external apps, presets, Docker adopter fragments, and the combined publish/release/verify lane, and fixed stale anchors, conformance counts, script paths, manifest fields, and package-path references across the docs sweep.
- Corrected coreforge shell docs for `create` flags and manifest prerequisites, inherited package nav generation, npm probe behavior, and npm tarball file count; added clear skip comments to optional tests and trimmed repeated prose in `AGENTS.md`, `docs/INSTALL.md`, and `labs/COREFORGE_MIGRATION.md`.
- `ORDER BY` written as a position now resolves against a `VALUES` list's generated columns, on the list itself and on a set operation whose leftmost operand is a `VALUES` list. `VALUES (1), (2) ORDER BY 1 DESC` answers `2, 1` where it raised `42P10`; a position past the row width still raises `42P10`.
- MySQL names a `VALUES` list's generated columns `column_0`, `column_1`, and so on, matching MySQL 8.0.19+, where earlier releases of this engine started at `column_1`.
- The release-lanes page links to `/mycelium/publishing` again; the trailing slash pointed at a directory the docs build never emits, and it failed the strict docs deploy on every push.
- `scripts/check_docs.py` now resolves a trailing-slash docs link only against a directory permalink, so that class of broken link fails the local gate instead of the deploy.
- `ROW(...) IS NULL` is true when every field is null and `IS NOT NULL` is true when every field is non-null, so `ROW(1, NULL)` answers false to both, as PostgreSQL does. Before this release both answered from the row's text form, so `ROW(NULL, NULL) IS NULL` was false.
- `row_to_json` keeps duplicate field names, so `ROW_TO_JSON((SELECT 1, 2))` answers `{"?column?":1,"?column?":2}` instead of collapsing to one key. Arithmetic on a row value is `42883 operator does not exist: record op value` rather than a numeric parse error.
- `forage status`, `claim`, `publish`, and `join` now pull a stable read identity that includes the device's own prior blobs, so a repeated `forage claim` sees its live lease instead of claiming the same shard again.
- The Python pairing-token parser accepts the same case-insensitive `GS1-` prefix as the browser client (`gs1-...` no longer fails only on the Python side).
- `mycelium forage publish <foray-root>` now reads the receipts from `<foray-root>/receipts/` instead of treating the foray manifest at `<foray-root>/foray.json` as a receipt. Passing the receipts directory directly still works.
- `forage verify` binds a receipt to its unit, spec, foray, corpus, and pins, requires every deterministic metric, and rejects a rehashed receipt whose metadata or metrics do not reproduce.
- `forage publish`, `colony.load_receipts`, and remote colony merges reject an unbound receipt instead of treating its hash as a proof.
- A foray whose `pins.code` differs from `MYCELIUM_CODE_PIN` or `MYCELIUM_GIT_COMMIT` is refused.
- A rejected write no longer resets the connection before the caller reads the `403`: a pre-body scope, method, or admission rejection drains the length-validated body under a 1 s bound, so Windows clients see the response instead of `WinError 10053`. The connection still closes, so an unread body cannot desynchronize a keep-alive request.
- A text literal or parameter compared with an unqualified key column now compares under the affinity the column actually declares. The default `documents` table's untyped `id` used to make every bare `id` look ambiguous, which dropped the affinity and compared an INTEGER key with text by storage class, so `WHERE id = '2'` matched nothing on SQLite. A declared affinity now wins over an implicit one and two declared affinities that disagree stay ambiguous; `id = '2'`, `id IN ('10')`, `id > '1'`, and `UPDATE ... WHERE id = '2'` all resolve, while `id = 'abc'` still matches nothing.
- A quoted real literal compared with an INTEGER key now reaches the row: `WHERE id = '2.0'` looks up key 2 instead of the impossible key text `2.0`, matching SQLite's numeric affinity on both the read and the write path.
- A text literal compared with a numeric key now follows the dialect's own rule instead of the SQLite one everywhere: PostgreSQL raises `22P02` for `id = '2.0'` and `id = 'abc'`, MySQL reads `'2.0'` as the number 2, and SQLite keeps its numeric affinity, all through `adapter.cast_value`.
- Every named corpus profile now asserts its pinned hash in `build_profile`, and drift raises `ProfileHashMismatch` instead of silently returning a new digest.
- `JSON_LENGTH` returned `NULL` for a one-argument object or array; it now counts keys or elements, and still accepts an optional path.
- A comma-joined query no longer projects the `FROM` items in place of the select list; the parser's local for the `FROM` list had shadowed the select list.
- A row value can no longer reach storage. The insert key, typed column, payload column, and update paths each let one through, so a row could be persisted as its record text; all now fail with `42804`.
- `array_agg` and the new `json_agg` in a window frame raised `UnboundLocalError` instead of returning the frame's values.
- Nested JSON builders returned quoted text instead of nested JSON.
- `generate_series` clamps to the rows still wanted when the projection has a limit, so `LIMIT 5` over a million-element series costs five elements instead of a million.
- A negative `generate_series` step was negated twice and walked forwards into the row cap.
- `interval '1 day -2 hours'` was parsed as a year-month token, and `Interval` printed `-1 day 02:00:00` for the value `22:00:00`. Days and time now normalize to one sign at construction, matching PostgreSQL: `'1 day -2 hours'` is `22:00:00`, `'26 hours'` is `1 day 02:00:00`.
- `INTERVAL '90'` and any other bare trailing number now parse as seconds, matching PostgreSQL: `'0'` is `00:00:00`, `'90'` is `00:01:30`, and `'1 day 3'` is `1 day 00:00:03`. A trailing word that is not a unit still raises `22007`.
- A quantified comparison over an empty set now decides on the set alone: `NULL = ANY (ARRAY[]::int[])` is `FALSE` and `NULL = ALL (ARRAY[]::int[])` is `TRUE`, matching PostgreSQL and `IN`, instead of returning `NULL` because the scalar was `NULL`.

## [0.5.0] - 2026-12-24

### Added
- Lane attestation records the issue body hash and edit time, re-verifies edited issues, removes the valid label on invalid edits, deduplicates outcome comments, uploads verification artifacts, and has a manual self-test job.
- `scripts/preflight.py` maps changed paths to focused checks, `scripts/pr_contract.py` enforces a task key or external-proposal marker and a fresh base, and named CI gate failures point at the failing check.
- `/lanes` and `/ideas` show the verified lane-results ledger (empty until the workflow records a live attestation), and `/lanes` shows the rate-floor and search-budget frontier.
- Timing-free sweep reports have their own gate, `experiments/lane_plan.py` prints a data-only next-experiment plan, and the browser codec path is covered across the full 224-lane LaneSpec grid.
- SQL insert plans are cached per schema generation, and ordered tombstone point delete compacts the row map only when dense reads or snapshots need it.

### Changed
- **The write lanes stop paying twice per row (T391-PERF-9KQ3W).** A single-row `INSERT` or `UPDATE` builds its own row, so it now stages through the owned door instead of the public put, which cloned the payload and copied and re-validated the vector. The WAL then takes over: vectors of 64 components or fewer pack with a cached `struct.Struct` instead of three NumPy dispatches, and flat payloads encode through a compiled JSON writer that falls back to `json.dumps` for nesting, non-string keys, and non-finite floats. The fast lane can only reproduce canonical bytes, and a test pins that across escapes, unicode, control characters, subnormals, and the empty object.
- The same board on 100k rows: `bulk_insert` 48,373 to 64,493 rows/s, `bulk_insert_batch` 81,324 to 94,530 rows/s, `txn_100` 9.26 to 8.37 ms, and point delete 10,641 to 11,747 ops/s. Every lane digest is unchanged.
- `experiments/search_perf.py` receipts record source, corpus, config, commit, and plan provenance; `experiments/search_gate.py` rejects stale baselines and config or plan drift, and the scale gate uses a fresh pinned baseline.
- Changelog entries use `changelog.d/` fragments, and `CONTRIBUTING.md` plus the PR template document task keys, fresh bases, focused preflight, and shared-doc bookkeeping.

### Fixed
- **A multi-row insert into a table without a vector column shared one vector between rows.** The compiled insert plan carries a single zero vector, and staging hands arrays to the store by reference, so every row of the batch aliased one array and mutating one row moved all of them. Each row copies it now, and a test asserts distinct buffers.
- SQL point delete no longer shifts the whole key map per statement, and transaction batches no longer copy caller-owned vectors and payloads.

## [0.4.0] - 2026-12-22

### Added

- **The WAL row assembler is a Rust lane (T069-SYN-96MXM).** A bulk
  `put_many` spent most of its encode time in a per-row Python loop: key length
  prefixes, the float32 vector copy, the frame header and its CRC32. That
  assembly is now `mycelium_core.encode_wal_put_many_json` (and
  `encode_wal_put` for a single row), reached through the same
  `MYCELIUM_NATIVE` switch as the codec and scan lanes, with the pure-Python
  encoder kept as the fallback and as the `shadow` oracle. `encode_record` on a
  5,000-row batch went 27.2 ms -> 7.8 ms (3.5x) and a whole `put_many` 43.4 ms
  -> 22.7 ms (1.9x) at 32D. The payload JSON stays Python's: one `json.dumps`
  of the whole batch (instead of one call per row) is cut back into per-row
  slices by a structural scan in Rust, so the payload bytes are byte-identical
  by construction rather than by a second implementation of CPython's escaping
  and float repr. A ragged batch -- the frame format allows a different width
  per row, a matrix does not -- stays on the Python encoder instead of being
  refused. `tests/test_wal_native.py` pins byte equality across every record
  shape, a 200-payload randomized corpus (unicode, control characters, big
  ints, floats, nesting, nulls), the ragged fallback, and a `shadow` run that
  must fail on a drifted frame.


- **Opt-in high-recall residual E8 codecs (T267-CORE-84WKW,
  T271-BRIDGE-1E9W9).** `packed-residual-e8-hp` adds a 2-16 bit packed scalar
  residual to the E8 base code; `packed-residual-e8-e8` adds a packed E8
  lattice residual with about 10% lower MSE at one extra byte per 64D vector.
  Existing codec bytes, snapshot formats, and the 6+5 default lane are
  unchanged.   Python and Node read/write both pilots, round-trip `MYCS3` and
  `MYCS4` reads with Node `MYCS3` writes, and match golden bytes; Python and
  Node CLIs accept both codecs.

- **Rust/native parity and opt-in high-recall lanes (T273-CORE-0GTJD).**
  Rust `E8HPCodec`/`E8E8Codec`, manifest validation, snapshot dispatch, PyO3
  `NativeE8HP`/`NativeE8E8`, and WASM exports match the golden fixtures and
  snapshot round-trips. `LaneSpec` adds opt-in `e8-hp` and `e8-e8` kernels with
  ids `e8-hp.v1.d64.b8.q6.r10` and `e8-e8.v1.d64.b8.q6.r10` at 64D, 6 base
  bits, and 10 residual bits (2-16 residual bits accepted). `lane_block()`,
  `MYCS3`/`MYCS4` lane receipts, sharded portable receipts, and the edge lane
  validator/parser agree on the ids and hashes. Existing `d4`/`e8` ids and
  hashes and the default `packed-residual-e8` 6+5 lane are unchanged.
  `select_lane()` treats both new kernels as E8 family and recommends
  `e8pq`/`e8ivf`.

- **Browser high-recall lane support (T283-CORE-99ZBK).** The shared browser
  codec core now fits `e8-hp` and `e8-e8` codecs, and the lane lab has an
  opt-in high-recall mode that adds the six reviewed 6+10, 6+14, and 6+16
  lanes to the default 56-lane sweep (62 lanes at 64D, `task_id`
  `local-synthetic-62`, `corpus.high_recall: true`). The default sweep, task
  manifest, and existing receipts stay unchanged. The trusted verifier and
  receipt checks accept the opt-in receipts and recompute all 62 lanes.

- **WASM execution and high-recall conformance coverage (T284-CORE-0G15F).**
  The Rust CI job now executes the WASM exports instead of only compiling them:
  the pinned wasm-bindgen 0.2.130 CLI runs `experiments/rust_wasm_check.mjs`
  and `tests/wasm_high_recall.test.mjs` over free functions, `Wasm*` structs,
  both high-recall golden fixtures, round-trips, format helpers, and error
  paths. The cross-runtime conformance corpus adds `e8-hp` and `e8-e8` 6+10
  golden snapshots with Python, Node, and browser parity (185/185 checks), and
  `tests/test_format_freeze.py` pins both high-recall lane ids and spec hashes.
  Existing lanes, defaults, golden bytes, and snapshot formats are unchanged.

- **Hard-query and high-recall performance regression checks (T286-CORE-75GS4).**
  Added a deterministic near-tie query set (top-10 boundary gaps around
  4e-9-6.2e-9 squared L2) and Python/native/Node parity checks. At 6+14 both
  high-recall codecs have exact-order failures (64D: 21 for `e8-hp`, 27 for
  `e8-e8`; 128D: 16 and 40), while at 6+16 both keep exact order with zero
  missed top-10 queries. Added Python and native speed, memory, and snapshot-size
  regression checks for both codecs across 6+10/14/16 at 64D/128D; code widths
  and raw code sections stay unchanged. `experiments/high_recall_perf.py`;
  receipt `labs/data/hard_query_speed_t286_75gs4.json`.

- **Precision shelf and near-exact holdout evidence (T266-PERF-M7WWC,
  T272-PERF-CA4BF).** Decimal coordinate rounding reaches the recall shelf at
  3-4 places; score rounding reaches recall@10 0.9998-1.0 at 4 decimals.
  High-bit residual E8 6+10 (133 B) had zero missed top-10 queries on three real
  splits; across a 10,800-query multi-seed holdout, 6+14 (165 B) had zero
  missed top-10 queries but 6 exact-order swaps, while 6+16 (181/182 B) matched
  exact ordered top-10 on all 10,800 queries. Receipts:
  `labs/data/precision_shelf_t266_m7wwc.json`,
  `labs/data/near_exact_holdout_t272_ca4bf.json`.

- **Community algorithm arena (T269-API-8ATSD).** A data-only algorithm
  registry, JSON submission schema, and deterministic four-corpus arena report
  Pareto fronts and high-recall shelves without executing submitted code. See
  `docs/ALGORITHMS.md` and `labs/data/algo_arena_t269_8atsd.json`.

- **Rotation and 4D+ block study (T270-CORE-ZYMF3).** Seeded Hadamard, DCT,
  dense QR, and permutation sweeps show orthogonal mixing lowers reconstruction
  MSE by 20-93% at equal bytes, while no single basis wins everywhere. Existing
  opt-in Hadamard stays the shipped transform, and FWHT is now vectorized
  bitwise-identically.


- **One collection contract (T260-API).** `mycelium.Collection`,
  `collection_capabilities()`, and `open_collection()` give local, key-sharded,
  vector-sharded, and portable handles one query surface. Sharded search,
  batch search, count with key bounds, and merged key-ordered scan now accept
  filters; vector-sharded search and scan do too. Capability metadata is
  JSON-safe, and `open_collection()` detects local, sharded, vector-sharded,
  and portable paths without a service or dynamic imports.

- **Contiguous core search cache (T261-PERF).** `MyceliumKV` keeps one owned
  contiguous vector matrix and cached squared norms, reuses it for exact flat
  and filtered subset search, caches the decoded code matrix for
  `source="codes"`, uses batch ordered payload-index updates, and skips WAL
  base64 round-trips during replay. On 50k x 64D, filtered search is 1.4-1.8x
  faster than the previous staging tree across equality, all-rows range, and
  `$or` filters with identical digests. Receipt:
  `labs/data/filtered_search_t261_mbwjj.json`.

- **Payload-index bulk adds, IVF batch search, and subset L2 helpers
  (T261-PERF).** `PayloadIndex.add_many()` merges ordered lists once, IVF
  indexes batch centroid routing and grouped reranks, and `l2` exposes cached
  norm subset top-k with exact tie order.

- **Cross-runtime writes for all codecs (T263-BRIDGE).** Node now reads and
  writes `packed-e8`, `packed-residual-e8`, `packed-d4`, and `scalar-int8`
  snapshots. A snapshot loaded from `MYCS4` saves as a valid `MYCS3` manifest.
  Node filtered search and `searchBatch()` match Python predicates, and the
  canonical JSON encoder now matches Python half-even rounding for `MYCS4`
  content hashes.

- **Sidecar batch search and collection metadata (T263-BRIDGE).** The Vant
  sidecar adds read-role `/search-batch`, returns explicit per-collection search
  metadata, fixes `explain=true` without a filter, and the Vant connector adds
  `searchBatchAsync()` plus snapshot `where`/batch forwarding.

- **Lazy extension registries (T264-EXT).** Adapter and connector surfaces load
  lazily, aliases register in process, and connector specs can carry optional
  `supported_adapters` and `capabilities` metadata. The core import boundary is
  unchanged.

- **API and upgrade guides.** `docs/API.md` documents the public Python and
  Node surfaces and collection handles; `docs/UPGRADING.md` records the
  compatibility rules for moving from earlier releases.


### Changed

- **Grouped SQL aggregates run as array work (T333-SQL-ENYQ0).** A filtered
  `GROUP BY` used to answer from the payload index and then walk candidate rows
  in Python: 38-46 ms for `sum`/`avg`/`min`/`max` over 20 groups at 100k rows.
  `mycelium/store/columns.py` keeps revision-scoped column views over the
  store's payloads (a table mask, a numeric float64 view and a coded int32 view
  per field, and the id-to-key-order rank map), filled in one pass and dropped
  on the next write. `Engine._column_group_aggregate` answers one table, a
  plain-column `GROUP BY`, `count`/`sum`/`avg`/`min`/`max` over one column, a
  pushed filter, `ORDER BY` over a select position, and `LIMIT`/`OFFSET` from a
  mask and array reductions, and falls back to the row path for `HAVING`,
  `DISTINCT` aggregates, CTEs, set operations, windows, MySQL text group keys,
  and any field it cannot represent exactly. A transaction store has no views,
  so staged rows stay exact. 100k rows, 20 groups: `sum` 38.1 -> 1.18 ms,
  `min`/`max` 46.5 -> 1.75 ms, all five aggregates 44.2 -> 2.82 ms, group count
  6.1 -> 0.93 ms, `WHERE n > 500 ... LIMIT 5` 17.0 -> 0.39 ms; 58x-574x against
  the row path. 50k declared SQLite table: `group_by_float` 46.1 -> 0.54 ms,
  `group_by_float_wide` 77.8 -> 0.80 ms, `filter_agg_float` 4.5 -> 0.24 ms,
  with identical answer digests. MySQL group keys are now gated on the declared
  type's OID, so `double precision` groups. Report
  `labs/reports/T333_SQL_COLUMN_AGGREGATES.md`.


- **One kernel table per runtime (T285-CORE-HPDZ8).** Python derives lane
  validation, canonical hashing, lane ids, CLI choices, lane selection, and
  receipts from one `KERNEL_TABLE` in `mycelium/store/lane_spec.py`. The edge
  functions share one frozen kernel table and validation/parser/hash helpers in
  `web/functions/api/lanes/_lane.js`. Duplicate kernel tables and SHA-256/range
  validation code are removed; a cross-runtime audit found zero mismatches for
  282 valid specs and rejected invalid specs and lane ids identically. Existing
  lane ids, hashes, defaults, and snapshot formats are unchanged.

- **Faster packed codec batch encode/decode (T268-CORE-NCYBP).** Vectorized
  D4/E8/residual batch packing, unpacking, and lattice parity keep encoded
  bytes unchanged. On 20k x 64D, residual E8 batch encode drops from 116.85 to
  65.67 ms and decode from 32.74 to 19.45 ms; scalar encode is about 4x faster.
  Benchmark: `experiments/codec_speed_bench.py`.

- **SQLite `GLOB` is supported (T283-SQL).** The case-sensitive pattern operator
  takes `*`, `?`, and `[...]` classes with ranges, `^` negation, and a leading
  `]` literal, plus `NOT GLOB` and parameterized patterns. It is gated on the
  adapter: PostgreSQL and MySQL reject it with a syntax error. `GLOB` on a text
  key column reads the storage-key range its literal head names, so
  `WHERE id GLOB 's001*'` no longer scans; a wildcard-free pattern is an exact
  key, and a pattern that covers more than half the table keeps the scan. The
  SQLite corpus gains a five-step `glob-pattern` case (57/57) and the plan
  receipt records 22 implemented features. On 36,000 rows a narrow prefix falls
  from 153.67 ms to 0.29 ms (528x) and a wildcard-free pattern from 153.07 ms to
  0.29 ms (535x); class, table-covering, and trailing-column controls stay at
  scan cost. `tests/test_sqlite_glob.py` (41 tests).


- **Version and package metadata.** The Python, npm, Rust, native-wheel, and
  lockfile versions move together; the package classifier moves to Beta and the
  description names the fast, safe, portable focus.

### Performance

- **The default native codecs decoded a row at a time (T292-CORE).** `D4Codec`,
  `E8BaseCodec`, and `E8Codec` gain `decode_into`, and the PyO3
  `decode_batch` borrows its `bytes` input, allocates one contiguous
  `PyArray2<f64>`, and fills rows directly. Code bytes and decoded arrays are
  unchanged, and each `decode_into` rejects a mis-sized output. Wrapper batch
  decode is 1.09x-1.28x and direct decode 1.12x-1.43x on eight alternating
  pinned rounds with matching SHA-256. A reusable encode scratch measured
  0.94x-1.03x and was dropped. `experiments/native_default_batch_speed.py`;
  receipts `labs/data/native_default_batch_speed*.json`.

- **Native high-recall batch decode fills NumPy rows in place (T288-CORE-RGNC1).**
  `E8HighCodec::decode_into` decodes directly into one contiguous float64
  matrix, the PyO3 binding borrows input `PyBytes` without copying, and
  `_validated_codes` validates in one pass. All 12 T286 workload cases keep
  byte-identical decoded arrays and `decoded_sha256`. Alternating pinned
  median runs (six rounds) measured the native wrapper 1.01x-1.14x faster
  than staging (direct binding 1.02x-1.17x). The committed receipt shows 10 of
  12 rows faster than staging (0.94x-1.39x, median 1.07x) and 3.57x-4.81x
  faster than Python; the two receipt rows below 1.0x are shared-runner noise.
  `experiments/native_hp_decode_speed.py`; receipts
  `labs/data/native_hp_decode_baseline_t288_rgnc1.json` and
  `labs/data/native_hp_decode_speed_t288_rgnc1.json`.

- **Native high-recall batch encode now beats Python (T287-CORE-E0Z1G).**
  Replaced bit-by-bit packing and per-block parity `Vec` sorts in the Rust
  codecs with piecewise bit I/O and a single-pass stable tie-order fix, and
  added a reusable scratch batch path for `E8HighCodec`. On the T286 workload
  native batch encode is 1.3x-1.9x faster than pure Python and 1.7x-2.8x
  faster than the old native path, with byte-identical `codes_sha256` for all
  12 cases. `experiments/native_hp_encode_speed.py`; receipt
  `labs/data/native_hp_encode_speed_t287_e0z1g.json`.

- **A comparison on a text key scanned the whole table (T284-SQL).** A
  one-column text key stores the value as its own bytes, so value order is
  storage order: `WHERE id > ?`, `>=`, `<`, `<=`, and `BETWEEN` now seek the
  range instead of scanning, and several bounds on the same column intersect.
  A composite key encodes a typed JSON array and a non-text key is coerced to
  text, so neither keeps value order; those keep the scan, and so does a
  folding dialect. A range read walks the rows it returns, so a range over more
  than a quarter of the table keeps the scan. On 12,000 rows an 8% range falls
  from 39.96 ms to 4.28 ms (9.3x), a 100-row page from 51.37 ms to 0.75 ms
  (68.7x), and a 25% range from 40.20 ms to 12.28 ms (3.3x) while half and full
  ranges stay at scan cost. `tests/test_sql_key_range.py` (40 tests).

- **A residual predicate over a key range read the whole range (T291-SQL).**
  `_split_key_bounds()` separates the bounds on the one key column from the
  residual conjuncts, and the residual becomes one payload filter for
  `db.count(where=..., start=..., end=...)` and for `db.scan(where=...)`. A
  count now intersects the range with the payload plan, and a page is a page of
  matches, so `WHERE id > ? AND n > 500 ORDER BY id LIMIT 10` stops after ten
  matches instead of after ten keys. An untranslatable residual (`LIKE`, a
  pattern, a folding dialect's text) keeps the read of the whole range, the
  quarter-table guard stays on the unfiltered read, and the exact SQL predicate
  still runs over the rows returned. On 50,000 rows a residual count falls from
  201.67 ms to 6.85 ms, a `BETWEEN` residual count from 502.36 ms to 4.86 ms, a
  residual page from 246.20 ms to 3.41 ms, and a descending residual page from
  234.92 ms to 3.37 ms. `tests/test_sql_count_plan.py` (24 tests),
  `tests/test_sql_key_range.py` (60 tests).

- **`count(*)` built a row for every match (T290-SQL).** A statement that is one
  `count(*)`, `count(1)`, or `count(key)` now counts without building rows when
  a predicate is nothing but bounds on the one key column, or when the payload
  index answers it exactly; a conservative plan and a residual predicate keep
  the row path, so the filter semantics do not change. Neither shortcut is
  subject to the range quarter-table guard, because nothing walks the range.
  On 50,000 rows a full key-range count falls from 183.80 ms to 1.83 ms, a 50%
  range from 183.47 ms to 1.81 ms, a 4,167-row `BETWEEN` from 489.38 ms to
  1.84 ms, and `count(*) WHERE n > 500` from 146.99 ms to 7.25 ms.
  `tests/test_sql_count_plan.py` (22 tests), `tests/test_sql_key_range.py`
  (59 tests).

- **A key-ordered `LIMIT` read the whole range first (T287-SQL).** The key order
  is the requested order, so `ORDER BY id LIMIT n` on a key range now reads only
  `OFFSET + LIMIT` rows, ascending or descending, and the quarter-table guard no
  longer applies to a bounded read. A residual predicate, `GROUP BY`,
  `DISTINCT`, or a different order still reads the whole range so the filter runs
  before the page. On 50,000 rows a 100-row page over a 99% range falls from
  193.17 ms to 0.98 ms (197x), a descending page from 208.60 ms to 0.47 ms, and a
  page at `OFFSET 500` from 195.75 ms to 2.98 ms. `tests/test_sql_key_range.py`
  (57 tests).

- **`LIKE 'literal%'` on a key column scanned the whole table (T282-SQL).** A
  primary key is the storage key, so the pattern's literal head is a byte prefix
  of it. A case-sensitive `LIKE 's001%'` now seeks that range (or the leading
  component of a composite key), and a pattern with no wildcard reads the exact
  key. `'%literal'`, `'literal%d'`, `_`, an `ESCAPE` clause, `ILIKE`, and every
  folding dialect keep the scan; a pattern that covers more than half the table
  keeps it too, because the probe's paging costs more than the scan at that
  width. On 36,000 rows a narrow prefix falls from 151.25 ms to 0.26 ms (582x),
  a wildcard-free pattern from 146.39 ms to 0.29 ms (500x), and a table-covering
  pattern stays at the scan's own cost. `tests/test_sql_key_probe.py` (34
  tests) pins the shapes, the escape and folding fallbacks, and the guard.

- **A leading key prefix scanned the whole table (T281-SQL).** T280 read a
  composite primary key by storage key only when every key column was
  constrained, so `WHERE sku = ?` on `(sku, region)` still scanned. The storage
  key is the encoded key array, so a constrained leading prefix is contiguous:
  the executor now seeks that range, pages it in bounded steps, and leaves the
  trailing columns to the exact predicate. A folding adapter (MySQL text) keeps
  the scan, because the range compares bytes; integer keys still probe. On
  36,000 rows a leading equality falls from 161.12 ms to 0.29 ms (558x), a
  leading `IN` from 145.27 ms to 0.36 ms (402x), and a list of every leading
  value stays at the scan's own cost. `tests/test_sql_key_probe.py` (24 tests)
  pins the ranges, the collation gate, and the fallbacks.

- **A composite primary key scanned the whole table (T280-SQL).** The key is
  the storage key, so a fully constrained predicate can read the named keys
  instead of scanning; T277 did that for a single-column key only. A key column
  is now served by an equality or an `IN` list, and the probe reads the product
  of those lists in bounded chunks. On 36,000 rows a composite equality falls
  from 171.88 ms to 0.24 ms (704x) and `region IN (...)` from 170.43 ms to
  0.33 ms (523x). A probe costs more per value than a scan costs per row, so a
  list covering a large part of the table declines to the scan (measured
  crossover: about a third of the table); a predicate that constrains only part
  of a composite key still scans. `tests/test_sql_key_probe.py` (17 tests) pins
  the shapes, the fallbacks, and that both paths return the same rows.


- **The tokenizer was the largest cost of a bulk load (T278).** Comment
  prefixes were probed at every token position, twelve multi-character operators
  were tried in sequence for every punctuation character, and identifiers,
  numbers, and strings were scanned one character at a time. Each is a fast path
  now. Twelve 1,000-row `INSERT` statements parse in 227.395 ms instead of
  336.662 ms (1.48x), and a 12,000-row bulk insert falls from 694.007 ms to
  594.220 ms. `tests/test_sql_tokenizer.py` pins the token stream, the dialect
  differences, and the error for a character no branch consumes.


- **A primary-key `IN` list scanned the table instead of reading keys
  (T277).** The key is the storage key, so the payload index cannot serve it and
  `_primary_key_rows()` only understood `key = value`. A 1,000-key
  `WHERE id IN (...)` over 36,000 rows took 41,993 ms; it now reads the named
  keys with one `get_many()` and takes 5.863 ms. The list is bounded at 10,000
  values and falls back for a `NULL` candidate, a non-constant value, or a
  composite key; `UPDATE` and `DELETE` share the path.

- **A constant `IN` list was re-evaluated for every row.** It is folded once per
  statement into a `frozenset` lookup. Mixed types, row-dependent candidates,
  and adapters that fold text (MySQL collation) keep the per-candidate
  comparison, so case-insensitive matching is unchanged.

- **Literal-heavy statements parsed slower than they ran.** A literal followed
  by `,` or `)` skips the precedence ladder, and the parse-cache safety walk
  uses a stack with a per-type field cache. A 12,000-row bulk `INSERT` falls
  from 860.653 ms to 694.007 ms and parsing the same statements from 473.968 ms
  to 336.662 ms.

- **A key-ordered page no longer reads the table (T294-SQL-TSXRN).** Every
  `ORDER BY` forced a full scan and a sort, even when the order was the single
  primary-key column ascending, which is already the storage order. On 50,000
  rows `ORDER BY id LIMIT 10` falls from 140.78 ms to 0.09 ms and
  `WHERE n = ? ORDER BY id LIMIT 10` from 131.97 ms to 1.28 ms. A descending
  key order walks the store from the end, so `ORDER BY id DESC LIMIT 10` falls
  from 156.11 ms to 0.19 ms and its filtered form from 140.87 ms to 1.28 ms; a
  multi-column, expression, or `NULLS FIRST/LAST` order still reads every match
  and sorts. `SELECT DISTINCT ... LIMIT` stops the scan once the page holds
  enough distinct values, in growing pages of 256 rows, so `SELECT DISTINCT
  bucket FROM t LIMIT 2` on 50,000 rows falls from 167.49 ms to 0.06 ms; an
  unpushable predicate or a sort on a projected column still reads every match.
  `experiments/sql_scan_limit_bench.py`. The differential fuzz
  (`experiments/sql_path_fuzz.py`) now generates `UPDATE` and `DELETE` as well
  as `SELECT`, builds two databases from one seed, and compares the result and
  the whole table after every statement, so the write shortcuts are covered.
  A declared column that a row never carried now reads as `NULL` everywhere:
  `x.n`, `t.n`, and `d.n` on an aliased or joined scan, `DELETE`/`UPDATE`
  predicates, and `RETURNING`, which all raised `column does not exist`
  before. The fill happens on a copy, so an update never stores a field the row
  never had, and an unknown column still fails with `42703`. `min(col)` and
  `max(col)` answer from the sorted key list or the payload index instead of
  building every row: on 100,000 rows `min(n)` falls from 353.8 ms to 0.035 ms
  and a filtered `min(n) WHERE s = 's7'` from 12.7 ms to 0.107 ms, with
  identical answers. A mixed-type field, a conservative filter, a key prefix,
  or a transaction overlay still takes the row path. The differential fuzz
  (`experiments/sql_path_fuzz.py`) toggles that shortcut too, builds a payload
  index on both sides, and projects `min`/`max` over the key, integer, text, and
  boolean columns: 3,600 statements across three dialects report no
  differences, and a mutation that answers `0` is caught. `GROUP BY` counts
  and `count(DISTINCT col)` read the payload index's posting lengths instead of
  building every row: on 100,000 rows a 50-group `GROUP BY` falls from 251.6 ms
  to 4.62 ms, `count(DISTINCT s)` from 384.5 ms to 0.047 ms, and `count(s)`
  from 374.5 ms to 0.050 ms. Group order matches the row path, and a filtered
  group, another aggregate, `HAVING`, `ORDER BY`, or a transaction keeps the
  row path. `sum`, `avg`, `min`, and `max` join it in one index pass: a
  five-aggregate statement on 100,000 rows falls from 696.5 ms to 0.839 ms,
  `sum(n)` from 382.1 ms to 0.331 ms, and a filtered `sum(n)` from 14.0 ms to
  3.76 ms. Sums and averages need integer values, since a float sum depends on
  row order; MySQL's four-decimal integer average is preserved. An `ORDER BY`
  on one payload column with a `LIMIT` reads its page straight from the ordered
  index: on 100,000 rows `ORDER BY n LIMIT 10` falls from 288.3 ms to 2.08 ms,
  `DESC LIMIT 10` from 288.1 ms to 2.37 ms, and a filtered page from 11.49 ms
  to 2.56 ms, with ties, NULL placement, and `OFFSET` unchanged. A `SELECT
  DISTINCT` of one payload column ordered by that column reads its values from
  the index: on 100,000 rows 456.5 ms becomes 0.060 ms, and a filtered version
  14.41 ms becomes 3.43 ms. The primary key can be the `ORDER BY` tiebreak, so
  the pagination shape `ORDER BY n DESC, id DESC LIMIT 10` falls from 454.0 ms
  to 1.90 ms. A range on that column starts the page at its first matching
  value, so `WHERE n >= 500 ORDER BY n LIMIT 10` falls from 324.7 ms to 0.160 ms
  without building a candidate set. A filter with two conditions no longer
  materializes its candidate set just to report a plan estimate, so
  `WHERE n >= 400 AND n < 600 ORDER BY n LIMIT 10` falls from 15.10 ms to
  0.233 ms and a two-range plan from 13.267 ms to 0.029 ms. `serve-http
  --portable` and `python -m mycelium_ext.connectors.sql --portable` serve SQL
  read-only from a portable `MYCS3`/`MYCS4` snapshot in place, and `/health`
  reports `portable`. The shared `/srv` fixture
  `srv/rust/tests/fixtures/corpus.mycs3` is now also a SQL oracle: nine `WHERE`
  predicates must select the same keys as the JSON filter language the sidecar
  `search` takes. `ATTACH DATABASE` accepts a portable `MYCS3`/`MYCS4` artifact
  as a read-only schema, so one session can join local rows with a shipped
  snapshot. A handle opened with `open_portable` can repackage its artifact
  (`MYCS3 <-> MYCS4`) without a writable copy; a fixed-`created` round trip is
  byte-identical.

- Two proposed lanes have a written contract and no code:
  `labs/PRD_ENCRYPTION.md` (opt-in `MYCE1` sealed artifacts for stolen media and
  untrusted hosts, chunked AEAD, key wrapping, client-side search) and
  `labs/PRD_GAMES.md` (world, tick, action, heartbeat, checkpoint, replay for
  game engines and real-time apps). Neither changes a default. Encryption
  shares adopt Vant's horcrux shard record so its carriers can carry a paper
  share of a sealed artifact, and the games lane is pinned to Godot 4.7.2 with a
  specified C ABI for Unity and Unreal.

- **Portable artifacts over both SQL wire doors (T324-SQL-0MMY0).**
  `--portable` was already on the SQL runner; `tests/test_sql_portable_wire.py`
  now proves it with real clients on both protocols. `pg8000` and `pymysql`
  read the snapshot through `SELECT`, `SHOW`, and the catalog, and a write or
  DDL is refused with the artifact's SHA-256 unchanged and no WAL, lock, or
  delta created beside it. The MySQL door maps SQLSTATE `25006` to `1290`
  (`ER_OPTION_PREVENTS_STATEMENT`) instead of falling through to `1105`.

- **The `/srv` filter language past equality (T325-SRV-TDDJ0).** The Rust
  sidecar evaluated `{"field": value}` and nothing else. It now runs the whole
  `mycelium/filters.py` language: `$eq`, `$ne`, `$in`, `$nin`, `$gt`, `$gte`,
  `$lt`, `$lte`, `$exists`, and nested `$and`/`$or`, with typed comparisons, a
  boolean never matching a number, missing fields never matching a field
  operator, and malformed or unknown operators narrowing to no match.
  `srv/rust/tests/filter.rs` pins the same nine predicates the SQL oracle pins
  on `corpus.mycs3`.

### Fixed

- **A codec encodes at the fit precision its snapshot declares
  (T326-SQL-0XRCN).** A compact store kept two fits: the snapshot stored
  `compact_center`/`compact_scale` as `float32`, but the live codec encoded
  with the `float64` fit it computed, so a reloaded codec produced different
  code bytes for the same vector and `fit_sha256` moved on reload. Every codec
  now declares its fit at `float32` and encodes with it: `fit()` rounds the
  center and rounds the scale up so the fit still covers its training vectors,
  and a fit loaded from an existing artifact is used exactly as that artifact
  declares it, so Python, the browser, and the native bridge read one artifact
  the same way. Python and
  JavaScript declare the same numbers, so a `MYCS3`/`MYCS4` artifact from either
  runtime carries the fit a reload reproduces. Code bytes and digests moved
  once, with the conformance golden corpus regenerated; the harness now
  compares the product writer exactly instead of "within float32". With one
  declared precision, `export_portable()` writes from the open store instead of
  reloading its snapshot: 1.60x at 200k x 64D and 1.73x at 1M x 64D with
  identical bytes. `python -m experiments.export_cost` regenerates the receipt.


- **`UPDATE ... FROM` and `DELETE ... USING` match through a key index
  (T327-SQL-EERNJ).** Both statements merged the target with every source row,
  so a 5,000 x 5,000 statement built 25M pairs before touching storage. The
  equality conjuncts between the target and the source now bucket the source
  once and each target row tests only its bucket; the exact predicate still
  runs on every candidate, so the answers are unchanged. On 1,000 x 1,000 rows
  the `UPDATE` falls from 5.447 s to 0.0208 s and the `DELETE` from 2.944 s to
  0.0216 s; 5,000 x 5,000 runs in about 0.1 s. A statement without an equality
  keeps the cartesian path and now fails fast above 1,000,000 row pairs with
  `54000`. `python -m experiments.sql_update_from` regenerates the receipt.



- **A pushed SQL filter now answers exactly what the predicate answers
  (T293-SQL-PPM6T).** `planner.to_json_filter` translated `x IS NULL` to
  `{"x": null}`, which the payload filter reads as "present and null", so a
  payload that never carried the field was dropped before the predicate ran:
  `WHERE s IS NULL` lost that row and the projection of the same row reported
  NULL. It also translated `<>` and `NOT IN` to `$ne`/`$nin`, which match a
  present null, and `x = NULL` to `{"x": null}`, which matches every null where
  SQL matches nothing, so the exact count and key-range page shortcuts
  overcounted and could stop on a row the predicate then rejected. The
  translation is now exact or absent: `<>` becomes `$and` of "not null" and
  "not equal", `IN` drops null entries, `IS NULL` matches the present-null or
  absent shape, `= NULL` and `<> NULL` push nothing, and anything inexpressible
  still falls back to the row path. `experiments/sql_path_fuzz.py` compares
  every shortcut with the plain row path and reports 0 differences over 2,700
  statements; corpora gain a `null-comparison-semantics` case in all three
  dialects.

- **`DISTINCT` with a `LIMIT` could return fewer rows than asked for
  (T294-SQL-TSXRN).** The scan stopped after `offset + limit` rows whenever the
  predicate was pushed, but `DISTINCT`, `GROUP BY`, `HAVING`, a window frame, a
  set operation, and an aggregate decide the count after the scan.
  `SELECT DISTINCT tenant FROM documents LIMIT 2` returned one row when the
  first two rows shared a tenant. The scan now reads every match whenever one
  scanned row is not one output row, and the same flag is what lets a plain
  projection stop early.

- **A syntax error reported the wrong SQLSTATE (T293-SQL-PPM6T).**
  `SQLSyntaxError` was a bare `ValueError` with no code, so the HTTP API and
  the D1 envelope reported a syntax error as `22023` (invalid parameter value).
  It is now an `SQLError` subclass with `42601` (syntax_error), and both doors
  report it. `tests/test_sql_engine.py`, `tests/test_http_api.py`,
  `tests/test_sqlite_http.py`.

- **`count(*)` inside a transaction saw only committed rows (T290-SQL).** The
  count fast paths read the store's key list and payload index, which a
  `Transaction` overlay stages rows into but does not update, so a staged
  `INSERT` was missing from `SELECT count(*)` until commit. The fast counts now
  decline for an overlay and the row path answers from `db.scan`, so staged
  rows are counted. `tests/test_sql_count_plan.py`.

- **The same button rendered at two widths, so the visual gate was red in CI
  (T279-SITE-M6YYP).** A `<button>` does not inherit the page font; the
  user-agent sheet gives it Arial, and fontconfig substitutes that name per
  host - DejaVu Sans on a bare container, Liberation Sans on a runner that
  ships it. `/lab` and `/bench` are the two pages with real `<button>`
  elements, and both drifted at desktop width in both themes while every
  link-styled control stayed identical. `web/src/pages.css` now sets
  `.btn { font-family: inherit; }`. Reproduced byte for byte locally by
  installing Liberation Sans: the four slots failed at the CI sizes (98,279 /
  98,951 / 87,485 / 87,769 bytes) before the rule and pass after it. Baselines
  are unchanged; the committed PNGs were already the inherited-font render.

- **`docs/PUBLISHING.md` and `AGENTS.md` described a pin the tree had left.**
  Both said `coreforge: 1.8.1` and told the reader to wait for coreforge#240.
  The pin moved to 1.9.0 with the 0.3.1 cut, which carries the
  `tagTrigger`/`environments` knobs; `coreforge publish declare --check` now
  PASSes against the committed lane, and `check`, `sync:check`, `build`, and
  `doctor` are green on it.


- **Owned records at every API boundary (T259-CORE).** Vectors and payloads are
  copied on write and returned as owned copies, so caller mutation cannot
  corrupt a store, a payload index, or a transaction savepoint. `json_equal()`
  treats JSON booleans and numbers as distinct everywhere.

- **Crash-safe restore (T259-CORE).** `MyceliumDB.restore()` writes and fsyncs
  an intent marker and recovers it on the next open, so a crash between moving
  the old WAL aside and replacing the snapshot cannot lose acknowledged writes
  or apply stale WAL records to the restored snapshot. `verify()` now checks
  the live payload index and accepts intentional `load_vectors=False` handles;
  vector-requiring calls raise clear errors.

- **Atomic journals and strict deltas (T262-REL).** Failed delta-journal or
  change-feed appends truncate back to the previous length and fsync, leaving
  no torn frame. Portable and delta payloads use strict JSON validation, and
  replication and branch diff/merge use JSON-semantic payload equality.

- **Safer branches, backups, and read-only media (T262-REL).** Branch manifests
  record vector `space` and reject merges across mismatches. Backups and branch
  metadata fsync files and parent directories. Shared readers can open on
  read-only media without a writable lock sidecar instead of failing with a raw
  permission error.

- **HTTP collection isolation (T264-EXT).** `/v1/collections/{name}/...`
  record, search, batch, transaction, delete, and stats routes now operate on
  that collection's key namespace, so multi-table databases cannot leak rows
  across collections. `/srv` validates arguments and results as strict bounded
  JSON, including finite numbers, cycles, and depth limits.

- **Cross-runtime hardening (T263-BRIDGE).** Node shard and remote readers
  reject traversal, absolute paths, symlinks, bad hashes, and spec/lane/space
  mismatches. Rust caps manifest inflation at 256 MiB, checks section lengths
  before integer casts, and validates `packed-e8` manifests.

- **The Vant sidecar's test suite now runs in the main suite.** `testpaths`
  contains the sidecar directory, and wire-contract tests pin routes, role sets,
  and both README tables.

## [0.3.1] - 2026-12-20

### Fixed

- **The Vant sidecar's test suite never ran.** `[tool.pytest.ini_options]`
  pinned `testpaths = ["tests"]`, so `python -m pytest -q` collected nothing
  under `integrations/vant/srv/mycelium-sidecar/` and 29 tests over the wire
  contract, token roles, WAL replay, lock loss, and backup - the whole server
  the connector talks to - sat idle. The sidecar directory is a testpath now, so
  every job that runs pytest runs them (8 seconds).
- **The wire contract could drift from the server in three directions and
  nothing noticed.** Four tests pin it: every declared route has a dispatch
  branch, every dispatched route is in a role set, the sidecar README's table is
  exactly the route sets, and the shipped `integrations/vant/README.md` table is
  that same contract. A route declared with no branch, dispatched with no role,
  or documented with no route fails by name.
- **The shipped Vant README's contract table was missing four routes** the
  server serves and the sidecar README documents: `/get`, `/get-many`, `/scan`,
  and `/count`.

- **The npm tarball ships `integrations/vant/README.md` again.** `files` is an
  allowlist and it named `integrations/vant/lib/`, the bin, and the nested
  `package.json` but not the README, so the next cut would have dropped a file
  the published 0.3.0 carries. Found by `coreforge verify-release --npm
  --version 0.3.0`, whose set comparison reads `extra:
  ["integrations/vant/README.md"]`; with the entry back the served set and the
  packed set agree again (16 files).
- **SQL dialect edge and hardening pass (T233).** MySQL comparisons now use a
  case- and accent-insensitive PAD SPACE collation across equality, `IN`,
  `BETWEEN`, joins, grouping, `DISTINCT`, set operations, `min`/`max`, and
  ordering; `LIKE` folds case and accents while keeping trailing spaces
  significant. `CAST(... AS SIGNED|UNSIGNED)` is accepted, MySQL
  string-to-integer casts truncate like the server, and PostgreSQL
  string-to-integer casts reject non-integer text. `substr` matches each
  engine's zero/negative offset and negative-length rules; `round` handles
  large values and SQLite negative precision; `power` overflow and non-finite
  `ceil`/`floor` no longer leak Python exceptions. PostgreSQL now rejects
  numeric truth values and boolean/number comparisons. `LIKE` patterns without
  `_` or escapes take a string-search fast path, and scans stop reading vector
  payloads when no expression references the vector column. On the 50k-row d8
  probe, `LIKE 'name1%'` fell from about 324 ms to 255 ms and ordered top-10
  from about 233 ms to 181 ms. Receipt: `labs/data/sql_bench_t233.json`;
  report: `labs/reports/T233_SQL_EDGE_PERF.md`. Tests:
  `tests/test_sql_scalar_functions.py`, `tests/test_sql_dialects.py`.
- **Site CSS ownership.** `web/src/styles.css` is shell-owned, and the tree had
  grown two site blocks inside it - the geometry viewers and the field row -
  plus a hand-applied copy of coreforge 1.9.0's `.btn` font fix. The cost was
  structural, not cosmetic: every `coreforge update` reported `conflicts:
  web/src/styles.css`, and no shell CSS fix could ever land, because the tree's
  copy differed from the shell's. The site blocks moved to `web/src/pages.css`
  (site-owned, imported after the shell), where they belong; `web/src/styles.css`
  is the pinned coreforge's copy again, so updates flow. The `.btn` override
  stays in `pages.css` with a note to drop it at the 1.9.0 bump, which is where
  that fix ships. `coreforge update --check` now reports `updated:
  web/src/styles.css` (the shell file moving, as designed) and no conflicts.

### Added

- **Task key allocation and collision checks (T254-OPS).** Task keys are now
  `T###-LANE`; the lane suffix is part of the key. The main thread allocates a
  key with `python scripts/task_ids.py next --lane LANE`, which scans TASKS,
  reports, receipts, and open PR titles, bodies, and changed files. CI runs
  `python scripts/task_ids.py check`, rejecting duplicate keys, missing lanes
  from T249 onward, and artifacts without a TASKS mention. The draft collisions
  are cleaned up as `T251-PERF` (from T249), `T250-PERF`, `T252-PERF` (from
  T251), and `T253-PERF`. Report:
  `labs/reports/T254_OPS_TASK_ID_PROTOCOL.md`; receipt:
  `labs/data/task_ids_t254.json`.
- **Five-character task key nonces (T255-OPS).** New task keys are
  `T###-LANE-<nonce>`, with a five-character Crockford Base32 nonce generated
  by `scripts/task_ids.py next`. Legacy T1-T254 keys without a nonce remain
  valid. `check` rejects duplicate full keys, duplicate base keys, and new keys
  without a nonce, and the checker now accepts `--root`, `--tasks`,
  `--artifact-dir`, `--lane-required-from`, and `--nonce-required-from` for
  other repositories.
  The portable protocol is `docs/TASK_IDS.md`. Report:
  `labs/reports/T255_OPS_TASK_ID_NONCE.md`; receipt:
  `labs/data/task_ids_t255.json`.
- **Composite equi-join keys (T256-SQL).** `_equi_join_keys()` collects every
  equality pair from an `AND` tree and supports multi-column `USING`;
  `_hash_join()` and the join-side `$in` filter use the tuple. `OR` subtrees and
  extra `ON` predicates stay exact through the full condition check. On 5k x d8
  the composite `ON` join drops from 156.63 ms to 0.41 ms (382x), `USING` from
  30.82 ms to 0.42 ms (73x), and the composite count from 171.91 ms to
  17.86 ms (9.6x). Tests: `tests/test_sql_c4.py`; report:
  `labs/reports/T256_SQL_EVASZ_COMPOSITE_JOIN.md`; receipt:
  `labs/data/join_probe_t256_evasz.json`.
- **Composite fast join count (T257-SQL).** `_fast_join_count_direct()` accepts
  key-column lists and hashes tuple keys; `_fast_join_count_single()` keeps the
  scalar path. Composite `COUNT(*)` at 5k x d8 drops from 171.91 ms to 0.19 ms
  against the nested-loop baseline, and from 205.77 ms to 0.75 ms at 50k.
  Single-key controls stay flat. Tests: `tests/test_sql_c4.py`; report:
  `labs/reports/T257_SQL_TVGD4_COMPOSITE_FAST_COUNT.md`; receipt:
  `labs/data/join_count_probe_t257_tvgd4.json`.
- **Subagent task-key contract (T258-OPS).** The lane scout, break hunter, and
  Vant bridge contracts now require the full `T###-LANE-<nonce>` key from the
  launch prompt in the PR title and commit, and fail closed when the prompt has
  no key. `docs/SUBAGENTS.md` states the same rule.

- **Exact payload candidates for filtered search (T253-PERF).**
  `PayloadIndex.exact_candidate_keys()` returns the exact matching key set for
  scalar equality, `$eq`, `$ne`, `$in`, `$nin`, `$exists`, ordered scalar
  comparisons, and exact `$and`/`$or` trees. `MyceliumDB._matching_keys()` and
  `count()` use it directly; conservative plans still apply the full predicate.
  On 50k x 64D, single and batch filtered search improve 1.6-3.0x with identical
  digests. Receipt: `labs/data/filtered_search_t253.json`; report:
  `labs/reports/T253_FILTERED_SEARCH_EXACT_CANDIDATES.md`.

- **Bulk delete with a loaded payload index (T252-PERF).** `PayloadIndex.remove_many()`
  updates postings and existence entries per key and filters each affected
  ordered list once. `MyceliumKV._delete_keys()` uses it when a batch covers at
  least 1/32 of the store and compacts keys, vectors, basis, payloads, and codes
  in one pass. On 50k x 16D with the payload index loaded, scattered-half
  `delete_many` is 3.8-4.8x faster, a 10% delete is 2.7-3.4x faster, and
  `delete_where({"g": 1})` is 2.3-3.1x faster. Receipt:
  `labs/data/bulk_delete_t252.json`; report:
  `labs/reports/T252_BULK_DELETE_PAYLOAD_INDEX.md`.

- **Filtered search prefilter (T250-PERF).** `MyceliumDB.search()` and
  `search_batch()` now apply the compiled payload predicate to the conservative
  candidate set before vector ranking, then rank only matching keys with the
  requested `k`. On 50k x 64D, filtered batch search is 9-21x faster for
  equality, range, and `$or` filters with identical result digests. Receipt:
  `labs/data/filtered_search_t250.json`; report:
  `labs/reports/T250_FILTERED_SEARCH_PREFILTER.md`.
- **Batched vector-shard search and faster routing (T251-PERF).** `VectorShardedDB`
  now has `search_batch(..., batch_queries=True)`, which routes all queries in
  one pass and sends each routed shard one `nearest_batch()` call. Routing,
  k-means training, and partitioning also drop per-row Python loops. On a 50k
  x 64D clustered corpus, batched search is 1.2-3.0x faster than the per-query
  path at the same exact recall; training is 2.1-2.6x faster, `route_batch()` is
  7.5-10x faster, and `partition_records()` is 4.8-5.3x faster. Seeded spec
  hashes are unchanged. Receipt: `labs/data/vector_shard_batch_t251.json`;
  report: `labs/reports/T251_VECTOR_SHARD_BATCH.md`.
- **Filtered-right-side join-key pruning (T249-SQL).** The join-key filter is
  symmetric now. An inner join with only the right side filtered materializes
  that side first, then prunes the left side through its payload index; a left
  join prunes only its right side and a right join only its left side, so
  unmatched preserved rows stay. The fast join count does the same. On 50k rows
  at d8, a right-filtered join falls from 46.26 ms to 6.94 ms and its count
  from 28.47 ms to 5.50 ms; left-filtered controls stay flat. Primary-key and
  vector keys, CTEs, views, full joins, broad value sets, and MySQL text
  collations fall back. Report:
  `labs/reports/T249_SQL_REVERSE_JOIN_INDEX.md`.

- **Join-key payload-index pruning (T247-SQL).** A filtered inner or left join
  side now feeds its distinct join values to the other side as an `$in`
  candidate filter before materializing it, while the exact join still runs. On
  50k rows at d8, a left-filtered join falls from 67.92 ms to 7.96 ms and its
  count from 29.01 ms to 5.70 ms; right-filtered controls stay unchanged.
  Primary-key and vector keys, CTEs, views, right/full joins, broad value sets,
  and MySQL text collations fall back. Report:
  `labs/reports/T247_SQL_JOIN_KEY_INDEX.md`.

- **Join-side payload-index pushdown (T246).** SQL joins now translate the
  predicates they can push down through the payload index and read candidates
  with `db.scan(where=...)`, while the exact SQL predicate still guards every
  row. The fast join count no longer disables itself for simple equality
  filters. On 50k rows at d8, a filtered join falls from 83.71 ms to 44.76 ms
  and its count from 141.72 ms to 26.78 ms; a range matching half the table is
  unchanged. PostgreSQL, MySQL, and SQLite corpora stay green. Report:
  `labs/reports/T246_SQL_JOIN_INDEX.md`.

- **Durability failure matrix (T248).** The bounded reliability slice now
  covers snapshot and backup `fsync` `ENOSPC`, read-only media, a failed shard
  manifest commit, reader-blocks-writer lock order, and restore after a failed
  backup. A failed manifest replace keeps the previous generation and replays
  acknowledged WAL writes; the manifest remains the commit point. 23 scenarios,
  0 failures, 0 fuzz non-`ValueError` crashes. Receipt:
  `labs/data/t248_reliability.json`; report:
  `labs/reports/T248_DURABILITY.md`.

- **Local site/operations pre-pilot (T247).** `python -m
  experiments.site_pilot` builds a site database, runs searches, kills and
  restarts the writer, blocks WAN sockets for an interval, starts a read-only
  HTTP replica, and verifies backup/restore into a `mycelium-site-pilot@1`
  receipt. The 100k x 128D run reaches 255 QPS at p99 6.73 ms and survives
  8 acknowledged writes through `SIGKILL`. Report:
  `labs/reports/T247_SITE_PREPILOT.md`; the durable-host S7 gate is still open.

- **Site security boundary (T247).** `docs/SITE_SECURITY.md` records the
  threat model, authorization matrix, resource limits, artifact path rules,
  test map, and residual risks. `tests/test_site_security.py` proves `/health`
  and `/v1/metrics` never echo the bearer token.

- **Batched all-resident shard search (T245).** `ShardedDB.search_batch()`
  returns one top-k list per query. `batch_queries=True` sends the whole list to
  each shard's `nearest_batch()` once, then merges each query by
  `(distance, key)`; the default keeps the per-query path. On true SIFT 1M,
  8 compact graph shards, the batch path reaches 928 QPS vs 594 QPS per-query
  at four workers and 1.000 recall@10. `experiments/product_fanout.py
  --batch-queries` measures it. Report:
  `labs/reports/T245_SHARDEDDB_BATCH.md`.

- **MySQL multi-expression `GROUP_CONCAT` (T244).** MySQL now accepts
  `GROUP_CONCAT(expr [, expr ...])`. Each row's non-null argument values are
  concatenated with no separator, and rows are joined by `SEPARATOR` or the
  default comma. `DISTINCT` keys the whole argument tuple, and aggregate-local
  `ORDER BY`, `FILTER`, and window frames still apply. SQLite keeps its
  two-argument form where the second argument is the row separator. MySQL
  corpus and wire coverage include the multi-argument form.

- **Ordered string aggregates (T243).** PostgreSQL `string_agg`,
  MySQL `GROUP_CONCAT`, and SQLite `group_concat` accept an aggregate-local
  `ORDER BY` with `ASC`/`DESC` and multiple keys. `DISTINCT`, `FILTER`, and
  window aggregates keep working, and `NULLS FIRST`/`NULLS LAST` is accepted
  where the dialect allows it. The parser rejects nested aggregates in the
  order key. Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56. Tests:
  `tests/test_sql_string_aggregates.py`.

- **A per-route role matrix in the sidecar tests.** The old test spot-checked
  `/index` and `/reset`; the matrix walks every write route with a read token,
  every admin route with a write token, and every read route with a read token,
  so a route added later cannot ship with the wrong floor.

- **Coreforge 1.9.0 site rig (T274-OPS-CWJ1A).** The site pin moves from
  1.8.3 to exact 1.9.0 in `package.json`, `package-lock.json`, and
  `.coreforge/stamp.json`. `coreforge update`, `sync`, `publish declare`, and
  `doctor` are clean: 40 gates, 1 skipped, 0 failures. The re-rendered
  `publish.yml` carries 1.9.0's registry probes (npm E404 vs a failed query,
  PyPI/crates 30s bounds), npm `private` refusal, prerelease `next` dist-tag,
  and GitHub prerelease flag. The light-default manifest and update receipt
  are corrected, and the site-owned `.btn` font override is removed now that
  the shell ships the fix. The why/what/how shared-page seams remain unseeded;
  the current routes are unchanged. Docs: `DEPLOY.md`, `docs/PUBLISHING.md`.
- **Dialect string aggregates (T241).** MySQL and SQLite gain
  `group_concat(expr)`. MySQL accepts `GROUP_CONCAT(expr SEPARATOR 'text')`
  and SQLite accepts `group_concat(expr, 'text')`; PostgreSQL gains
  `string_agg(expr, 'text')`. All three skip null values, return null when no
  value remains, accept `DISTINCT`, and work as window aggregates. The result
  is capped at 1,000,000 characters. `ORDER BY` inside a string aggregate is
  still rejected. Corpora: PostgreSQL 88/88, MySQL 88/88, SQLite 56/56. Tests:
  `tests/test_sql_string_aggregates.py`.
- **MySQL `JSON_TABLE` (T239).** `JSON_TABLE(expr, path COLUMNS (...))` is
  available in the MySQL dialect with typed `PATH` columns, `FOR ORDINALITY`,
  `EXISTS PATH`, recursive `NESTED [PATH] ... COLUMNS`, and `NULL`/`ERROR`/
  `DEFAULT` actions for `ON EMPTY` and `ON ERROR`. JSON paths support `$`,
  `$.key`, `$[n]`, `$[*]`, and combinations such as `$.items[*]`. A
  `JSON_TABLE` joined to a table is implicitly lateral and can read left-row
  columns, including with `LEFT JOIN` null extension. PostgreSQL and SQLite
  reject `JSON_TABLE`; results are capped at 1,000,000 rows. Tests:
  `tests/test_mysql_json_table.py`; MySQL corpus 87/87, including
  `json-table-basic` and `json-table-nested`.
- **PostgreSQL table functions and LATERAL table-function joins (T238).**
  `generate_series`, `unnest`, `json[b]_array_elements[_text]`,
  `jsonb_each[_text]`, `jsonb_object_keys`, and `regexp_split_to_table` now
  work in `FROM`, including `WITH ORDINALITY` and column aliases. A table
  function can follow `LATERAL` and read left-row columns, so
  `CROSS JOIN LATERAL jsonb_array_elements_text(a.tags) AS x(value)` returns
  one row per array element. Table functions are PostgreSQL-only and are
  capped at 1,000,000 rows. Tests: `tests/test_sql_table_functions.py`.
- **SQL dialect compatibility rounds R5-R10 (T237).** `UPDATE ... FROM` and
  `DELETE ... USING`; PostgreSQL/MySQL `EXTRACT` and `DATE_PART`; JSON
  operators `->`, `->>`, `@>`, `<@`, `#>`, `#>>`, `?`, `?&`, and `?|`;
  cross-dialect string and encoding functions (`split_part`,
  `regexp_replace`, `initcap`, `translate`, `md5`, `sha1`, `sha2`, `hex`,
  `unhex`, base64 helpers, `quote`, `locate`, `field`, `elt`, `printf`,
  `format`, `unicode`, `char`, `zeroblob`, `iif`); and PostgreSQL/MySQL
  `LATERAL` derived tables evaluated per left row. Hostile input is bounded:
  4,000,000-character SQL, 1,000,000-unit string/blob results, 4,096-character
  regex patterns, 100-level JSON containment, and 256-component JSON paths.
  Tests: `tests/test_sql_update_from.py`, `tests/test_sql_extract.py`,
  `tests/test_sql_json_operators.py`, `tests/test_sql_string_functions.py`,
  `tests/test_sql_lateral.py`, `tests/test_sql_limits.py`.
- **SQL scalar and MySQL collation parity (T232).** PostgreSQL, MySQL, and
  SQLite now share the common scalar set (`abs`, `ceil`, `floor`, `round`,
  `sqrt`, `power`, `mod`, `sign`, `substr`, `trim`, `replace`, `concat`,
  `concat_ws`, `length`, `octet_length`, `lower`, `upper`, plus dialect
  functions such as `strpos`/`instr`, `greatest`/`least`, and `if`). MySQL
  string comparison, grouping, `DISTINCT`, set operations, joins, and ordering
  use a case-insensitive collation; NULLs sort first ascending and last
  descending; `NULLS FIRST`/`NULLS LAST` is rejected. MySQL `AVG` over exact
  integer inputs rounds to four decimals like `DECIMAL`, while approximate
  inputs stay float. MySQL text predicates fall back from the byte-ordered
  payload index to an exact adapter evaluation. Shared cross-dialect cases grow to 15/15, including a scalar
  expression case; corpora stay PostgreSQL 87/87, MySQL 85/85, SQLite 55/55.
  Tests: `tests/test_sql_scalar_functions.py`,
  `tests/test_sql_dialects.py`, `tests/test_sql_conformance.py`.
- **SQL dialect completion (T230).** `INSERT ... SELECT` now accepts CTEs, set
  operations, conflict clauses, and `RETURNING` where the dialect supports it.
  `UNION`/`UNION ALL`/`INTERSECT`/`EXCEPT` support a parenthesized right
  operand, a final `ORDER BY`/`LIMIT`/`OFFSET`, and `ALL`. `WITH RECURSIVE` runs a base
  term plus one `UNION`/`UNION ALL` recursive term with 1,000-iteration and
  100,000-row guards. Read-only views are shared by PostgreSQL, MySQL, and
  SQLite, and `information_schema.tables` reports them as `VIEW`. Corpora:
  PostgreSQL 87/87, MySQL 85/85, SQLite 55/55. Tests:
  `tests/test_sql_insert_select.py`, `tests/test_sql_set_ops.py`,
  `tests/test_sql_recursive_cte.py`.
- **Optional graph lane and batch search (T226).** `index="graph"` wraps a
  faiss HNSW graph behind the optional `mycelium-db[graph]` extra; the base
  install never imports faiss. True SIFT 10M M16 efC200 efS256: recall 0.998,
  p50 5.37 ms, p99 7.74 ms, QPS 187.17, RSS 4.01 GB, index 4.11 GB, build wall
  2,446 s. `--batch-queries` reaches p50 2.01 ms and QPS 498.52. `e8ivf`
  `nlist=1024, nprobe=80` keeps 0.990 at p50 24.62 ms, p99 34.52 ms, QPS 39.14.
  `persist_q8=False` opts out of the int8 scan cache. Report:
  `labs/reports/T226_GRAPH_BATCH.md`.
- **Graph efficiency profiles (T229).** True SIFT 10M, 8 compact shards,
  100 queries. `M=8, efConstruction=128, efSearch=256` gives recall 0.978,
  p50 3.63 ms, p99 5.01 ms, 276 QPS, batch p50 1.25 ms / 803 QPS, 3.69 GB RSS,
  3.76 GB index, and a 1,534 s build. `M=12, efConstruction=160, efSearch=256`
  gives recall 0.996, p50 4.53 ms, p99 6.24 ms, 223 QPS, batch p50 1.77 ms /
  564 QPS, 3.89 GB RSS, 3.95 GB index, and a 1,969 s build. The M=16 quality
  profile remains recall 0.998 at 5.37 ms / 187 QPS. Report:
  `labs/reports/T229_GRAPH_PROFILES.md`.
- **Independent vector-shard index probes (T233-ROUTING).** `search_vector_shards()`
  and `VectorShardedDB.search()` accept `index_nprobe`; routing `nprobe` and
  per-shard IVF probes are separate. A 32-shard true SIFT 1M receipt rejects
  vector routing as the next 10M build: `nlist=256` per 31k-vector shard caps
  recall at 0.83, and `nlist=32` with `index_nprobe=16` reaches 0.993 at
  19.73 ms p50 versus 1.000 at 3.67 ms for the graph lane.
  `experiments/vector_stream_scale.py` now loads a real HDF5 corpus, computes
  exact subset truth, and supports `--index-nprobe` and `--nprobe-sweep`.
  Report: `labs/reports/T233_VECTOR_SHARD_ROUTING.md`.
- **Bounded parallel shard fanout (T234).** `experiments/stream_scale.py` adds
  `--search-workers N`; only one group of N shards is resident at a time. On
  true SIFT 1M, 8 compact graph shards, `M=12`, four workers cut p50 from
  3.67 ms to 1.80 ms, p99 from 4.55 ms to 2.43 ms, and raise QPS from 280.73
  to 557.57 at 1.03 GB RSS. On true SIFT 10M, four workers give 0.996 recall,
  2.86 ms p50, 4.98 ms p99, and 345.1 QPS at 9.66 GB RSS; two workers give
  3.14 ms and 319.9 QPS at 5.75 GB. GC is paused during timed search, and the
  loader fails with `memory_budget` after each shard load. Batch search stays
  sequential because FAISS already parallelizes a query matrix. For search-only
  fanout, `--graph-index-only` uses `MyceliumKV.load(..., load_vectors=False)`
  and fits all eight 10M shards in 8.76 GB: 2.48 ms p50 and 388.43 QPS, or
  1.69 ms and 593.03 QPS batch. `get()` and `nearest(keys=...)` are unavailable
  in that mode. Report: `labs/reports/T234_PARALLEL_FANOUT.md`.
- **Product shard fanout (T235).** `ShardedDB` and `VectorShardedDB` accept
  `search_workers`; routed shards are searched concurrently and results keep
  the `(distance, key)` merge order. Read-only handles accept
  `load_vectors=False` for graph shards, so the product path can use the
  index-only load from T234. Parallel and sequential searches return the same
  keys, distances, and shard ids in tests.
- **Product shard fanout benchmark (T236-PERF).**
  `experiments/product_fanout.py` measures `ShardedDB.search(search_workers=N)`
  directly on a shard directory, so the fanout win is exercised outside the
  benchmark-owned loop. True SIFT 1M, 8 compact graph shards, `M=12`: 1.000
  recall, 3.70 ms p50 / 279 QPS at 1.87 GB RSS with one worker; 2.13 ms p50 /
  477 QPS with four workers. The index-only handle gives 2.14 ms p50 / 474 QPS
  at 0.95 GB RSS. True SIFT 10M, 8 compact graph shards, index-only: 0.996
  recall, 4.99 ms p50 / 205 QPS with one worker and 2.68 ms p50 / 375 QPS with
  four workers at 8.76 GB RSS. Receipts:
  `labs/data/product_fanout_sift1m_{vectors,index_only}.json` and
  `labs/data/product_fanout_sift10m_index_only.json`.
- **Bounded product shard search (T240-PERF).** `ShardedSearch`
  keeps `resident_shards` decoded shards at a time and fans a query batch to
  each group, so a 10M full-vector set no longer needs every shard resident.
  On true SIFT 10M, 8 compact graph shards, 0.996 recall: `resident_shards=4`
  gives 2.17 ms p50 / 2.92 ms p95 / 446 QPS at 9.79 GB RSS; `resident_shards=3`
  gives 2.60 ms p50 / 385 QPS at 7.85 GB; `resident_shards=2` gives 2.87 ms p50 /
  352 QPS at 5.93 GB. Index-only `resident_shards=4` uses 5.20 GB and reaches
  448 QPS. Checksums, counts, dimensions, codecs, lane
  visibility, and key routing are checked on every group load. Receipts:
  `labs/data/product_fanout_sift10m_bounded_*.json` and
  `labs/data/product_fanout_sift10m_build.json`. Report:
  `labs/reports/T240_BOUNDED_PRODUCT.md`.
- **Batched bounded product search (T242-PERF).**
  `ShardedSearch.search_batch(..., batch_queries=True)` sends the whole query
  list to each resident shard's `nearest_batch()`. True SIFT 1M, 8 compact
  graph shards, `resident_shards=4`, 4 workers: 1.000 recall, 760 QPS /
  131.5 ms batch wall at 1.08 GB RSS, 1.53x the per-query 496 QPS. True SIFT
  10M same root: 0.996 recall, 552 QPS / 181.0 ms batch wall at 9.81 GB RSS,
  1.56x the per-query 355 QPS; the T240 per-query reference was 446 QPS.
  Report: `labs/reports/T242_BATCHED_PRODUCT.md`; receipts:
  `labs/data/product_fanout_sift1m_bounded_batch.json`,
  `labs/data/product_fanout_sift10m_bounded_vectors_r4_batch.json`.
- **Chained 24-hour soak workflow (T227).** `.github/workflows/soak.yml`
  chains five explicit `soak-segment.yml` jobs for the S5 24-hour soak. Each
  segment runs `--segment-seconds 19800`, uploads `soak-state-N`, and the next
  segment downloads it and resumes. The final job uploads `soak-24h-receipt`
  and fails unless the receipt is complete with zero soak errors. Manual
  dispatch only; smoke run `49799017784` passed all five jobs with 60.098 s
  cumulative, 2,580 cycles, 246,970 operations, and zero errors. Receipt:
  `labs/data/t227_soak_smoke.json`; report:
  `labs/reports/T227_SOAK_WORKFLOW.md`. The real 24-hour run is `49800274737`.
- **Shared SQL schema migration (T220).** PostgreSQL, MySQL, and SQLite share
  `DROP INDEX [IF EXISTS] [ON table]` and `ALTER TABLE ... DROP [COLUMN]
  [IF EXISTS]`. The drop refuses the primary key, vector column, indexed
  columns, foreign-key columns, and columns referenced by a view or trigger.
  Rename table/column has corpus coverage in all three dialects. Corpora:
  PostgreSQL 84/84, MySQL 81/81, SQLite 51/51 (151 steps). Tests:
  `tests/test_sql_migration.py`; report:
  `labs/reports/T220_SCHEMA_MIGRATION.md`.
- **Expanded MySQL grammar corpus (T221).** The MySQL corpus grows from 22 to
  81 cases and 124 steps. It covers filters, aggregates/`DISTINCT`, vector
  order, joins, subqueries, CTEs, transactions/savepoints, `EXPLAIN`, JSON
  `->`/`->>`, `SHOW VARIABLES`/`COLUMNS`, `@@version_comment`, multi-row
  insert, windows, and DDL. `RETURNING`, `ILIKE`, and `ON CONFLICT` have
  explicit rejection cases. Report: `labs/reports/T221_MYSQL_CORPUS.md`.
- **PostgREST-style HTTP read slice (T222).** `HttpApiServer` serves
  `GET /rest/v1/{table}` over the configured SQL `Engine` and `Catalog`. It
  supports `select`, `eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`like`, `ilike` where
  the dialect implements it, `in.(...)`, `is.null|true|false`, `not.`,
  `order`, `limit` (max 1000), and `offset`. Errors use `{code,details,hint,message}`; a missing table is 404
  `42P01`. Writes, embedded resources, `or=`, counts, and Supabase Auth/RLS/
  Realtime/Storage remain deferred. Tests: `tests/test_postgrest.py`; docs:
  `docs/POSTGREST.md`; report: `labs/reports/T222_POSTGREST_READ.md`.
- **Cross-dialect SQL conformance (T223).** Each implemented SQL dialect has an
  explicit `sql/corpus/<dialect>/unsupported.json` manifest.
  `experiments/sql_conformance.py` validates the manifests, runs 14 shared
  cases on PostgreSQL, MySQL, and SQLite, and records scan/vector `EXPLAIN`
  snapshots. All three pass 14/14; receipt: `labs/data/sql_conformance.json`;
  tests: `tests/test_sql_conformance.py`; report:
  `labs/reports/T223_SQL_CONFORMANCE.md`.
- **Persisted int8 scan matrix (T216).** A warmed `e8ivf`/`ivf` index now
  writes `q8` and `q8_scale` with its compact snapshot. `load_state()` restores
  them and skips the float32 decode; legacy snapshots still decode. True SIFT
  10M nprobe 40: p50 unchanged at 35.35 ms, p99 45.27 ms (was 89.76), max
  46.77 ms (was 3,883.89), QPS 27.76 (was 13.38), RSS 3.39 GB (was 5.48).
  Snapshot bytes rise 25.8%. `MyceliumKV.warm_search()` and
  `stream_scale --warmup` expose the warm step. Report:
  `labs/reports/T216_Q8_CACHE.md`.
- **SIFT 10M stability rounds (T213).** Three independent query passes at
  nprobe 40 and 48 on the T212 index. nprobe 40 p50/p99 spreads were 0.40/2.81
  ms; nprobe 48 spreads were 0.18/0.72 ms. Recall was 0.990/0.992 and RSS was
  5.48 GB in every run; the cold first query was a repeatable 3.83-3.95 s.
  Report: `labs/reports/T213_STABILITY.md`; receipts:
  `labs/data/stream_sift10m_stability_*.json`.
- **SQLite table/column rename and recursive triggers (SQ22).**
  `ALTER TABLE ... RENAME TO` moves a table's storage keys to the new prefix,
  preserves rows and vectors, and updates foreign-key parents, indexes, view
  SQL, and trigger targets and bodies. `ALTER TABLE ... RENAME [COLUMN] old TO
  new` migrates payload keys, key and vector roles, composite key columns,
  indexes, foreign-key parent columns, and dependent SQL. `PRAGMA
  recursive_triggers` is a connection-local 0/1 setting: the default 0
  suppresses re-entry into an active trigger, and 1 allows recursive and
  cross-trigger re-entry. `PRAGMA legacy_alter_table` now controls whether
  rename rewrites view and trigger body references. The SQLite corpus grows to
  50 cases and 143 steps. Tests: `tests/test_sqlite_rename.py`,
  `tests/test_sqlite_recursive_triggers.py`; report:
  `labs/reports/SQ22_RENAME.md`.
- **Parallel isolated shard builds (T212).** `experiments.stream_scale` accepts
  `--workers N` with `--isolate-shards`. The parent divides `--max-rss-mb`
  across workers (3 GB each at `--workers 2 --max-rss-mb 6000`), starts two
  isolated shard processes at a time, and fails the run if a child exits
  non-zero. On the true SIFT 10M build, two workers cut the build+warm wall
  from about 1,224 s to 533 s (2.30x); query recall and latency were unchanged
  (0.990, p50 35.62 ms, p99 89.76 ms). Receipt:
  `labs/data/stream_sift10m_parallel_np40.json`; report:
  `labs/reports/T212_PARALLEL_BUILD.md`.
- **True SIFT 10M ANN probe (T211).** The streaming harness now carries a
  `sift10m` corpus: the first 10,000,000 BigANN SIFT vectors (128D), 100
  queries, and exact squared-L2 truth over the subset. Eight compact `e8ivf`
  shards at nlist 256 measured nprobe 32/40/48 recall 0.988/0.990/0.992 at
  p50 30.38/35.33/42.36 ms; the flat float32 control was 0.992 at 260.94 ms.
  nprobe 40 is the 0.99 floor and nprobe 48 matches flat recall at 6.2x lower
  p50. Peak RSS was 5.49 GB under a 6 GB guard. Report:
  `labs/reports/T211_SIFT_10M.md`; receipts:
  `labs/data/stream_sift10m_*.json`.
- **SQLite REPLACE parent actions and `legacy_alter_table` (SQ21).**
  `INSERT OR REPLACE` and `REPLACE INTO` now run the parent-side `ON DELETE`
  plan before reinserting the conflicting row. `CASCADE` deletes children,
  `SET NULL`/`SET DEFAULT` update them, `RESTRICT` fails with `23503`, and
  `NO ACTION` succeeds because the same parent key returns. Child cascade
  triggers fire; the replaced parent row does not fire a delete trigger,
  matching SQLite's default `recursive_triggers` behavior. `PRAGMA
  legacy_alter_table` is accepted as a connection-local 0/1 setting; SQ22
  adds real `ALTER TABLE ... RENAME` support and makes the setting control
  view and trigger rewrites. Tests: `tests/test_sqlite_foreign_keys.py`,
  `tests/test_sqlite_pragmas.py`; report:
  `labs/reports/SQ21_REPLACE_FK.md`.
- **SQLite composite primary and foreign keys (SQ20).** `CREATE TABLE` accepts
  `PRIMARY KEY (a, b)` and `FOREIGN KEY (a, b) REFERENCES parent(a, b)`. Rows
  use a `\x1e`-prefixed typed JSON storage key rather than a concatenated text
  key, and primary-key columns are rebuilt from the key on read. Schema version
  3 adds `key_columns`; v1 and v2 schemas load as single-key tables, so existing
  storage keys do not move. Composite `ON DELETE`/`ON UPDATE` actions,
  `SET NULL`/`SET DEFAULT`, deferred checks, `ON CONFLICT`, `rowid` display,
  and `PRAGMA table_info`/`foreign_key_list` ordinals work. Tests:
  `tests/test_sqlite_composite_keys.py`. Docs: `docs/SQL.md`, ADR-62.
- **SQLite foreign-key and ATTACH semantics (SQ17-SQ19).** SQLite now applies
  `ON UPDATE` actions when a parent primary key changes, stores literal column
  defaults so `SET DEFAULT` assigns a real value, and honors `DEFERRABLE
  INITIALLY DEFERRED` at `COMMIT` with rollback on violation. `ATTACH DATABASE`
  now accepts DML and DDL through the schema prefix, persists attached schemas,
  and rejects attached writes inside a transaction; attached views and triggers
  still fail closed. At SQ19 composite foreign keys remained a documented gap;
  SQ20 closes it. Tests:
  `tests/test_sqlite_foreign_keys.py`, `tests/test_sqlite_attach.py`. Docs:
  `labs/PRD_SQLITE_PRAGMAS.md`, `docs/SQL.md`, ADR-61.
- **Vectorized packed-codec batch paths (T204).** `PackedD4Codec`,
  `PackedE8Codec`, and `PackedResidualE8Codec` now encode and decode batches in
  chunks of 8192 instead of one vector at a time. The batch path is
  byte-identical to the scalar path, including the E8 parity tie. Compact
  `put_many` of 5,000 64D vectors drops from 2.50 s to 0.105 s (23.8x), compact
  WAL replay from 0.306 s to 0.063 s (4.9x), D4-PQ index build from 0.897 s to
  0.100 s, and E8-PQ index build from 1.408 s to 0.112 s. Receipt:
  `labs/data/t204_codec_batch.json`; report:
  `labs/reports/T204_CODEC_BATCH.md`.
- **Batched WAL frame encoding (T205).** `put_many` and `put_many_code` frames
  now build into one `bytearray`; `None` payloads use a shared prefix, and the
  internal record carries NumPy vectors and raw code bytes instead of Python
  float lists and base64 strings. The WAL format and bytes are unchanged.
  Encoding 5,000 x 64D `put_many` falls from 30.05 ms to 18.64 ms (1.61x),
  `put_many_code` from 15.00 ms to 3.47 ms (4.32x), and a plain `put_many`
  write from 92.0 ms to 40.8 ms (2.25x). Receipt:
  `labs/data/t205_wal_batch.json`; report:
  `labs/reports/T205_WAL_BATCH.md`.
- **10M native-wheel sandbox probe (T206).** A 4-core, 15.6 GB sandbox built
  10M synthetic 64D vectors in eight compact key-hash shards with the published
  `mycelium-db-native==0.3.0` wheel. Build wall was 420.6 s, the snapshot was
  960.5 MB (96.05 B/vector), and search peaked at 2.3 GB RSS. Recall@10 was
  0.9930 at p50 506.03 ms; `--resume` skipped all eight shards and preserved
  the build times. This is a synthetic sandbox probe, not the SIFT 10M gate.
  Receipts: `labs/data/stream_10m_sandbox.json` and
  `labs/data/stream_10m_sandbox_resume.json`; report:
  `labs/reports/T206_NATIVE_10M_SANDBOX.md`.
- **Real 9.99M corpus ANN probe (T209).** `stream_scale --corpus deep10m`
  adds the `deep-image-96-angular` corpus (9,990,000 x 96, real image
  embeddings; normalized vectors, so L2 order matches cosine). Eight compact
  shards, `e8ivf` `nlist=256`, 100 queries: nprobe 8/16/32/64/128 measured
  recall 0.944/0.976/0.992/0.994/0.994 at p50 10.97/16.61/27.12/47.50/86.91 ms.
  The flat float32 control measured 0.995 at p50 227.46 ms, so nprobe 32 is
  8.4x faster at p50 for a 0.003 recall loss. Build peaked at 4.23 GB under a
  6 GB guard. Report: `labs/reports/T209_REAL_10M.md`.
- **SQL dialect completion (C8).** PostgreSQL adds `INSERT ... ON CONFLICT`,
  `ILIKE`, `SELECT DISTINCT ON`, JSON1 operators, window functions, aggregate
  `FILTER`, `CREATE TABLE`, `DROP TABLE`, `CREATE INDEX ... USING mycelium`,
  `ALTER TABLE ADD COLUMN`, and `TRUNCATE`. MySQL adds
  `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, `INSERT IGNORE`, `AUTO_INCREMENT`,
  DDL, JSON1 operators, and window functions. SQLite adds JSON1 `->`/`->>`,
  `WITHOUT ROWID`, `AUTOINCREMENT`, window functions, savepoints,
  `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, and the documented `PRAGMA`
  surface. DDL is shared, schema-persisted, and rejected inside a transaction.
  The committed corpora pass PostgreSQL 83/83, MySQL 21/21, and SQLite 48/48;
  the SQLite plan reports 0 planned, 12 implemented, and 5 non-goal features.
  Tests: `tests/test_sql_completion.py`, `tests/test_sqlite_pragmas.py`. Docs:
  `docs/SQL.md`, `labs/PRD_COMPATIBILITY.md`, `labs/PRD_SQLITE.md`.
- **SQLite joins the active dialect pipeline (SQ7).** PostgreSQL, MySQL, and
  SQLite now run as one compatibility pipeline in CI. D1 batches execute in one
  transaction and roll back every statement on failure; DDL remains
  single-statement. SQ8-SQ12 followed: views, triggers, `sql.embedded`,
  `ATTACH DATABASE` over Mycelium snapshots, and durable documented `PRAGMA`
  setters. The D1 receipt is 11/11. ADR-60 records the plan change.
- **SQLite views (SQ8).** `CREATE VIEW [IF NOT EXISTS]` and `DROP VIEW [IF
  EXISTS]` are read-only SQLite DDL. Views support optional column aliases,
  nested views, `sqlite_master` rows, durable storage in the schema sidecar,
  and fail closed on cycles. D1 accepts view DDL as a single statement and
  rejects it in a batch. Tests: `tests/test_sqlite_views.py`.
- **SQLite triggers (SQ9).** `CREATE TRIGGER [IF NOT EXISTS]` and `DROP
  TRIGGER [IF EXISTS]` add single-statement `BEFORE`/`AFTER` triggers for
  `INSERT`, `UPDATE`, and `DELETE`. Triggers support `WHEN`, `NEW`/`OLD` row
  references, `sqlite_master` rows, durable schema storage, and self-recursion
  suppression. D1 accepts trigger DDL as a single statement and rejects it in a
  batch. Tests: `tests/test_sqlite_triggers.py`.
- **In-process SQLite connector (SQ10).** `sql.embedded` opens a `MyceliumDB`,
  builds the shared `Catalog` and `Engine`, and exposes `execute`, `query`,
  `begin`, `commit`, `rollback`, and `transaction()` with no HTTP server. It
  keeps the one-writer lock, read-only mode, schema, views, triggers, and
  transactions; `sqlite` aliases `sql.embedded`, while `d1` remains the HTTP
  surface. It does not read or write a SQLite file. Tests:
  `tests/test_sql_embedded.py`.
- **SQLite `ATTACH DATABASE` (SQ11).** `ATTACH DATABASE '<path>' AS <schema>`
  opens another Mycelium snapshot and `DETACH DATABASE` closes it. SQ11 shipped
  read-only attached schemas; SQ17-SQ19 adds DML and DDL through the schema
  prefix. Schema-qualified `SELECT`, joins, `sqlite_master`, `PRAGMA
  table_info`, and `PRAGMA database_list` work across the main and attached
  snapshots. `.sqlite`/`.sqlite3` paths, the primary path, reserved or duplicate
  schema names, missing or invalid snapshots, and `ATTACH` inside a transaction
  fail closed; attached views and triggers still fail closed. D1 and the
  stateless HTTP query endpoint reject `ATTACH`. The SQLite corpus grew to 47
  cases and 119 steps at SQ11. Tests: `tests/test_sqlite_attach.py`,
  `tests/test_sqlite_http.py`, `tests/test_http_api.py`. Report:
  `labs/reports/SQ11_ATTACH_DATABASE.md`.
- **SQLite `PRAGMA` setters (SQ12).** `PRAGMA user_version`,
  `application_id`, `journal_mode`, `synchronous`, and `foreign_keys` accept
  write-side assignments. `user_version`, `application_id`, and `journal_mode`
  persist in `<database>.pragma.json` across a reopen; `synchronous` and
  `foreign_keys` stay connection-local, matching SQLite. Values are validated;
  setters return the new `journal_mode` row and reject read-only stores,
  transactions, and attached schemas. The SQLite corpus grows to 48 cases and
  129 steps. Tests: `tests/test_sqlite_pragmas.py`, `tests/test_sqlite_http.py`,
  `tests/test_http_api.py`, `tests/test_sql_embedded.py`. Report:
  `labs/reports/SQ12_PRAGMA_SETTERS.md`.
- **Functional SQLite `PRAGMA` behavior and foreign keys (SQ13-SQ16).**
  `synchronous` maps to `store.fsync`: `OFF` requires
  `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`, and `NORMAL` is conservative because
  Mycelium has one durability switch. `journal_mode=wal` keeps the WAL;
  `delete`/`memory`/`off` flush and remove it; `truncate`/`persist` leave a
  zero-byte marker; and non-`wal` modes use snapshot-on-write. `foreign_keys`
  parses `REFERENCES`/`FOREIGN KEY`, enforces single-column
  `NO ACTION`/`RESTRICT`/`CASCADE`/`SET NULL`/`SET DEFAULT` actions, and
  exposes `foreign_key_list`/`foreign_key_check`. Schema v2 stores multiple
  tables with per-table key prefixes and allows vectorless parent tables.
  Report: `labs/reports/SQ13_PRAGMA_SEMANTICS.md`; ADR-61.
- **Engine adapters, connectors, and `/srv` (AC1-AC11).** Adapters and
  connectors are engine-level peers of `/srv`, not SQL submodules.
  `mycelium_ext/adapters/` owns the generic `Adapter` registry and the SQL
  family under `adapters/sql/` (PostgreSQL, MySQL, SQLite, with SQLite
  affinity). `mycelium_ext/connectors/` owns `Connector`, `Principal`,
  `Binding`, `Session`, and `ConnectorSpec`; `connectors/sql/` owns pgwire,
  mysql_wire, D1, and embedded, while `connectors/http_api.py` is
  adapter-agnostic.
  Canonical ids are namespaced (`sql.postgres`, `sql.pgwire`, `http.api`) with
  short aliases. D1 handlers moved out of `http_api.py`.
  `mycelium_ext/srv/` adds a closed typed EFI registry,
  the Python sidecar serves `/call`, the Vant connector adds `callAsync()`, and
  `srv/julia/` is an optional `l2_topk` spike. AC11 retires `mycelium/sql/`:
  the SQL grammar, planner, catalog, executor, types, and dialect table move to
  `mycelium_ext/adapters/sql/`; the wire servers and runner move to
  `mycelium_ext/connectors/sql/`. The matrix receipt is
  `labs/data/connector_matrix.json`.
- **Extension specs, schemas, and gates (AC12).** Adapter, connector, and
  `/srv` manifests now validate namespaced ids, family prefixes, versions,
  JSON-safe metadata, capability flags, ports, bindings, and typed srv
  arguments and results at construction or registration. Committed JSON
  schemas live in `schemas/`; `scripts/check_extensions.py` gates every built-in
  manifest in CI. Guides: `docs/EXTENSIONS.md`, `docs/ADAPTERS.md`,
  `docs/CONNECTORS.md`, and `docs/SRV.md`. Tests:
  `tests/test_extension_contracts.py`.
- **SQL transactions and savepoints (T178).** pgwire connections now fork a
  connection-local engine, so `BEGIN`/`START TRANSACTION`, `COMMIT`,
  `ROLLBACK`, `SAVEPOINT`, `RELEASE`, and `ROLLBACK TO SAVEPOINT` stage writes
  and commit one WAL frame. Errors abort the block, `ROLLBACK TO SAVEPOINT`
  recovers, and the HTTP query endpoint rejects transaction statements because
  it is stateless. Report: `labs/reports/T178_SQL_TRANSACTIONS.md`.
- **PostgreSQL dialect corpus and real-client certification (T179).** The
  committed 36-case corpus in `sql/corpus/postgres/corpus.json` covers filters,
  vector order, aggregates, writes, transactions, savepoints, `EXPLAIN`, and
  expected SQLSTATE failures. `python -m experiments.sql_corpus` writes
  `labs/data/sql_corpus_receipt.json`; `pg8000` joins the dev extra and a
  real-driver test connects over pgwire. A direct-engine transaction now aborts
  on any statement error. Report: `labs/reports/T179_SQL_CORPUS.md`.
- **SQL joins, subqueries, and CTEs (T180).** The SQL read slice now supports
  inner/left/right/full/cross/self and `USING` joins, derived tables,
  non-recursive `WITH` CTEs with column aliases, and scalar, correlated, `IN`,
  and `EXISTS` subqueries. `alias.*`, qualified columns, ambiguity errors, and
  `EXPLAIN` nested-loop plans are covered. Read-only catalog tables can join
  across collections; writes stay on the primary collection. The committed
  corpus grows to 59 cases with a `tenants` table. Nested-loop joins are capped
  at 1,000,000 estimated pairs. Report: `labs/reports/T180_SQL_JOINS.md`.
- **PostgreSQL `pg_catalog` compatibility views (T181).** `pg_namespace`,
  `pg_class`, `pg_attribute`, `pg_type`, and `pg_tables` now describe the local
  catalog with stable public/table OIDs, and `pg_table_is_visible`,
  `pg_get_userbyid`, `format_type`, `has_table_privilege`, and
  `current_schemas` are supported. The committed corpus grows to 67 cases.
  Report: `labs/reports/T181_SQL_CATALOG.md`.
- **PostgreSQL index and constraint catalogs (T182).** Every table now exposes
  its implicit `<table>_pkey` primary-key index through `pg_index`,
  `pg_constraint`, and `pg_indexes`. `pg_class` lists the index relation
  (`relkind = 'i'`, btree access method `403`) and `pg_attribute` lists its key
  attribute; `pg_tables.hasindexes` and `pg_class.relhasindex` are true. The
  committed corpus grows to 71 cases. Report:
  `labs/reports/T182_SQL_INDEX_CATALOG.md`.
- **PostgreSQL `RETURNING` (T183).** `INSERT`, `UPDATE`, and `DELETE` accept
  `RETURNING`, including `*`, `table.*`, expressions, and aliases. The result
  carries the write tag and returned rows; an empty match keeps the columns with
  no rows. Returning expressions and duplicate keys are validated before writes.
  pgwire and HTTP expose the returned columns. The committed corpus grows to 75
  cases. Report: `labs/reports/T183_SQL_RETURNING.md`.
- **MySQL grammar adapter (T184).** `mycelium_ext/adapters/sql/dialect.py`
  selects `postgres` or `mysql` grammar over the same engine. MySQL adds
  backtick or ANSI identifiers, `?` parameters, `#` comments, backslash string
  escapes, `LIMIT offset, count`, `SHOW TABLES`, and
  `CONCAT`/`IFNULL`/`NULLIF`. `Engine(dialect=...)`,
  `python -m mycelium_ext.connectors.sql --dialect`,
  `serve-http --sql-dialect`, and the read-only replica cluster thread it. This
  entry is grammar compatibility; the MySQL protocol door follows in T186. A
  15-case corpus at `sql/corpus/mysql/corpus.json` writes
  `labs/data/sql_corpus_mysql_receipt.json`. Report:
  `labs/reports/T184_SQL_DIALECTS.md`.
- **Dialect capability contract (T185).** `Dialect` now carries `returning`, a
  function allowlist, and SQLSTATE-to-engine error mapping. MySQL rejects
  `RETURNING` and PostgreSQL-only functions; PostgreSQL rejects MySQL-only
  functions. `VERSION()` is dialect-aware, and `SET NAMES`,
  `SET CHARACTER SET`, and `SET SESSION|GLOBAL` startup probes are accepted.
- **MySQL wire first slice (T186).** `python -m mycelium.connectors.sql --wire mysql`
  serves MySQL protocol 4.1 with handshake v10, `mysql_native_password` trust
  auth, `COM_QUERY` text result sets, OK/ERR/EOF packets, `COM_PING`,
  `COM_INIT_DB`, multi-statement status flags, and SQLSTATE-to-MySQL error
  numbers. PyMySQL certifies the door, and
  `python -m experiments.mysql_wire_receipt` writes a 9/9 receipt. Report:
  `labs/reports/T186_MYSQL_WIRE.md`.
- **MySQL wire hardening (T187).** `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`,
  `COM_STMT_CLOSE`, and `COM_STMT_RESET` support typed integer, float,
  decimal, string, blob, bit, and null parameters and binary result rows.
  `COM_FIELD_LIST`, `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS`,
  `SHOW WARNINGS|ERRORS`, `@@variable`, and `information_schema.schemata` are
  live. MySQL Connector/Python certifies prepared statements with a 6/6
  receipt. TLS terminates at a trusted proxy; the door does not advertise
  `CLIENT_SSL`. Compression, cursors, long data, and full catalog parity remain
  out of scope. Report: `labs/reports/T187_MYSQL_HARDENING.md`; ADR-58.
- **SQLite/D1 corpus (SQ0).** `sql/corpus/sqlite/corpus.json` collects 21
  executable cases and 29 steps for the SQLite dialect: reads, parameters,
  aggregates, joins, CTEs, subqueries, writes, `ON CONFLICT` upsert/do-nothing,
  and `INSERT OR REPLACE`. `planned.json` lists 14 features by gate;
  `unsupported.json` lists 15 features (8 never, 7 later).
  `python -m experiments.sqlite_corpus` writes the plan receipt. Report:
  `labs/reports/SQ0_SQLITE_CORPUS.md`.
- **SQLite L0 SELECT dialect (SQ1).** The `sqlite` dialect is registered and the
  21-case SQLite corpus passes 21/21. It adds `?` parameters, `LIMIT offset,
  count`, ASCII case-insensitive `LIKE`, `CASE`, `typeof`, `sqlite_version`,
  `ifnull`, `INSERT OR REPLACE`/`IGNORE`, `ON CONFLICT DO NOTHING|UPDATE` with
  `excluded.*`, and `RETURNING`. The SQLite-only upsert forms are rejected by
  PostgreSQL and MySQL. No DDL, `sqlite_master`, `rowid`, `PRAGMA`, D1 HTTP, or
  `.sqlite` file format yet. Receipts:
  `labs/data/sql_corpus_sqlite_receipt.json`,
  `labs/data/sqlite_corpus_plan.json`. Report:
  `labs/reports/SQ1_SQLITE_SELECT.md`.
- **SQLite DDL (SQ2).** SQLite accepts `CREATE TABLE [IF NOT EXISTS]` with a
  `TEXT PRIMARY KEY` and one `BLOB` vector column, plus `DROP TABLE
  [IF EXISTS]`. Declared `NOT NULL` is enforced, `CREATE TABLE` adopts an
  inferred primary-collection schema, and the declared schema persists in
  `<database>.schema.json` so an empty table survives a reopen. DDL is rejected
  by PostgreSQL/MySQL and inside a transaction. The SQLite corpus grows to 26
  cases and 46 steps and passes 26/26. Report:
  `labs/reports/SQ2_SQLITE_DDL.md`.
- **SQLite catalog and connection state (SQ3).** SQLite accepts
  `sqlite_master` / `sqlite_schema`, maps `rowid` to the primary key, and adds
  `last_insert_rowid()`, `changes()`, and `PRAGMA table_info`, `index_list`,
  and `database_list`. The corpus grows to 33 cases and 78 steps and passes
  33/33. `SELECT *` does not expose `rowid`, and unknown `PRAGMA` names fail
  closed. Report: `labs/reports/SQ3_SQLITE_CATALOG.md`.
- **SQLite D1 HTTP endpoints (SQ4).** `serve-http` now exposes D1-style
  `POST /query` and `POST /execute` (plus `/d1/...` and `/v1/d1/...` aliases)
  over the shared SQLite engine. Responses use the D1
  `{success, errors, messages, result}` envelope with column-keyed `results`
  and `meta.changes`, `last_row_id`, `changed_db`, `rows_read`, `rows_written`,
  `size_after`, and timings. Writes require write scope; transactions, `SHOW`,
  `SET`, `DISCARD`, and `EXPLAIN` are rejected. Receipt:
  `labs/data/sqlite_http_receipt.json` (7/7 in SQ4; 8/8 after SQ5). Report:
  `labs/reports/SQ4_SQLITE_HTTP.md`.
- **SQLite dynamic affinity and remaining features (SQ5).**
  `mycelium_ext/adapters/sql/sqlite/affinity.py` applies INTEGER, REAL, TEXT,
  BLOB, and NUMERIC affinity; non-numeric text stays text, and INTEGER/NUMERIC
  collapse only
  lossless reals. Declared types such as `VARCHAR(255)` survive reopen in
  `<database>.schema.json` and appear in `PRAGMA table_info`. SQLite
  comparisons apply column affinity and storage-class order; ordered range
  predicates fall back to an exact scan instead of a numeric payload-index
  pushdown. `EXPLAIN QUERY PLAN` returns `id`, `parent`, `notused`, and
  `detail`. D1 `/query` and `/execute` accept sequential batches of up to 100
  statements with no atomicity claim. The SQLite corpus grows to 36 cases and
  92 steps, the planned list is empty, and the D1 receipt passes 8/8.
  PostgreSQL and MySQL keep strict coercion. Report:
  `labs/reports/SQ5_SQLITE_AFFINITY.md`.
- **Service thread budget and index tuning (T166).** `serve-http` accepts
  `--native-threads`, `--nprobe`, and `--candidates`; `mycelium init` accepts
  `--nlist` and `--nprobe`. On 1M SIFT E8-IVF at concurrency 4, one native
  thread per request and `nprobe=12, candidates=150` measured recall 0.9695,
  p99 13.42 ms, and 504 QPS. Report:
  `labs/reports/T166_SERVICE_THREADS.md`.
- **Search plan calibration (T171).** `experiments/search_perf.py` sweeps
  fixed and adaptive E8-IVF probe/candidate plans against exact top-10 truth
  and writes a `mycelium-search-perf@1` receipt. `SearchCalibration` selects
  the lowest-p99 measured fixed plan for a recall and p99 request, and
  `MyceliumDB.search_with_budget(calibration=...)` reports the measured recall
  instead of `None`. The default lane and default `nprobe`/`candidates` are
  unchanged. Report: `labs/reports/T171_SEARCH_PERF.md`; receipts:
  `labs/data/search_perf.json`, `labs/data/search_perf_digits.json`.
- **Calibration-backed CLI and HTTP search (T172).** `mycelium search
  --calibration` applies a measured `mycelium-search-perf@1` plan to a budget,
  and `mycelium serve-http --calibration` loads one receipt for budgeted HTTP
  searches. The server validates the receipt against the open index and
  dimension at startup, `/health` reports its identity, and an unbudgeted
  calibration selects the lowest-latency measured fixed plan. Report:
  `labs/reports/T172_CALIBRATION_SURFACE.md`.
- **Pure-Python top-k fast path (T173).** The no-native `l2.nearest()` fallback
  uses `argpartition` plus distance/index ordering when `k` is smaller than the
  row count, and a stable argsort otherwise. It keeps native tie order and
  measured 3-4x faster on a 100k x 64 top-10 fallback benchmark. Report:
  `labs/reports/T173_TOPK_FALLBACK.md`.

### Changed

- **Shared SQL executor performance and join resolution (T231).** Key order is
  cached until the next write, scan rows are materialized from payloads, and
  join sides skip vector copies. Hash-bucket join counts, fast count/group/join
  aggregate paths, and simple equality pushdown avoid generic row evaluation.
  Qualified columns (`t.id`, `d.tenant`) resolve across joins, duplicate bare
  columns raise `42702`, and CTE joins use the same resolution. Corpora:
  PostgreSQL 87/87, MySQL 85/85, SQLite 55/55. Shared cases: 13/13 on live
  PostgreSQL 17.12, MariaDB 11.8.9, and SQLite. On 50k rows at d8, a
  25M-match join is ~182 ms and its count ~194 ms; aggregate is ~60 ms.
- **T42/T52 maintainer decision (T225).** T224 opened roster collection at
  issue #119; T225 superseded it because no four distinct real voters exist.
  `labs/data/lane_vote_packet.json` is `status=decided`, `binding=true` for
  `decision.authority=maintainer`, `community_vote=false`, `quorum_met=false`,
  and `default_changed=false`. The decision keeps `e8.v1.d64.b8.q6.r5` (6+5).
  `record_maintainer_decision()` and `lane_vote_collect maintainer-decide`
  refuse to override recorded ballots; the community snapshot carries the
  decision record. Issue #119 remains the future four-seat path. Report:
  `labs/reports/T225_MAINTAINER_DECISION.md`.
- **Exact flat search keeps float32 rows (T207).** `FlatIndex.add()` no longer
  casts float32 rows to float64. A compact float32 store used to decode to
  float32 and then build a second float64 matrix for exact search, doubling the
  matrix and selecting the slower native f64 scan. Float32 and float64 input
  now keep their dtype; integer and other non-float input still becomes
  float64. On 2M x 64 synthetic rows, 50 queries, top-10, p50 falls from
  100.360 ms to 39.229 ms (2.558x), the matrix halves from 1,024,000,000 B to
  512,000,000 B, and the top-k ids agree. A 10M synthetic rerun of the T206
  harness measured p50 192.77 ms (was 506.03 ms), p99 304.52 ms (was 631.79 ms),
  3.94 QPS (was 1.74), and 1,842 MB search RSS (was 2,305 MB) at the same
  0.9930 recall. Receipts: `labs/data/t207_flat_dtype.json`,
  `labs/data/stream_10m_flat_f32.json`; report:
  `labs/reports/T207_FLAT_F32.md`.
- **Separate the core and extension packages (AC13).** `mycelium/` is now the
  core DB, store, codec, and engine package. `mycelium_ext/` owns `adapters/`,
  `connectors/`, `srv/`, the shared validation helpers, the JSON HTTP server,
  and the read-only replica cluster. `import mycelium` never imports
  `mycelium_ext`, and `mycelium.adapters`, `mycelium.connectors`, and
  `mycelium.srv` no longer exist. `HttpApiServer`, `HttpReplicaCluster`, and
  `ReplicaError` move to `mycelium_ext.connectors.http_api` and
  `mycelium_ext.connectors.http_replicas`; `mycelium serve-http` stays and
  imports the extension lazily. SQL is still one adapter and connector family.
- **Retire the SQL package (AC11).** `mycelium/sql/` is removed.
  `mycelium_ext/adapters/sql/` now owns `dialect.py`, `types.py`, `parser.py`,
  `planner.py`, `catalog.py`, and `executor.py`. `mycelium_ext/connectors/sql/`
  owns the pgwire and MySQL protocol servers, D1, and the SQL runner.
  `python -m mycelium_ext.connectors.sql` replaces `python -m mycelium.sql`; the
  old `mycelium/sql/affinity.py` shim is gone. Core, test, and experiment
  imports move to the new homes. SQL corpora, D1, MySQL wire, and prepared
  receipts stay green.
- **Root README links.** The top of `README.md` now links the live website,
  the docs site, and Creadev.org next to the package badges.
- **Coreforge 1.7.0 (T176).** The site rig moves from coreforge 1.5.1 to
  1.7.0, taking the 1.6.0 update lane with it. `check-lock` now keeps every
  exact pin and its lock together, and a moved pin refreshes its lock in the
  same update. The docs lane moves to freestruct 1.6.0, and the root audit pin
  moves to poststruct 1.6.0. 1.7.0 also moves the shell's own CLI reference to
  `shell-cli/`, so it no longer collides with the product `/cli/` page. The
  shell's `docs/shell-cli.md` and `docs/theme.md` are adopted under a Site rig
  docs section. Report: `labs/reports/T176_COREFORGE_170.md`.
- **Coreforge 1.5.1 (T175).** The site rig moves from coreforge 1.5.0 to
  1.5.1. The patch fixes `check-theme-parity` to read the adopter's
  `web/src/themes/active.css` instead of the shell-only `default.css`, so
  `coreforge doctor` passes on the tree the site actually carries. No template
  surface changed. `docs/cli.md` and `docs/theme.md` stay omitted because they
  document coreforge and `docs/cli.md` collides with the product `docs/CLI.md`.
  Report: `labs/reports/T175_COREFORGE_151.md`.
- **Canonical version source (T168).** `pyproject.toml` is the local version
  source for the release scripts. Static docs and site source no longer restate
  the current version; `check_docs.py` rejects version drift, including
  `v`-prefixed versions, `0.x` series, and public browser JS. Browser bench and
  lab receipts use the generated local version instead of a hardcoded `0.1.0`.
- The auto index profile for new large collections uses about one list per
  4,096 vectors, capped at 256, and probes about 9%, with a floor of four
  probes. At 1M that is `nlist=244, nprobe=23`; recall measured 0.9890.
  Existing snapshots and explicit indexes keep their stored settings.

### Fixed

- **A registry refusal is not a missing version, and a re-run lands the
  notes.** The PyPI probe read `curl -sf`'s exit status, which is non-zero
  for a 404 (a new version) and for a 403/429/5xx (the index declining to
  answer) alike, so a refusal would have published over a version that was
  already served; it reads the status code now (200 skip, 404 publish,
  anything else stops the job with the code), the same shape as the crates
  probe. The release job edits the notes on a re-run (`gh release edit`),
  because `release-notes` refuses an empty changelog section, not a wrong
  one, so a corrected section previously could not be landed without a hand
  edit.

- **SQL dialect edge cases close.** SQLite grouped selects now allow bare
  columns and read them from an arbitrary row in the group, matching SQLite
  instead of raising `42803`. PostgreSQL rejects a `LIKE` pattern that ends
  with the escape character with SQLSTATE `22025`; MySQL and SQLite still
  return false. `CAST(... AS BLOB|BYTEA)` returns bytes instead of routing
  through the vector type and raising. The MySQL Connector/Python and PyMySQL
  certification tests run against the wire server.
- **The lane is rendered again, end to end.** `publish.yml` had been hand-edited
  for properties the renderer could not express, so any `coreforge publish
  declare` would have deleted them. Two of them are now declared instead:
  `release.tagTrigger` (the lane fires on `v*` and serializes cuts per ref) and
  `release.environments` (every publisher job is bound to an environment named
  for its registry, with the dry-run leg on the unprotected `dry-run`
  environment). `coreforge publish declare` reproduces the lane byte for byte;
  the native job is the tree's own fragment.
  Dropped with the hand edit, on purpose: the npm manual-publish gate (a
  dispatch from a non-tag ref no longer has to find the version live on all four
  registries), the `check:package` step, and the `scripts/verify_release.py`
  recheck in `verify` - every publisher job already proves its own registry with
  `coreforge verify-release`, so the recheck judged the same bytes twice. The
  `environment.url` links go too: the knob emits the name, and a url is a tree
  edit that a render would overwrite.
- **The native lane's fragment is the job again.** `pypi.native.adopter.yml`
  had drifted from the `publish-pypi-native` job it renders: the job carried
  `needs: publish`, the `verify-only` gate, a dry-run `environment`, a smoke
  install, and mode guards on its publish and proof steps, and the fragment
  carried none of them - so any `coreforge publish declare` would have thrown
  the job away and produced a lane that published a wheel ahead of the npm
  job's tag==version gate and proved a registry nothing had reached. The
  fragment now reproduces the job key for key, and its proof step is declared
  `x-proof: true` so the renderer composes the dry-run guard instead of the
  file carrying it by hand. Verified by rendering the lane to a scratch file
  and diffing the job: identical except that `if:` sorts before `name:` in the
  lane's own text.
- **Release lane crates probe and version census.** `publish-crates` reads the
  crates.io index with an accepted User-Agent and stops on any HTTP status
  other than 200 or 404, so a refusal cannot be mistaken for a missing version.
  The rendered lane's version census covers all five release surfaces: root
  `pyproject.toml`, `package.json`, workspace `Cargo.toml`, the inheriting
  member, and `crates/mycelium-core/pyproject.toml`.
- **Streaming scale honors probe settings (T208).** `search_shards()` in
  `experiments/stream_scale.py` ignored `--nprobe` and `--candidates` and used
  the index defaults, so a resumed probe could report the wrong plan. It now
  forwards both values for `ivf`/`e8ivf` stores, and a wiring test covers it.
  The fixed harness measured 10M synthetic 64D Gaussian `e8ivf` at nprobe
  8/64/128/256: recall 0.353/0.880/0.975/0.993 and p50 11.77/66.21/123.33/
  185.17 ms. The nprobe 8 row is not a competitive result; Gaussian data has no
  IVF cluster structure. Report: `labs/reports/T208_10M_E8IVF_GAUSSIAN.md`.
- **WAL damage visibility and append rollback (T174).** A read-only open now
  reports a damaged WAL tail with `deferred: true` and leaves the file
  untouched, so `verify()` fails closed instead of accepting the clean prefix.
  A failed write or fsync rolls the WAL back to its previous length before the
  error returns, so an unacknowledged frame cannot replay later. Report:
  `labs/reports/T174_WAL_INTEGRITY.md`.

## [0.3.0] - 2026-12-14

### Added

- **GitHub Release object (T161).** The tag lane now extracts the dated
  `CHANGELOG.md` section with `scripts/release_notes.py`, creates or updates
  the GitHub Release, and attaches the Python, native, npm, and crates.io
  artifacts. It is idempotent, skips dry runs, and fails when the notes are
  empty, undated, or still under `[Unreleased]`.
- **Post-publish artifact verification (T162).** `scripts/verify_release.py`
  re-reads npm, PyPI, native PyPI, and crates.io and compares the served
  filenames, SHA-256 digests, npm SHA-512 integrity, and all four native
  platform wheels. The `verify` job retries for up to five minutes and reports
  each registry separately, so a missing artifact fails the release instead of
  passing on a version check alone.
- **Community audit ladder (T152/T154).** `scripts/ops/audit.py` wraps the S0
  scale and S5 soak runners with durable work directories and
  `mycelium-audit@1` host envelopes. Profiles cover a 60-second smoke, 1 h,
  6 h, and 24 h soak, plus SIFT 100k/1M; 1M and 24 h stay opt-in and never
  become `mycelium init` defaults. `solve --jobs` and `soak --solve-jobs` run
  the existing data-only `lane_worker` after the soak and report measured
  solves/hour, a day estimate, and a parallel upper bound. Docs:
  `docs/AUDIT.md`; wrappers: `scripts/ops/*.sh`.
- **Compact storage and chunked build (T141/T144).** Vector rows preserve
  `float32` instead of upcasting to `float64`, and E8 IVF codes use the
  smallest safe integer width (`int8` on SIFT1M). The 1M SIFT steady RSS drops
  from 2,628.6 MB to 1,406.1 MB, snapshot from 243 MB to 224 MB, and build peak
  from 7.8 GB to 4.6 GB. Report: `labs/reports/T141_COMPACT_STORAGE.md`.
- **Adaptive nprobe and batch search (T143).** `adaptive_nprobe` probes extra
  cells when centroid margins are close; `search_batch` and
  `POST /v1/collections/{name}/search-batch` share one warmed index. On 1M
  SIFT, adaptive 1.4 raises recall from 0.969 to 0.985 at nprobe 4/150
  candidates. Report: `labs/reports/T141_COMPACT_STORAGE.md`.
- **Fork-safe COW replicas (T142).** Four forked 1M workers share 1.33 GB PSS.
  Workers disable the native Rayon pool after fork by default; `--native-in-workers`
  opts back in only when the caller has verified it is safe.
- **Bounded 1M crash drill (T139).** `experiments/durability_drill.py` runs
  SIGKILL, WAL replay, verify, search, and a read-only reader; three 1M cycles
  pass. The 24-hour soak still needs a durable host.
- **Snapshot layout controls (T145).** `persist_index=False` drops the 1M
  snapshot from 224.0 MB to 178.5 MB (-20.3%) and rebuilds the index on open;
  `snapshot_compresslevel` accepts 0-9. Defaults are unchanged.
- **Format freeze (T140).** MYCS1/2/3/4, MYCD1/2/3, snapshot meta v1, and the
  default packed-E8/D4 descriptor digests are pinned by
  `tests/test_format_freeze.py`. No magic or header changed. Report:
  `labs/reports/T140_FORMAT_FREEZE.md`.
- **Bestiary light defaults.** The site and docs default to light mode with the
  bestiary paint scheme. Coreforge 1.5.0 carries the docs static scheme and
  scheme-list support, so the first paint needs no local shim.
- **Generated release ledger (T156).** `scripts/generate_releases.py` parses
  `CHANGELOG.md` and reads npm, PyPI, native PyPI, and crates.io into
  `web/src/data/releases.json`. `/releases` renders the ledger, and
  `npm run releases:sync`/`releases:check` keep it current. Docs:
  `docs/RELEASES.md`; tests: `tests/test_releases.py`.
- **Coreforge 1.5.0 shell update (T157).** The site moves from coreforge
  1.4.1 to 1.5.0. The generated boot rejects stale paint schemes, the docs
  layout takes the static bestiary default plus the pack's scheme list, and
  `docs/assets/site.css` is the site-owned stylesheet. The temporary
  `web/public/theme-default.js` shim is gone; the generated boot owns the
  default. The generic shell docs and pack slot are omitted because
  `docs/cli.md` collides with the product `docs/CLI.md`, `docs/theme.md`
  documents coreforge rather than mycelium, and `packs/README.md` links to a
  coreforge `MANIFEST.md` this repo does not carry.
- **Suite chrome and content cleanup (T158).** The web and docs footers credit
  Creadev.org and link `https://creadev.org`; the app launcher lists the full
  20-app suite; the docs sidebar links back to `mycelium.creadev.org`. Stale
  coreforge 1.4.1 references, test counts, and the old "MYCS4 is planned"
  codec copy are corrected.
- **Content gates (T159).** `packstruct@1.1.5` and `poststruct@1.5.0` are exact
  devDependencies. The site pack `packs/public/mycelium-content/` carries the
  footer, suite, audience, legal, install, release, sitemap, theme-boot, and
  stale-copy checks; `npm run lint:packs` lints the pack tree and
  `npm run content` runs that lint plus the tree gates. Poststruct arms the site
  pack and its prose pack through `coreforge check-shipped`, so the baked tree
  is audited for em dashes, AI cliches, filler, and code residue. The duplicate
  baked-content assertions moved out of `test_web_contract.py` and
  `test_web_marketing.py`; their source-wiring and static-host checks remain.
  The web CI job runs both lanes after the build.
- **Coreforge site cutover.** The public site now builds from `site.config.js`,
  `web/src`, and `web/public` with coreforge 1.5.0. `npm run build` renders all
  27 routes; `web/dist` is generated, ignored, and no longer committed.
- **Docs and CI lanes.** `docs-deploy.yml` builds and deploys the Jekyll docs
  through the pinned `dhaupin/freestruct` lane to
  `https://docs.creadev.org/mycelium`. `staging-ff-sync.yml` keeps `staging` a
  fast-forward mirror of `main`. The `web` CI job builds the site, runs
  `coreforge doctor`, and checks the baked document contract.
- **Shared geometry viewers.** One `Geometry4D` canvas viewer serves D4, the
  24-cell, the 600-cell, compare120, and the three duoprism variants; `Penrose`
  renders the 2D pentagrid. Geometry JSON loads on demand.
- **Legacy route redirects.** `web/public/_redirects` sends every old `.html`
  route, `/index.html`, and `/og.png` to the new clean route.

- **Native f32 IVF query path (T123).** `nearest_l2_f32` and
  `nearest_l2_subset_f32` scan probed decoded chunks without gather or upcast.
  On 1M SIFT1M E8-IVF, nprobe 8, p50 drops from 87.87 ms to 13.48 ms at recall
  0.99849 and 65.7 QPS; p99 is 23.00 ms. Report:
  `labs/reports/T123_QUERY_FAST_PATH.md`.
- **AArch64 NEON distance kernel (T125).** The native f32 scan selects a
  four-lane NEON kernel on aarch64, keeps AVX2/FMA on x86_64, and keeps the
  scalar fallback elsewhere. ARM CI builds the wheel and runs the f32 parity
  tests. Report: `labs/reports/T125_AARCH64_NEON.md`.
- **Deterministic E8 parity repair (T124).** Clipped-coordinate ties now
  resolve to the lower index in Python, native, and Node, closing the shadow
  codec mismatch. Report: `labs/reports/T123_QUERY_FAST_PATH.md`.
- **Explicit 10M corpus labels (S3F).** `experiments.stream_scale` accepts
  `--corpus sift10m`, names subset receipts `sift10m-subset`, and preflights
  HDF5 train/test/neighbors shapes before building a shard. Report:
  `labs/reports/S3F_CORPUS_LABEL.md`.
- **Cost model and scale gate (S6).** `experiments.cost_model` normalizes
  receipts to 1M vectors or queries; `experiments.scale_gate` fails on recall,
  latency, QPS, RSS, bytes, or build regressions. The `scale-gate` workflow
  checks a fixed 20k receipt. Docs: `docs/COST.md`; report:
  `labs/reports/S6_COST_MODEL.md`.
- **HTTP admission control (S4a).** `HttpApiServer(max_concurrent=N)` and
  `mycelium serve-http --max-concurrent N` cap in-flight requests; excess work
  gets `503`/`53300` with `Retry-After: 1`. `/health` reports the cap. A 100k
  synthetic slice is stable at 46 QPS with zero errors under the cap; the cap-2
  overload drill rejects 95/100 requests quickly. Docs: `docs/SERVICE.md`;
  report: `labs/reports/S4_SERVICE_SLO.md`.
- **Read-only concurrent HTTP search (S4b).** Read-only `HttpApiServer`
  instances now allow concurrent searches; writable instances keep the process
  lock. `experiments.query_slo` records a 1M SIFT1M run: concurrency 1/4/8
  gives QPS 69.02/68.93/67.78 and p99 21.15/98.13/193.48 ms with zero errors.
  The local 20 ms p99 gate still fails, and CPU contention raises p99 at higher
  concurrency. Report: `labs/reports/S4_QUERY_SLO.md`.
- **Read-only HTTP replicas, timeouts, and queue metrics (S4c).**
  `HttpReplicaCluster` and `serve-http --workers N` start N read-only processes
  over one flushed snapshot on a shared `SO_REUSEPORT` port. `--request-timeout`
  bounds socket reads and returns `408`/`57014` for a timed-out body. `/health`
  reports `worker_id` and `request_timeout`; `/v1/metrics` adds connection,
  in-flight, admission rejection, error, duration, and response-status counters.
  Replicas reject a non-empty WAL and remain POSIX-only. A local 100k slice
  reaches 402 QPS at four workers/concurrency 8 versus 102 QPS for one read-only
  server, zero errors. Docs: `docs/HTTP_API.md`, `docs/SERVICE.md`; report:
  `labs/reports/S4_REPLICAS.md`.
- **Int8 candidate scan and GIL-free concurrent search (T132).** The IVF
  candidate scan reads a per-dimension int8 decoded view and reranks the top
  candidates with exact float32 vectors. `nearest_l2_subset_i8_f32` adds an
  AVX2/FMA kernel with a scalar fallback, and native scans release the GIL.
  On 1M SIFT1M E8-IVF, nprobe 8, recall stays 0.998492 while p50/p99 fall from
  13.48/23.00 ms to 4.91/7.81 ms and QPS rises from 65.7 to 182.2. HTTP
  1M runs at c1/c4/c8, nprobe 8/2/1, reach p99 9.79/14.85/17.83 ms with
  zero errors, closing the local 20 ms p99 gate. Reports:
  `labs/reports/T132_QUERY_FAST_PATH.md`, `labs/reports/S4_QUERY_SLO.md`.
- **Native int8 quantizer (T133).** `quantize_i8_f32` builds the IVF int8
  candidate view in two Rayon passes and writes the 128 MB output directly.
  On a 1M x 128 matrix it is 0.256 s / 122 MB transient RSS versus 0.323 s /
  976 MB for NumPy, with byte-identical q8 output and scales. Report:
  `labs/reports/T133_NATIVE_QUANTIZE.md`.
- **SQL aggregates and grouping (T134).** The single-table SQL slice now
  documents and tests `count`, `sum`, `avg`, `min`, `max`, `DISTINCT`
  aggregate arguments, `GROUP BY`, and `HAVING` with select aliases;
  `version()` reports the package version. Docs: `docs/SQL.md`.
- **`SELECT DISTINCT` (T135).** Projected rows are deduplicated before
  `LIMIT`/`OFFSET`; vector ordering is rejected with `0A000`. Docs:
  `docs/SQL.md`.
- **IVF decoded-matrix release (T136).** After the q8 candidate view is built,
  the decoded float32 code matrix is dropped and rebuilt from stored codes on
  demand. Saves about 366 MiB steady RSS on the 1M x 128 database. Report:
  `labs/reports/T136_DECODED_RELEASE.md`.
- **IVF exact-vector sharing (T137).** The index reranks from the store's
  existing vector rows instead of a second exact matrix. Saves about 976 MiB
  steady RSS on the 1M x 128 database. Report:
  `labs/reports/T137_VECTOR_ROW_SHARING.md`.
- **Automatic index profile (T138).** New stores default to `index="auto"`:
  exact `flat` below 50,000 vectors, then `e8ivf` for 8-aligned dimensions or
  `ivf` for 4-aligned dimensions. The resolved index is persisted; existing
  snapshots keep their stored index. E8/D4 batch encoding cuts a 1M SIFT index
  build from about 295 s to 54.8 s. The 1M auto profile measures 0.971
  recall@10 at 3.38 ms p50 / 5.96 ms p99 direct, and 19.47 ms p99 over HTTP at
  concurrency 4 with 2.26 GiB steady RSS. Report:
  `labs/reports/T138_AUTO_PROFILE.md`.
- **Shared read-only replica snapshots (S4e).** `HttpReplicaCluster` now opens
  and warms one read-only database in the parent, then forks, so workers share
  the arrays copy-on-write. `--no-preload` keeps the per-worker load path.
  Four 100k x 64D workers use 286.4 MB total PSS preloaded versus 916.6 MB
  per-worker, a 68.8% reduction; `experiments/replica_memory.py` records the
  receipt at `labs/data/s4_replica_memory.json`.
- **Checksummed WAL frames (T126).** The WAL moves to `MYCW2` with a CRC-32 on
  every frame, so a mutated body or checksum field fails replay instead of
  silently applying damaged data. A writable reader truncates at the damaged
  frame and reports `reason: "checksum"` in the existing repair record.
  Legacy `MYCW1` logs remain readable and are rewritten as `MYCW2` on the next
  append. Docs: `docs/FORMAT.md`, `docs/DB.md`; tests: `tests/test_wal.py`; report:
  `labs/reports/T126_WAL_CHECKSUMS.md`.
- **Persisted payload index (T127).** `MyceliumDB.build_payload_index()` and
  `python -m mycelium build-payload-index` store canonical payload postings in
  the snapshot. A valid index loads on open, so the first filtered query does
  not rebuild it. A SHA-256 of the snapshot keys and payloads makes a stale
  state fall back to a lazy rebuild. `stats()["payload_index"]` reports the
  loaded index. Docs: `docs/FILTERS.md`, `docs/DB.md`; tests:
  `tests/test_payload_index.py`, `tests/test_cli.py`; report:
  `labs/reports/T127_PERSISTED_PAYLOAD_INDEX.md`.
- **Incremental payload index maintenance (T128).** A loaded payload index now
  applies per-key `add`, `replace`, and `remove` operations on puts, updates,
  deletes, batches, and WAL replay instead of being discarded. If no index is
  loaded, writes stay lazy. Ordered postings use bisect insertion and equal
  values are ordered by key, so duplicate values delete correctly. Tests:
  `tests/test_payload_index.py`, `tests/test_filter_index_receipt.py`; report:
  `labs/reports/T128_INCREMENTAL_PAYLOAD_INDEX.md`.
- **Compact payload-index state (T129).** Snapshots now store the payload
  index as a versioned `MYPI` binary columnar state with key indexes and
  canonical value encoding. Legacy JSON states remain readable; a digest
  mismatch falls back to a lazy rebuild. The 10,000-record receipt measures
  101,465 bytes versus 619,379 bytes for JSON, an 83.62% reduction. Tests:
  `tests/test_payload_index.py`; receipt:
  `labs/data/payload_index_state.json`; report:
  `labs/reports/T129_PAYLOAD_INDEX_STATE.md`.
- **Node payload-index filtering (T130).** The Node CLI builds a payload index
  for `search`, `scan`, `count`, `update-where`, and `delete-where` and ranks
  or filters only its conservative candidate set. The compiled predicate still runs before a
  result. Tests: `tests/payload_index_node.test.mjs`; report:
  `labs/reports/T130_NODE_PAYLOAD_INDEX.md`.
- **Snapshot-isolated scans (T131).** `MyceliumDB.scan_view()` captures keys,
  payloads, and optional vectors so later puts, updates, deletes, and WAL
  replay do not change multi-page results. `ScanView.page()` keeps the
  `scan` cursor rules. Tests: `tests/test_scan.py`; report:
  `labs/reports/T131_SCAN_SNAPSHOT.md`.
- **Token-scoped remote `MYCS4` access.** `SnapshotServer` and
  `python -m mycelium serve-snapshots` serve named `MYCS4` files read-only with
  `HEAD`, single-range `GET`, `ETag`/`If-Match`, `416`, and `read|write|admin`
  bearer scopes. `snapshot_acl` restricts a non-admin token to named snapshots.
  `RemoteSnapshot.open(token=...)`, `remote-info`/`remote-record`
  `--token-file`/`--token-env`, and the Node `token` option read through it.
  `python -m experiments.remote_token_receipt` records a 1.57% read in 8
  requests with `401`/`403`/`200` auth checks.
- **10M synthetic native build (S3c).** `experiments.stream_scale` adds
  `--isolate-shards` and `--resume`. With `mycelium-db-native==0.2.0`, 10M
  synthetic 128D vectors, 8 shards, `flat`: 0.994 recall@10, p50 1005 ms,
  4.6 GB peak RSS, 1.85 GB snapshot, 832.7 s of shard build time. The SIFT1M
  10M corpus and the 24-hour soak still need a durable host. Report:
  `labs/reports/S3_10M_NATIVE.md`.
- **Linux aarch64 native wheel CI.** The test and release matrices now include
  `ubuntu-24.04-arm`; a dry run uploaded four native artifacts and skipped
  every publish job. The 0.2.0 release remains Linux x86_64, macOS arm64, and
  Windows x86_64; the next release adds the aarch64 wheel. Until then, build it
  from source (`docs/NATIVE.md`). Report: `labs/reports/S3E_AARCH64_WHEEL.md`.
- **Resumable long soak.** `experiments.reliability` adds `--soak-dir`,
  `--resume`, `--checkpoint-interval`, `--segment-seconds`, and
  `--retain-cycles`. A killed segment is recorded as `unclean`, a repaired WAL
  is recorded and acknowledged, and the key space stays bounded. Runbook:
  `docs/SOAK.md`.

### Changed

- **Dependency refresh.** Dependabot bumps merged for `wrangler` 4.173.1,
  `actions/setup-node` 7.2.0, `actions/setup-python` 7.1.0,
  `actions/upload-artifact` 7.0.2, `actions/checkout` 7.0.1, and
  `actions/download-artifact` 8.0.2. Workflow action-pin comments match the
  pinned versions.
- **Documentation truth pass.** Root docs, `docs/`, `labs/`, and the site now
  agree on the 0.2.0 release status, 943 Python / 247 Node test counts (960
  Python with the native wheel), PostgreSQL-wire L1 writes, `MYCS4` import,
  coreforge-generated site paths, and the 0.3.0 next step. The engine PRD
  describes the shipped PyO3 plus JavaScript-codec architecture and records
  the browser WASM no-go. Stale 0.1.0 registry statuses and the old "Engine
  Phase 0" PRD handoff are corrected.

### Fixed

- **0.3.0 second hardening pass (T163).** `BackupStore.restore` verifies the
  snapshot SHA-256 before touching the target. Backup, branch, and lane
  readers reject symlinked directories, manifests, and branch `HEAD` files.
  Search budgets, SQL/planner coercion, CLI vectors, remote and replication
  timeouts, and the fit threshold turn float overflow into validation errors
  instead of `OverflowError`/500 responses. Canonical JSON validates object
  keys before sorting, so mixed key types raise `ValueError`. Tests cover each
  path.
- **0.3.0 dependency and input hardening (T163).** `pyo3` moves to 0.29.3
  and `numpy` to 0.29.0, removing RUSTSEC-2026-0176; the PyO3 call sites use
  `py.detach`. SQL `LIKE` now uses a wildcard matcher instead of a backtracking
  regex, so pathological patterns cannot explode. `MYCS4` canonical JSON
  rejects integers outside the finite float range. Backup and branch readers
  reject symlinked directories and snapshots. HTTP replication caps success and
  error bodies at 64 MiB. Tests cover each path.
- **0.3.0 boundary hardening (T160).** Snapshot `index_kwargs` are limited to
  the supported index parameters and must be finite, so a loaded snapshot can
  no longer override `path`, `dim`, or index mode. Remote snapshot and
  replication readers refuse a redirect that leaves the original scheme and
  authority, so bearer tokens are not forwarded to another host. Change-feed
  operations require mappings with non-empty string keys; snapshot ACL tokens
  and names are type-checked; pgwire rejects unknown format codes; and
  `prune`/`gc` reject non-integer counts. Tests cover each path.
- **Manifest and HTTP hardening (T153).** Backup, branch, and changefeed
  readers reject manifest paths that escape their directory; remote range reads
  require `http(s)` and reject a redirect that changes scheme. `POST /v1/query`
  now defaults to the 1000-row cap, and a null `max_rows` can no longer bypass
  it. Tests cover each path.

## [0.2.0] - 2026-12-12

First tagged, provenance-bearing release. It adds the SQL and HTTP surfaces,
`MYCS4` snapshots, branch/backup/transaction/replication workflows, the change
feed, a generic codec descriptor, and a fail-closed hardening pass over every
portable format.

### Added

- **Remote replication over HTTP.** `HttpReplicationTarget` drives the JSON API
  transaction endpoint, so `replicate()` can copy writes and deletes to a
  remote Mycelium server. It uses a resumable key cursor, supports dry-run and
  keep-extra, and rejects a target whose dimension, count, or fit receipt
  disagrees. CLI: `replicate --target-url`.
- **Change-feed rotation and checkpoints.** `ChangeFeed` now rotates into
  checksummed segments with an atomic manifest, keeps durable per-consumer
  checkpoints, and exposes `read_new`, `follow`, `verify`, `rebuild_manifest`,
  and `prune`. CLI: `changes --checkpoint/--follow/--verify/--prune-keep`.
- **`MYCS4` codec descriptor.** `MYCS4` manifests can carry
  `codec_descriptor` `{id, version, params, digest}`. `MYCS3` stays frozen, and
  legacy `MYCS4` files read through the string `codec`. Python and Node reject
  unknown ids, bad versions, digest mismatches, and manifest disagreement.
- **Format and API hardening.** Portable readers now raise `ValueError` for
  malformed `MYCS3`/`MYCS4`/`MYCD3` instead of leaking `zlib`, `struct`, UTF-8,
  or index errors. Manifests validate ranges, unique keys, payload lengths, and
  code width. The HTTP API rejects bad `Content-Length`, oversized bodies,
  limits above 1000, and unknown boolean query values. A negative corpus and
  seeded fuzz runner cover all three formats.
- **HTTP stats and metrics.** `GET /v1/collections/{name}/stats` returns the
  full database stats object, and `GET /v1/metrics` exposes Prometheus text
  metrics for records, dimension, read-only state, snapshot/WAL bytes, and fit
  generation.
- **Scoped HTTP API keys.** `HttpApiServer(api_keys={...})` accepts
  `read`, `write`, and `admin` scopes with constant-time token comparison.
  `serve-http --api-key TOKEN:SCOPE` is repeatable; `--token` remains admin.
- **Opt-in change feed.** `ChangeFeed` records sequence-numbered put/delete
  events for every public write path when `change_log=True` or a path is passed
  to `MyceliumDB.open`. Exclusive `after` cursors, tail, stats, custom paths,
  `MYCELIUM_CHANGE_LOG` CLI enablement, and `mycelium changes`. Docs:
  `docs/CHANGEFEED.md`.
- **HTTP atomic writes.** `POST /v1/collections/{name}/transaction` validates a
  bounded list of put/delete operations and applies it as one `write_batch`
  frame; read-only databases return `42501`.
- **Managed backup snapshots.** `BackupStore` creates named checksummed
  snapshots with manifests, lists and verifies them, restores into a new
  database, deletes, and prunes. CLI: `backup-snapshot`, `backups`,
  `backup-show`, `backup-verify`, `backup-restore`, `backup-delete`,
  `backup-prune`. The existing single-file `backup` command is unchanged.
- **Explicit transactions.** `MyceliumDB.transaction()` stages puts and
  deletes, exposes staged reads, commits one `write_batch` WAL frame, and rolls
  back on error. Context-manager support; read-only commit rejection. Docs:
  `docs/TRANSACTIONS.md`.
- **Incremental replication.** `compare()` and `replicate()` in
  `mycelium/replication.py` copy writes and deletes between local databases in
  bounded `write_batch` frames, with dry-run, keep-extra, idempotence, and
  dimension/path checks. CLI: `replicate`.
- **Branch diff and three-way merge.** `BranchStore.diff()` reports added,
  removed, and changed keys between immutable snapshots. `BranchStore.merge()`
  performs a local three-way merge with conflict detection, `left`/`right`
  resolution, and a merge branch manifest recording both parents. CLI:
  `branch-diff`, `branch-merge`.
- **JSON HTTP API.** `mycelium/http_api.py` serves `/health`, `/v1/tables`,
  `/v1/query`, collection search, record reads/writes, keyset pagination,
  optional bearer auth, CORS, read-only rejection, and one JSON error envelope.
  It reuses the SQL `Engine` and `SearchBudget`; CLI `serve-http`.
- **Vector-aware sharding.** `mycelium/vector_shard.py` adds deterministic
  k-means `VectorShardSpec` routing, `partition_records()`,
  `search_vector_shards()` with bounded `nprobe` fanout, and
  `VectorShardedDB` with a checksummed manifest, key-directory rebuild,
  misplaced-key rejection, and shard snapshots. CLI: `vector-shard-train` and
  `vector-shard-route`.
- **Adaptive lane selection.** `mycelium/lane_select.py` adds `LaneSelector`,
  `LaneChoice`, and `select_lane()`. It filters measured Pareto rows by
  dimension, bytes, recall, MSE, and kernel, then chooses by `bytes`, `recall`,
  `mse`, `balanced`, or `latency`. CLI: `lane-recommend`.
- **Snapshot branches and time travel.** `mycelium/branches.py` adds
  `BranchStore`: immutable branch snapshots under `branches/<name>/`, parent
  lineage, `HEAD`, SHA-256 verification, checkout into a new database, delete,
  and retention GC. Python: `db.branch()`, `db.branch_store()`. CLI: `branch`,
  `branches`, `branch-log`, `branch-checkout`, `branch-delete`, `branch-gc`.
- **Browser/Node MYCS4 range reader.** `integrations/vant/lib/mycelium-range.js`
  adds `HttpRangeSource` and `RemoteMycs4` using `fetch`, `Uint8Array`, and
  `DataView`. It fetches the header, directory, manifest, and one record's
  ranges, reports request/byte stats, sends `If-Match`, and fails closed on
  ignored ranges or ETag changes. The test server includes the CORS headers a
  browser needs.
- **SQL planner v1 and `EXPLAIN`.** `mycelium/adapters/sql/planner.py` chooses vector search
  or scan, translates supported SQL predicates into the payload filter
  language, and records fallbacks for unsupported metrics, descending order, or
  missing limits. SQL `EXPLAIN`/`EXPLAIN ANALYZE` returns a deterministic JSON
  plan with execution and search-budget stats. `--budget` configures the
  server's `SearchBudget`.
- **HTTP/R2 range reader.** `mycelium/remote.py` adds `HttpRangeSource` and
  `RemoteSnapshot` for `MYCS4`. A reader fetches the header, directory,
  manifest, and only the index/key/payload/code ranges it needs; it reports
  request and byte counts and fails closed when a server ignores `Range` or an
  object changes mid-read. CLI: `remote-info`, `remote-record`.
- **Local lane catalog.** `LaneCatalog` stores data-only `LaneSpec` records in
  `private/` and `public/` roots, reads private first, verifies each record
  against its canonical hash, and releases a private lane by writing the public
  copy and removing the private directory. CLI: `lane-add`, `lane-list`,
  `lane-show`, `lane-release`.
- **Query budgets and explain.** `MyceliumDB.search_with_budget()` accepts
  recall, latency, byte, candidate, probe, and source budgets and returns a
  `SearchExplain` record with the lane, index, candidates, bytes, latency,
  estimated recall, whether each budget was met, and any fallback. The CLI
  gains `search --budget` and `--source`. Approximate paths report
  `estimated_recall=None` instead of inventing a number.
- **SQL L1 writes.** The PostgreSQL-wire slice now runs single-table
  `INSERT`, `UPDATE`, and `DELETE` with expressions and parameters. Values are
  coerced to the inferred column types, duplicate keys and primary-key updates
  are rejected, and the wire returns `INSERT 0 n`, `UPDATE n`, and `DELETE n`
  command tags. `python -m mycelium.connectors.sql` opens writable by default and accepts
  `--read-only`.
- **`MYCS4` section-directory snapshots.** `export_portable(format="mycs4")`
  and `mycelium export --format mycs4` write a 64-byte header, a sorted section
  directory, per-section CRC-32, a manifest content hash, and indexed key,
  payload, and code sections. Python and Node can read the full file or one
  record without loading the rest; `MYCS3` stays the default writer and remains
  readable.
- **Fit lifecycle and fit receipt.** Compact stores now expose `refit()`,
  `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, and
  `reconstruction`. `fit_policy` (`warn`, `refit`, `error`, `ignore`) is
  checked before `put`, `put_many`, and `write_batch` encode, so a policy can
  refit before clipping instead of repairing afterward. `MYCS3` and the native
  compact metadata carry the receipt; old snapshots read as generation 0.
- **Codec registry and `scalar-int8` pilot.** `mycelium/store/codec_registry.py`
  dispatches codec ids and validates the manifest contract. The per-dimension
  int8 pilot has Python and Node golden bytes, snapshot round-trip coverage, and
  a documented promotion bar in `docs/CODECS.md`. It is not a default lane.
- **Text holdout for the Hadamard transform.** The gate now includes a
  1,071-chunk LSA holdout from the repository's own prose. Text sits at the E8
  recall ceiling and shows no promotion-level gain, so Hadamard stays opt-in.
  Report: `labs/reports/T83_TEXT_TRANSFORM_GATE.md`.
- **Read-only PostgreSQL-wire SQL slice.** `mycelium/sql/` provides a catalog,
  parser, executor, and pgwire v3 server for `SELECT`, payload predicates,
  vector `<->` ordering, `LIMIT/OFFSET`, and `information_schema`. Trust auth
  only; no TLS, writes, joins, aggregates, or transactions. `docs/SQL.md`.

### Changed

- **Release runbook.** `DEPLOY.md` section 5 is now the canonical release
  runbook: first-publish status for npm, PyPI, and crates.io; bootstrap
  commands; the automated job matrix; Trusted Publisher environments; and the
  tag procedure. `scripts/check_published.py` checks all four public projects
  against the local version before a tag.
- **Release status refresh.** 0.1.0 is documented as an untagged bootstrap;
  0.2.0 is the first tagged, provenance-bearing release. The 0.1.0 registry
  READMEs are frozen snapshots, and the install page says so.
- **Docs truth sweep.** Lane visibility is now described consistently as a
  lane-level publication scope across the PRDs, glossary, user flows, migration,
  succession, CLI, package, and root docs. `SearchSpec` is documented as lane
  identity and validation metadata, not a shipped query planner; user-authored
  lanes default to public unless explicitly marked private. Stale test counts
  and task ranges were corrected.
- **Package names.** `mycelium-db` is live on npm, PyPI, and crates.io, so the
  Cargo package now matches the product name. The optional native wheel is
  `mycelium-db-native`; the library crate remains `mycelium_core`. Package
  metadata lists Creadev.org as author and dhaupin as maintainer/contributor.
- **Local lab dogfood.** The browser lab now states that it runs the same shared
  codec core that ships in `mycelium-db`. It is the codec path, not the full
  database; the browser benchmark arena (B1) is now the second local surface.
- **Community dogfood gate.** ADR-53 paused T42 real votes and T52 roster
  collection until C1 stored the roster, proposals, ballots, and receipts in
  MyceliumDB and exported a read-only `MYCS3` snapshot. C1 shipped that store;
  the roster and votes remain empty until collection is explicitly opened.
- **Lane visibility hardening.** Reopening a database with a different
  `lane_visibility` now raises instead of silently re-scoping and rewriting the
  source, and `ShardedDB` normalizes visibility on create, reload, and portable
  load so a non-canonical value cannot make the directory unopenable.
- **Runtime and scale PRDs.** The runtime family now includes a site/operations
  profile for on-prem, business-backend, factory-floor, and automation
  deployments, and a new `PRD_SCALE.md` defines scale tiers, external
  benchmarks, p99/QPS targets, cost metrics, and reliability gates. The product
  PRD, index, tasks, and agent docs link the new contracts. Nothing is claimed
  or built at million scale yet.
- **README and footer.** The root README now follows the product home and lane
  copy, adds measured performance receipts, and states the not-yet boundary.
  The site footer carries a © Creadev.org line, and the README links the
  sitemap for search indexing.
- **Marketing site refresh.** The generated site now opens on the product:
  compact E8/D4 codes, portable `MYCS3` snapshots, the proof table, and an
  explicit "what is real / what is not" boundary. New routes give the three
  audience lanes their own on-ramps (`hobbyist`, `developer`, `agent`), and a
  research hub keeps the geometry pages reachable. The nav, visual system,
  footer, sitemap, and OG metadata were regenerated from the same builder.
- **R0 web cutover.** Cloudflare Pages now uses `web` as the project root and
  `dist` as the output. The committed site moved to `web/dist/`; Pages Functions
  moved to `web/functions/`; `wrangler.jsonc` moved to `web/wrangler.jsonc`.
  `_routes.json` limits Functions to `/api/*`. Build, test, smoke, drift, and
  docs paths were updated in the same change.
- **Package metadata renamed.** PyPI and the repo-root npm package are both
  `mycelium-db`; the Python import name stays `mycelium`. The npm package ships
  the Node library and CLI under `integrations/vant/`, not the site or tests.
- **T36 edge KV binding.** `MYCELIUM_LANE_EDGE_KV` is the canonical Pages
  binding name for edge cooldowns and receipts; `LANE_EDGE_KV` remains a
  fallback. Pages bindings stay dashboard-managed; `wrangler.jsonc` is
  local-preview only and omits `pages_build_output_dir` so Settings -> Bindings
  remains editable. Production is bound and reports `ready`; the staging
  preview reports `degraded` because the project UI does not expose a Preview
  binding.

### Added

- **Lane-level visibility and search identity.** `LaneSpec` now composes a
  `SearchSpec` (policy, candidate budget, nprobe, rerank) with the codec and
  carries `visibility` for the whole lane. `lane_visibility` replaces
  `codec_visibility` in local snapshots, `MYCS3`, readers, DB stats, sharding,
  and the CLI (`--lane-visibility`, `export --release-lane`). Public codec-only
  hashes and lane ids stay stable; non-default search adds
  `.search-v1-<policy>-c<budget>-n<nprobe>-r<rerank>`, and private lanes add
  `.private`. Python and the Pages edge canonicalizers agree on both.
- **Scale contract and S1 runner.** `docs/BENCHMARK.md` defines the corpus,
  split, hardware, ground-truth, metric, and failure contract.
  `experiments/corpora.json` lists SIFT1M, GIST1M, 20 Newsgroups, digits, and a
  synthetic corpus; `experiments/scale_contract.py` validates every result; and
  `experiments/scale_run.py` measures exact recall, QPS, percentiles, RSS, and
  bytes on 100k synthetic and SIFT1M. The first validated results are in
  `labs/data/` and `labs/reports/T72_SCALE.md`. Flat SIFT1M measured 0.998
  recall@10 at 336.9 ms p50 on four cores; this is a baseline, not a product
  claim.
- **Vant connector maintenance surface.** The connector now exposes
  `healthAsync`, `verifyAsync`, `backupAsync`, and `flushAsync`, forwards
  `collection` through the adapter, and keeps typed refusals for synchronous
  `add`, `search`, and `delete`. `mycelium-db doctor` accepts `--collection`,
  checks the sidecar contract, and reports each collection's dim, count, and
  store state.
- **Phone npm lane.** `scripts/ship-from-download.cjs` auto-detects a nested or
  flat GitHub zip extraction, stages it inside the Termux home, installs runtime
  dependencies only, checks the package, and publishes `mycelium-db`. `scripts/check-npm-package.cjs` is
  the `prepublishOnly` gate. Tests cover refusals, token handling, staging, and
  cleanup.
- **Checkout npm bootstrap.** `scripts/npm-bootstrap.cjs` is the first-publish
  lane for a normal checkout. It runs the package gate and `npm pack --dry-run`,
  writes a temporary `${NPM_TOKEN}` userconfig, refuses an already-published
  version, publishes with public access, and verifies the version through
  `npm view`. The placeholder token is accepted only with `--dry-run`.
- **First registry uploads.** `mycelium-db@0.1.0` is live on npm, PyPI, and
  crates.io. PyPI `mycelium-db` published through OIDC; PyPI
  `mycelium-db-native` published manually with the Linux, macOS, and Windows
  abi3 wheels; crates.io `mycelium-db` published manually. The release lane now
  has an idempotent crate job that uses crates.io Trusted Publishing. The latest
  release dry run builds correctly named native wheels; older dry-run artifacts
  predate the `mycelium-db-native` rename and must not be uploaded.
- **Idempotent tag lane.** The release workflow now passes `skip-existing` to
  PyPI, checks `npm view` before publishing npm, and checks the crates.io API
  before publishing the crate, so a version already uploaded manually does not
  fail the tag run.
- **Publishing guide.** `docs/PUBLISHING.md` covers npm phone publishing, PyPI
  and crates account setup, token scopes, first uploads, and Trusted Publishers.
  `mycelium-db` is live on npm, PyPI, and crates.io; the Cargo package uses it
  too, while the library crate remains `mycelium_core`.
- **Community store (C1).** `experiments.community_store` writes 25 community
  records to MyceliumDB, exports a public `MYCS3` snapshot with a checksummed
  pointer and receipt, and generates `/community`. The browser reader fails
  closed on a stale pointer, a tampered byte, or a non-public lane. Roster and
  vote records are empty; no second database or writable edge is introduced.
- **Browser benchmark arena (B1).** `/bench` runs six fixed workloads at
  1k/10k/100k/1M rows in a Web Worker, reports p50/p95/p99, QPS, bytes per code,
  heap, and a coarse device class, and fails the 1M tier closed above a 512 MiB
  estimate. Results are labeled `field`; JSON export is local, and submit is an
  explicit copy plus normal GitHub issue form with no automatic upload. The
  committed example is `labs/data/browser_bench_example.json`.
- **Deterministic portable exports.** `export_snapshot` and `export_portable`
  accept a `created` timestamp so regenerated fixtures and community snapshots
  are byte-stable.
- **Node lane visibility parity.** The Node snapshot reader and CLI now report
  and preserve `lane_visibility`, including shard manifests, with Python parity
  fixtures.
- **E5/R5 release lane.** `scripts/check_release.py` keeps `pyproject.toml`,
  `mycelium/__init__.py`, `Cargo.toml`, and `package.json` on one version and
  rejects a tag that disagrees. `.github/workflows/release.yml` builds the
  `mycelium-db` sdist/wheel and the `mycelium-db-native` abi3 wheels on Linux,
  macOS, and Windows, then publishes both through PyPI OIDC on a `v*` tag or a
  non-dry-run dispatch. The same release publishes `mycelium-db` to npm through
  OIDC with provenance. A dry-run dispatch now builds and installs the native
  wheels on Linux, macOS, and Windows and skips every publish job. The crate
  packages with `cargo publish --dry-run` under its current name, but crates.io
  `mycelium-core` is already taken; the Cargo package is now `mycelium-db`, and
  the native wheel is `mycelium-db-native`.
  The first registry uploads were the documented manual bootstrap in
  `labs/reports/first-publish.md` and `docs/PUBLISHING.md`.
- **OSS baseline.** MIT `LICENSE`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`,
  `SECURITY.md`, `GOVERNANCE.md`, and issue/PR templates. Public package name is
  `mycelium-db` on PyPI, npm, and crates.io; Python import stays `mycelium`.
- **T44g/T44h: production receipt smoke and kill switch.**
  `npm run smoke:edge:prod` checks the live Pages receipt store (readiness,
  write, idempotency, readback, 404). `npm run drill:edge:kill` verifies the
  `LANE_GRID_ENABLED` disabled and restored states.
- **T73: sharded bounded counts.** `ShardedDB.count` applies the same bounds
  and filters across local shards; Node counts portable shard directories.
- **T72: bounded counts.** `count` accepts `prefix`, exclusive `after`, and
  exclusive `before` bounds and composes them with payload filters.
- **T71: key-range payload updates.** `update_range` replaces or merges
  payloads for `[start, end)` while preserving vectors.
- **T70: key-range reads and deletes.** `scan(before=...)` adds an exclusive
  upper bound; `delete_range` removes `[start, end)` through one WAL frame.
- **T69: explicit compaction.** `MyceliumDB.compact` and Python/Node `compact`
  flush pending WAL/delta state into the snapshot and report reclaimed bytes.
- **T68: Node snapshot creation.** The Node CLI `init` creates a new
  packed-residual-e8 `MYCS3` file, optionally seeded from a batch; Python can
  import and search the result.
- **T67: filtered payload updates.** `MyceliumDB.update_where` replaces or
  shallow-merges payloads on matching records through one `batch` WAL frame;
  Python and Node CLIs add `update-where`.
- **T66: filtered counts and deletion.** `MyceliumDB.count(where=...)` counts
  matches and `delete_where(where)` removes them through one batch-delete WAL
  frame; Python and Node CLIs add `count` and `delete-where`.
- **T65: atomic mixed write batches.** `MyceliumDB.write_batch` applies ordered
  puts and deletes through one `batch` WAL frame; Python and Node CLIs add
  `batch`.
- **T64: batch reads.** `MyceliumDB.get_many` preserves input order, duplicates,
  and misses; Python and Node CLIs add `get-many`, and Node adds `get`. See
  `docs/READS.md`; the receipt is `labs/data/get_many_receipt.json`.
- **T63: prefix deletion and clear.** `MyceliumDB.delete_prefix` and `clear`
  remove keys in key order through one batch-delete WAL frame. Python and Node
  CLIs add `delete-prefix` and `clear`. See `docs/PREFIX_DELETE.md`; the receipt
  is `labs/data/prefix_delete_receipt.json`.
- **T62: partial updates and payload merges.** `MyceliumDB.update` replaces the
  vector and/or payload or shallow-merges a payload object, with optional
  creation. The Python CLI adds `update`. See `docs/UPDATES.md`; the receipt is
  `labs/data/update_receipt.json`.
- **T61: Node write parity.** The Node `mycelium-db` CLI now writes a single
  `MYCS3` snapshot: `put` (create/replace), `put-many`, `delete`, `delete-many`,
  `compare-and-set`, and `delete-if`, each with a full durable save. E8 base
  packing now pads the final byte for dimensions whose base bit count is not
  byte-aligned. Sharded directories remain read-only. See
  `integrations/vant/README.md`.
- **T60: conditional writes and batch delete.** `compare_and_set` writes only
  when the current payload and/or vector matches, `delete_if` deletes under the
  same check, and `delete_many` removes a batch in one WAL frame. The Python CLI
  exposes `compare-and-set`, `delete-if`, and `delete-many`. See
  `docs/CONDITIONAL_WRITES.md`.
- **T59: ordered and negative payload-index candidates.** The Python payload
  index now handles `$ne`, `$nin`, and `$gt`/`$gte`/`$lt`/`$lte` on numbers and
  strings, in addition to equality, `$in`, and `$exists`. Ordered values use
  sorted per-field lists; non-indexable operands still fall back to a scan.
  Filtered search continues to rank the full candidate set before applying the
  predicate.
- **T58: keyspace scan and pagination.** `MyceliumDB.scan(...)` returns
  key-ordered `ScanPage` records with an exclusive `after` cursor, prefix and
  payload filters, reverse order, and optional vectors. The Python CLI adds
  `scan`; the Node CLI adds `scan FILE|DIR` for `MYCS3` snapshots and portable
  shards. See `docs/SCAN.md`.
- **T57: payload-index acceleration for filtered search.** Equality, `$eq`,
  `$in`, `$exists`, and compatible `$and`/`$or` predicates now use an in-memory
  payload index to restrict the candidate set before ranking. The index is
  rebuilt lazily after writes or reopen and is not persisted. Unsupported
  operators keep the full-scan path. `MyceliumDB.plan_filter()` and
  `payload_index_stats()` expose the plan, and the Python CLI adds
  `search --explain`. The candidate set is ranked in full before the final
  predicate, so conservative plans cannot lose matches. The receipt is
  `labs/data/filter_index_receipt.json`, regenerated by
  `python -m experiments.filter_index_receipt`; edge notes are in
  `labs/reports/T57_INDEX_EDGE.md`.
- **T56: payload-filtered search across Python and Node.** `MyceliumDB.search(
  ..., where=...)` filters payloads before the top-k result. The predicate
  supports scalar equality, `$eq`, `$ne`, `$in`, `$nin`, `$gt`, `$gte`, `$lt`,
  `$lte`, `$exists`, and top-level `$and`/`$or`. The Python CLI adds
  `search --where JSON`; the Node read-only CLI adds `search FILE|DIR --where
  JSON` for `MYCS3` snapshots and portable shards. Filtering is a post-filter
  over the candidate set: flat search is exact, approximate indexes keep their
  own candidate order; T57 adds an equality-style payload index. The end-to-end
  receipt is `labs/data/filter_receipt.json`, regenerated by
  `python -m experiments.filter_receipt`; the break-hunt notes are in
  `labs/reports/T56_FILTER_EDGE.md`.
- **T55: the database vertical slice has an end-to-end receipt.**
  `python -m experiments.db_vslice` exercises create, batch write, get, search,
  delete, portable export, portable import, backup, restore, verify, the Python
  CLI, and the Node read-only CLI on a 128x64D collection. The committed
  `labs/data/db_vslice_report.json` records every check and count, and
  `tests/test_db_vslice_report.py` keeps the receipt honest.
- **T55: the local database has a Python CLI vertical slice.**
  `python -m mycelium` and the `mycelium` console script expose `init`, `put`,
  `put-many`, `get`, `delete`, `search`, `stats`, `export`, `import`, `backup`,
  `restore`, and `verify` with `--json` output and stable exit codes (`0` ok,
  `2` validation, `3` not found, `4` locked/conflict, `5` integrity). The CLI
  uses `MyceliumDB` only, prefers lifecycle methods when present, and falls
  back to public operations otherwise. `docs/CLI.md` documents the commands,
  JSON schema, and exit codes.
- **T55: `MyceliumDB` has a full local lifecycle.** `backup(destination)`
  flushes first and writes a consistent snapshot atomically, returning
  `path`, `bytes`, `count`, `dim`, and `sha256`. `MyceliumDB.restore(backup,
  target, overwrite=False)` validates the backup before replacing the target,
  refuses an existing target unless `overwrite` is set, removes the target's
  stale WAL, and returns a writable handle. `MyceliumDB.import_portable(source,
  target, overwrite=False)` rebuilds a writable database from a Python or Node
  `MYCS3` snapshot while preserving keys, payloads, codes, and vectors, and
  fails closed on bad checksums or deltas. `verify()` checks count, dimension,
  key uniqueness, readable vectors and payloads, compact code widths, and the
  backing snapshot or portable checksum. Readonly handles can back up (with an
  empty WAL) and verify without mutation. Portable import also handles the
  `packed-d4` lane; `codec_from_metadata` now reshapes the per-block D4 scale
  to match `MyceliumKV.load`. `tests/test_db_lifecycle.py` adds 16 tests,
  including a Node-written snapshot import and a subprocess crash after import.
- **A read-only Node DB CLI for portable snapshots and shards.**
  `integrations/vant/bin/mycelium-db.js` adds `inspect`, `search`, `verify`,
  and `inspect-shards` over `MYCS3` files and portable shard exports. Every
  command accepts `--json`; exit codes are 0 ok, 2 usage/validation, 3
  missing/not found, and 5 integrity failure. `inspect` reports count, dim,
  codec, checksum, and bytes; `search` returns ranked key, distance, and
  payload; `verify` re-checks the SHA-256 and metadata; `inspect-shards`
  validates the shard manifest and per-shard checksums before fanout. The CLI
  is read-only, uses only Node built-ins and the existing local readers, and is
  covered by `tests/db_cli_node.test.mjs`. The Python package is unchanged.
- **T54 storage succession is proven across codecs, shards, and languages.**
  `mycelium/store/succession.py` records generations, migrates between them,
  and rejects changed keys, payloads, declarations, corrupt shard manifests,
  portable truncation, and trailing bytes. The Python proof covers exact -> D4
  -> E8 -> chained -> 4 shards -> portable plus rollback, mutation, empty
  corpora, and tamper rejection; a Node reader verifies the same fixtures. A
  real-corpus run on sklearn digits and 20 Newsgroups LSA reports `proven`,
  with E8 near-lossless and D4/sharding quality rejected by policy where
  appropriate. No default lane change.
- **Portable shard exports are readable and verified in Python.**
  `ShardedDB.load_portable` checks the shard manifest, spec hash, per-shard
  checksums, lane, counts, dimensions, and key routing before exposing a
  read-only handle. The committed Node fixture and tampered manifests are
  covered by tests.
- **A real-vote packet for the 7+5 promotion.** `labs/data/lane_vote_packet.json`
  and `docs/VOTES.md` define four voting roles (hobbyist, edge maintainer,
  release maintainer, accuracy reviewer), a mandatory conflict-of-interest
  declaration, a keep/promote/abstain ballot, quorum and tally rules, and the
  authority boundary. The packet is `awaiting-votes` with an empty roster and
  an empty `votes` list: no names, aliases, or generated voters. The promotion
  gate now reads real votes and sign-off from the packet; the T41 panel remains
  a labeled simulation. No default change.
- **The site ships a Pages contract.** `web/404.html`, `web/robots.txt`,
  `web/sitemap.xml`, and `web/_headers` are generated with the pages. Unknown
  paths now return a real 404 instead of the home document at 200, and the
  output carries CSP, HSTS, frame denial, nosniff, and a permissions policy.
- **Every page carries the document contract**: `lang`, viewport, a skip link to
  `id="main"`, one `h1`, an absolute canonical, a 70-165 character description,
  the Open Graph and Twitter text tags, and a JSON-LD node.
- **A real social card.** `web/og.png` (1200x630) is rendered from the site's own
  Penrose tiling by `experiments/og_image.py`: no font, no image library, and
  deterministic bytes.
- **The benchmark is a committed receipt.** `labs/data/d4_store_bench.json`
  holds the measured timings and the builder reads it, so two builds are
  byte-identical and `git diff --exit-code -- web` can pass. Refresh with
  `python -m experiments.build_web --refresh-bench`.
- `.github/workflows/test.yml`: pytest, the node sidecar tests, and a drift gate
  that rebuilds the site and fails if `web/` or `labs/data` differ from the
  commit. The repository had no CI at all, so nothing was checking either.
- `tests/test_web_contract.py` (21 assertions): the contract above, the 404
  noindex rule, sitemap coverage, the header baseline, the card's dimensions, and
  internal link resolution (pretty URLs included).

### Fixed

- **Forbidden POST bodies corrupted keep-alive.** The sidecar checked a token
  role before reading the request body, then answered 403 without draining that
  body. On a reused connection the next request parsed leftover JSON as an HTTP
  request line and returned an HTML error page. A pre-body 403 now closes the
  connection and sends `Connection: close`; the live token test covers a
  read-token refusal followed by a write-token request.
- **Corrupt compressed manifests leaked a zlib error.** A `MYCS3` manifest
  with a valid outer checksum but invalid zlib data raised `zlib.error` instead
  of a format `ValueError`. Readers now normalize it to
  `mycelium portable snapshot manifest is not valid zlib`.
- **Malformed HTTP framing could stall a handler.** A negative or non-integer
  `Content-Length`, an oversized body, or an unknown boolean query value could
  reach the JSON parser or block a worker thread. These now return a bounded
  `400` before any read.
- **Collection health hid the damaged store.** `/health` checked only the
  default collection for its error code, so a missing named snapshot produced
  HTTP 503 without a code or name. Health now walks every collection and names
  the damaged one while healthy collections keep answering.
- **Cross-runtime code width checks.** Node and browser manifest builders now
  reject a `code_nbytes`, `n_blocks`, `base_nbytes`, or `residual_nbytes` that
  disagrees with the codec parameters, so a malformed `packed-e8` `MYCS3` file
  fails closed instead of decoding wrong vectors. Python and Rust already
  reject the same width and block-count mismatch.
- The T44 local grid marked a receipt `verified` without binding it to the
  served task. A receipt computed on a different corpus, or carrying another
  `task_id`, was stored as a `local-synthetic-56` result; `best_bytes.bytes`
  and `corpus.runs` were never checked; an omitted `network` was silently
  filled in; and an invalid or negative `Content-Length` could drop or stall a
  handler thread. The grid now rejects a mismatched task/corpus/run receipt
  with 400 and stores nothing, the verifier checks the cheapest lane's bytes
  and `corpus.runs`, and the receiver rejects non-object JSON and bad framing.
- Unknown paths returned HTTP 200 with the home document, so `/sitemap.xml` and
  `/robots.txt` served HTML and every typo was a soft 404.
- The 3D viewers' rotation sliders had no accessible label, and the viewer pages
  had no viewport meta.
- Filenames in the lanes prose now read as code, and one filler word is gone.
- `web/d4-store.html` was rebuilt: its vertical-slice numbers were one commit
  behind `labs/data/vertical_slice_report.json` (2e03517 refreshed the report
  without a site rebuild), which is exactly the drift a gate would catch.

### Added

- `LaneSpec` plus fixed-corpus E8/D4 sweep, JSONL score cache, and Pareto report.
- Static lane leaderboard, data-only submission schema/validator, and default
  lane/promotion policy.
- Hobbyist, developer, and agent user-flow framing.
- Root `DEPLOY.md` and `AGENTS.md` runbooks, with Pages Functions and coreforge
  guidance.
- Fixed-corpus lane worker and bounded Pages Function edge validator.
- Edge free-tier guards: 60s cooldown, failure denylist, optional `MYCELIUM_LANE_EDGE_KV`.
- Local shard contract: SHA-256 key routing, per-shard snapshots, checksummed
  manifest, global top-k fanout.
- Portable shard export: per-shard `MYCS3` + Node `ShardedSnapshot` fanout.
- `HUMANS.md`, with README as the lander/docs router.
- Real-corpus lane sweep + holdout frontier on the generated leaderboard.
- Promotion dry run: proposal, role panel, dissent, quorum, and advisory result.
- Local browser lane lab: opt-in Web Worker, 56 lanes, 1-1000 runs, no upload path.

## [0.1.0] - 2026-12-08

Research preview: geometry core, persistent KV, portable snapshots, Node
connector, delta journal, and Python portable reader.

### Added

- 4D geometry core: duoprisms, intersections, Penrose/cut-and-project helpers,
  regular polytopes, quaternions, and projections.
- D4 and E8 quantizers, D4 cell index, D4-PQ, E8-PQ, and IVF indexes.
- Packed E8 residue and packed D4 codecs with a lane registry.
- `MyceliumKV` with flat/PQ/IVF indexes, WAL replay, compact snapshots, and
  `MyceliumDB` facade.
- `MYCS3` checksummed, fsynced portable snapshots; `MYCS1`/`MYCS2` remain
  readable.
- Node/Vant connector: E8 read/write, batch add/delete, durable save, and
  static snapshot demos.
- Delta journal `MYCD3`: puts, tombstones, CRC32, auto-compaction, and batched
  replay.
- Python portable reader for `MYCS3` + `MYCD3`; `MyceliumKV.from_portable` and
  `MyceliumDB.open_portable`.
- Python `MYCD3` writer: `append_delta`, `PortableSnapshot.append`/`delete_bulk`,
  and Node write/read/compact round-trip.
- Labs: PRD, task log, laws, experiments, decisions, glossary, codec-search
  framework, and committed JSON reports.
- Static Cloudflare Pages site built by `python -m experiments.build_web`.

### Changed

- Node appends now write only delta records instead of rewriting the full
  snapshot; T27 reduced 100 appends to one small journal.
- Codec dispatch is manifest-driven; unknown codecs fail closed.
- Delta replay is batched in one rebuild (T30).

### Fixed

- Node E8 decoder residual bit offset: residuals started at bit 0 instead of
  `base_nbytes * 8`; fixed before T27 self-hit measurements.
- Corrupt and truncated delta journals now fail with clear checksum/truncation
  errors.

### Security

- Community codec submissions are data-only; no arbitrary decoder execution is
  planned.
- Browser receipts now versioned; legacy first-device export accepted.
- Package-first surface: `MyceliumDB`, `MyceliumKV`, `LaneSpec`; quickstart + vertical-slice benchmark.
- DB contract: exclusive writer lock, context-managed close, iteration/items, closed-state errors.
- Reusable project subagents: lane scout, break hunter, Vant bridge; own branch, staging PR.
- Documented OpenHands Cloud Canvas agentic flow and human launch/review steps.
- T42b second-corpus evidence: digits 1197/600, 168/168 pass, 24 Pareto; 7+5 +0.60 pt for +8 B.
- Lane migration note with explicit no-rewrite, opt-in re-encode, verification, and rollback.
- Promotion evidence evaluator records evidence_ready without binding; raw-pixel sensitivity documented.
- Read-only shared readers for local DBs; writer/reader exclusion and read-only mutation rejection.
- Shared readers open the lock sidecar read-only, so a read-only mount works without a writable lock file.
- Node 7+5 conformance cleared at 101 B/code.
- Reject mixed-lane portable shards in Vant fanout before search.
- Trusted browser receipt recompute: reruns 56 lanes and rejects metric/byte/network/run tampering.
- Local verified grid receiver: data-only task manifest, bounded receipt store, and trusted Node recompute.
- Local receipt submission CLI: explicit POST to the local verified grid, no auto-upload.
- Hosts: canonical `mycelium.creadev.org`; direct Cloudflare Pages origin `mycelium-pub.pages.dev` with no forced redirect, public `/data/*` CORS, and relative shard URLs.
- Edge receipt store: bounded browser receipts in `MYCELIUM_LANE_EDGE_KV`, canonical id, 30-day TTL, 60s per-client write gate, CORS, idempotent, fail-closed.
- Task manifest: versioned content-addressed `web/task-manifest.json`; local `--disabled` and edge `LANE_GRID_ENABLED=false` kill switches.
- Storage succession: exact -> D4 -> E8 -> sharded -> portable proof, rollback, mutation, tamper rejection, and least-volatile policy.
