# PRD - SQLite PRAGMA semantics and relational tables

Status: implemented; SQ20-SQ22 close composite keys, REPLACE actions, rename,
and recursive triggers. This is the durable multi-session contract for the
"make PRAGMAs real" lane.

## Intent

The SQLite adapter previously recorded `journal_mode`, `synchronous`, and
`foreign_keys` as compatibility metadata. That was honest but not useful. This
lane makes each setting control real Mycelium behavior and gives the dialect
enough relational storage to enforce foreign keys across tables.

The lane is deliberately narrow:

- `synchronous` maps to the one durability switch Mycelium already has.
- `journal_mode` maps to the existing WAL/snapshot machinery; it does not
  implement SQLite's byte-level rollback journal.
- `foreign_keys` parses SQLite DDL and enforces the supported subset on writes.
- Multiple SQLite tables share one Mycelium snapshot. This is a storage
  prerequisite for cross-table foreign keys, not a new database format.

## Non-goals

- No SQLite file-format compatibility. The store remains `MYCS` snapshots.
- No byte-level rollback journal, WAL-index, shared-memory, or checkpoint
  protocol parity.
- No `MATCH` semantics. `MATCH` is parsed and ignored, as before.
- Composite keys use the SQ20 structured storage key; they are not faked with
  concatenated text.
- Attached databases accept DML and DDL, but only one database at a time. They
  are not transactional with the primary database; see below.
- No change to the core/extension boundary: `mycelium` never imports
  `mycelium_ext`.

## Semantics

### `PRAGMA synchronous`

`synchronous` is connection-local, matching SQLite. It is not persisted in
`<database>.pragma.json`.

| Value | Mycelium policy |
| --- | --- |
| `OFF` (0) | `store.fsync = False`; requires `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1` |
| `NORMAL` (1) | `store.fsync = True` (conservative; see below) |
| `FULL` (2) | `store.fsync = True` |
| `EXTRA` (3) | `store.fsync = True` |

Mycelium has one `store.fsync` switch for WAL appends and atomic snapshot
replace. It has no separate checkpoint fsync, so `NORMAL` is promoted to the
safe behavior rather than claiming a distinction the engine cannot honor.
`OFF` stays fail-closed unless the operator opts in. The value is held per
`Engine`, but the switch lives on the shared store, so two engines on one
database do not get independent fsync policies; the last setter wins.

### `PRAGMA journal_mode`

`journal_mode` is database-level and persisted. The engine applies it when it
opens the database.

| Mode | `store.log_enabled` | `store.auto_flush` | `<database>.wal` |
| --- | --- | --- | --- |
| `wal` | `True` | `False` | live append/replay file |
| `delete` | `False` | `True` | removed after flushing |
| `truncate` | `False` | `True` | kept as a zero-byte file |
| `persist` | `False` | `True` | kept as a zero-byte file |
| `memory` | `False` | `True` | removed after flushing |
| `off` | `False` | `True` | removed after flushing |

The mapping is implemented by `Engine._configure_wal()` and
`Engine._configure_checkpoint()`. Switching away from WAL flushes first, so a
mode change cannot drop acknowledged writes. `delete`, `memory`, and `off`
remove a stale WAL; `truncate` and `persist` leave a zero-byte file so the
selected policy is visible on disk.

`memory` is not an in-memory database. It means "no WAL file"; Mycelium still
writes an atomic snapshot on each write (`auto_flush = True`). `off` has the
same storage shape and is documented as the least durable mode.

### `PRAGMA foreign_keys`

`foreign_keys` is connection-local and defaults to `0`, matching SQLite.
Enforcement runs only when the connection sets it to `1`.

Supported DDL:

```sql
CREATE TABLE parents (
    id TEXT PRIMARY KEY,
    name TEXT
);

CREATE TABLE children (
    id TEXT PRIMARY KEY,
    parent TEXT REFERENCES parents(id) ON DELETE CASCADE,
    name TEXT,
    CONSTRAINT child_parent_fk
        FOREIGN KEY (parent) REFERENCES parents(id)
        ON DELETE RESTRICT ON UPDATE CASCADE
        DEFERRABLE INITIALLY DEFERRED
);
```

Supported actions: `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and
`SET DEFAULT`. `SET DEFAULT` assigns the declared column default when one
exists, otherwise `NULL`. Column defaults are literal values (`NULL`, strings,
numbers, and booleans); expression defaults fail closed. `MATCH` is parsed and
ignored. Composite foreign keys are supported when they name every parent
primary-key column in order (SQ20).

`DEFERRABLE INITIALLY DEFERRED` is checked at `COMMIT`. `DEFERRABLE INITIALLY
IMMEDIATE` and `NOT DEFERRABLE` are checked at statement end. A deferred
violation rolls the transaction back and returns `23503` from `COMMIT`.

Enforcement points:

- `INSERT`: a non-`NULL` child value must find the parent key. `NULL` is
  allowed unless the child column is `NOT NULL`. Omitted columns take their
  declared default.
- `UPDATE`: changing a child value to a missing parent fails. Changing a parent
  primary key runs `ON UPDATE` actions: `CASCADE` rewrites child values,
  `SET NULL`/`SET DEFAULT` rewrite or clear them, and `NO ACTION`/`RESTRICT`
  fail before any write. A key update that collides with an existing key
  returns `23505`.
- `DELETE`: `NO ACTION` and `RESTRICT` fail before any write; `CASCADE`
  deletes descendants; `SET NULL`/`SET DEFAULT` update descendants. The plan is
  built before the first write and applied through one `write_batch` when the
  database is not in an explicit transaction.
- `PRAGMA foreign_key_check[(table)]`: reports orphan rows even when
  enforcement is off. Columns are `table`, `rowid`, `parent`, and `fkid`.
- `PRAGMA foreign_key_list(table)`: returns SQLite-shaped rows with
  `id`, `seq`, `table`, `from`, `to`, `on_update`, `on_delete`, and `match`.
- D1 HTTP uses the server engine's connection-local `foreign_keys` value. A
  D1 batch forks that engine and keeps the value, so enforcement and deferred
  `COMMIT` checks apply inside the batch transaction.

Limitations:

- The parent target must be the parent table's primary key. Composite foreign
  keys are supported when they name every parent primary-key column in order.
- Composite keys use a `\x1e`-prefixed typed JSON array as the hidden storage
  key; primary-key columns stay in the payload. A missing `key_columns` in a
  v1/v2 schema means `[key]`, so existing storage keys do not move.
- Self-referential `ON UPDATE` actions fail closed; self-referential delete
  actions work.
- A parent delete or update is enforced only when the parent and child are in
  the primary database. Attached databases can be written directly, but they
  do not participate in primary-database FK action plans.
- `INSERT OR REPLACE` and `REPLACE INTO` run parent-side `ON DELETE` actions
  before reinserting the replacement row. `CASCADE` deletes children,
  `SET NULL`/`SET DEFAULT` update them, `RESTRICT` fails with `23503`, and
  `NO ACTION` succeeds because the same parent key returns. Child cascade
  triggers fire; the replaced parent row does not fire a delete trigger,
  matching SQLite's default `recursive_triggers` behavior.
- `PRAGMA legacy_alter_table` and `PRAGMA recursive_triggers` are
  connection-local 0/1 settings. With `legacy_alter_table=ON`, table rename
  updates the table, foreign-key parents, and trigger `ON` targets but leaves
  view and trigger body references unchanged; with it `OFF`, those references
  are rewritten. `recursive_triggers` defaults to `0`, which suppresses
  re-entry into an active trigger; `1` allows recursive and cross-trigger
  re-entry up to the engine depth limit.
- Foreign keys to a not-yet-created table are stored. They fail at the first
  write or check with `42P01` if the parent is still missing.

## Relational storage

Schema sidecar version 3 stores a `tables` list with optional `key_columns`
instead of one `table` object; version 2 introduced multi-table storage. Each
table keeps its own key, optional `key_columns`, vector, columns, indexes,
foreign keys, and storage prefix. A version 1 or 2 sidecar loads with
`key_columns = [key]`, so existing keys do not move.

- The original `documents` table keeps prefix `""`, so existing snapshots and
  keys remain readable.
- A new table `notes` uses prefix `"notes\x1f"`.
- `\x1f` is reserved in the unprefixed table. A key containing it is rejected
  with SQLSTATE `22023`.
- A vector column is optional. A vectorless table still stores a zero vector
  internally because every Mycelium record has one; the hidden vector is not
  exposed by `SELECT *` and is not a declared column.
- `CREATE TABLE` can add tables. `DROP TABLE` removes only that table's rows.
- `sqlite_master`, `PRAGMA table_info`, joins, and `PRAGMA database_list` read
  the catalog.

Schema version 1 is still readable. A v1 file loads as one unprefixed table.

## Attached databases

`ATTACH DATABASE` opens another Mycelium snapshot read-write. `INSERT`,
`UPDATE`, `DELETE`, `TRUNCATE`, `CREATE TABLE`, `ALTER TABLE`, `CREATE INDEX`,
and `DROP TABLE` resolve through the schema prefix and write to that snapshot.

The boundary is explicit: attached writes are rejected inside a transaction,
and a statement may touch only one database. The primary and attached snapshots
do not share an atomic commit. A multi-database transaction would need a
two-phase commit or a single shared WAL; neither exists. Attached views and
triggers remain unsupported and fail closed with `0A000`.

Attaching another snapshot still works when the primary database is opened
read-only; the attached path is opened read-write independently.

## Test lane

```bash
.venv/bin/python -m pytest -q tests/test_sqlite_pragmas.py
.venv/bin/python -m pytest -q tests/test_sqlite_foreign_keys.py
.venv/bin/python -m pytest -q tests/test_sqlite_ddl.py
.venv/bin/python -m experiments.sql_corpus --dialect sqlite --no-write
```

The PRAGMA lane covers fsync mapping, every journal mode, WAL removal/empty
file behavior, persistence/reapply, read-only rejection, transaction rejection,
and value validation.

The foreign-key lane covers DDL parsing, schema persistence, self-references,
cross-table references, attached parents, `foreign_key_list`,
`foreign_key_check`, `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`,
`SET DEFAULT`, `ON UPDATE` actions, deferred commit checks, literal column
defaults, `NOT NULL` conflicts, transaction visibility, rollback, composite
keys, fail-closed non-primary targets, and `Engine.fork()` preserving
connection-local PRAGMAs. The attach lane covers writable DML
and DDL, transaction rejection, and fail-closed attached views/triggers. The
D1 lane covers multi-table FK DDL, single-statement and batch enforcement,
batch rollback, cascade delete, and `foreign_key_check` over `/query` and
`/execute` (`tests/test_sqlite_http.py`, 16-check receipt).

## Evidence

Counts below are from the SQ22 pass.

- `tests/test_sqlite_pragmas.py`: 12 passed, including the
  `legacy_alter_table` read/write/fork and view-rewrite cases.
- `tests/test_sqlite_rename.py`: 9 passed, including table and column rename,
  composite keys, the primary `documents` table, persistence, and legacy mode.
- `tests/test_sqlite_recursive_triggers.py`: 2 passed, covering default-off
  suppression and the `recursive_triggers=ON` re-entry path.
- `tests/test_sqlite_foreign_keys.py`: 32 passed, including REPLACE with
  `CASCADE`, `SET NULL`, `SET DEFAULT`, `RESTRICT`, `NO ACTION`, triggers, and
  multiple replaced parents.
- `tests/test_sqlite_attach.py`: 14 passed.
- `tests/test_sqlite_ddl.py`: 10 passed.
- `tests/test_sqlite_http.py`: 13 passed, including multi-table FK enforcement.
- `tests/test_sqlite_composite_keys.py`: 7 passed.
- Focused SQL suite: 97 passed (eight SQLite/SQL test files).
- Full Python suite: 1281 passed.
- SQLite corpus: 55/55 at SQ22 and 56/56 after T241; `pragma-setters` covers
  `legacy_alter_table`, `pragma-recursive-triggers` covers the new setting, and
  `alter-table-rename` covers table and column rename.
- SQLite plan: 55 cases and 161 steps at SQ22, 56 cases and 163 steps after T241;
  0 planned, 21 implemented, 5 unsupported.
- No new runtime dependencies. Only stdlib `os` was already present in the
  executor.

## Files

- `mycelium_ext/adapters/sql/parser.py`: `ForeignKeyDef`, `ColumnDef.references`,
  table/column `REFERENCES` parsing, actions, and deferred-constraint flags.
- `mycelium_ext/adapters/sql/catalog.py`: `ForeignKey`, `Table.prefix`,
  optional vector, schema v2/v3 save/load, v1 compatibility.
- `mycelium_ext/adapters/sql/executor.py`: prefix mapping, vectorless rows,
  PRAGMA policy, FK checks, delete plans, REPLACE parent actions,
  table/column rename, `legacy_alter_table`, `recursive_triggers`,
  `foreign_key_list`, `foreign_key_check`.
- `mycelium_ext/adapters/sql/planner.py`: vectorless tables fall back to scan.
- `sql/corpus/sqlite/corpus.json`: old vector-required case now checks the
  primary-key requirement.
- `tests/test_sqlite_pragmas.py`, `tests/test_sqlite_foreign_keys.py`,
  `tests/test_sqlite_http.py`, `tests/test_sqlite_ddl.py`,
  `tests/test_sql_completion.py`, `tests/test_sql_c4.py`.

## Tracker reconciliation

The session tracker items map as follows:

| Tracker item | Status |
| --- | --- |
| SQ12 durable PRAGMA setters | done before this lane; verified |
| `synchronous` to fsync policy | done |
| `journal_mode` storage policy | done |
| `foreign_keys` parsing and enforcement | done for the documented subset |
| Cross-table storage prerequisite | done (schema v2 prefixes; schema v3 adds `key_columns`) |
| Composite primary/foreign keys | done (SQ20; schema v3 `key_columns`) |
| `INSERT OR REPLACE` parent actions | done (SQ21) |
| `PRAGMA legacy_alter_table` | done (SQ21/SQ22; controls rename rewrites) |
| `PRAGMA recursive_triggers` | done (SQ22) |
| `ALTER TABLE ... RENAME` | done (SQ22) |
| Test lane per setting | done |
| `/labs` documentation | this PRD plus the SQ13 report |
| Pipeline check (PostgreSQL/MySQL/SQLite) | unchanged; all three corpora remain in CI |

## Follow-ups

1. ~~Add composite primary and foreign keys.~~ Done in SQ20: `key_columns`,
   schema v3, a `\x1e` typed JSON storage key, v1/v2 read compatibility, and
   composite FK actions. Tests: `tests/test_sqlite_composite_keys.py`.
2. ~~Decide whether `INSERT OR REPLACE` should run parent-side delete actions.~~
   Done in SQ21: `INSERT OR REPLACE`/`REPLACE INTO` run the parent-side
   `ON DELETE` plan before reinserting, with `RESTRICT` failing and `NO ACTION`
   succeeding on the reinserted key. Tests: `tests/test_sqlite_foreign_keys.py`.
3. ~~Add a D1/HTTP test that opens a multi-table schema and exercises a FK.~~
   Done in T210: a D1 batch keeps connection-local `foreign_keys`; the test
   covers multi-table FK DDL, enforcement, atomic rollback, cascade delete, and
   `foreign_key_check`. Tests: `tests/test_sqlite_http.py`, receipt 16/16.
4. ~~Consider a `PRAGMA legacy_alter_table` no-op or rejection; do not silently
   accept it.~~ Done in SQ21 and completed in SQ22: accepted as a
   connection-local setting that controls whether rename rewrites view and
   trigger references. Tests: `tests/test_sqlite_pragmas.py`,
   `tests/test_sqlite_rename.py`, corpus `pragma-setters`.
5. ~~Add table and column rename plus recursive trigger verification.~~ Done
   in SQ22: storage keys and payloads migrate, dependents are rewritten, and
   `PRAGMA recursive_triggers` defaults to SQLite behavior. Tests:
   `tests/test_sqlite_rename.py`, `tests/test_sqlite_recursive_triggers.py`.
6. Keep SQLite file-format and rollback-journal work out of this dialect lane.
   A real `.sqlite` file bridge is a separate connector decision, not a PRAGMA
   or FK feature.
