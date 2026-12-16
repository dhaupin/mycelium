# PRD - SQLite PRAGMA semantics and relational tables

Status: implemented in the working tree. This is the durable multi-session
contract for the "make PRAGMAs real" lane.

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
- No composite foreign keys, deferred constraints, `MATCH` semantics, or
  `ON UPDATE` actions in this slice.
- No writable attached databases. `ATTACH` remains read-only.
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
        FOREIGN KEY (parent) REFERENCES parents(id) ON DELETE RESTRICT
);
```

Supported actions: `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and
`SET DEFAULT`. `SET DEFAULT` currently assigns `NULL`; column defaults are not
part of the SQL catalog yet. `MATCH` is parsed and ignored. Deferred and
composite foreign keys fail closed with SQLSTATE `0A000`.

Enforcement points:

- `INSERT`: a non-`NULL` child value must find the parent key. `NULL` is
  allowed unless the child column is `NOT NULL`.
- `UPDATE`: changing a child value to a missing parent fails. Primary-key
  updates are already rejected, so `ON UPDATE` has no reachable parent side.
- `DELETE`: `NO ACTION` and `RESTRICT` fail before any write; `CASCADE`
  deletes descendants; `SET NULL`/`SET DEFAULT` update descendants. The plan is
  built before the first write and applied through one `write_batch` when the
  database is not in an explicit transaction.
- `PRAGMA foreign_key_check[(table)]`: reports orphan rows even when
  enforcement is off. Columns are `table`, `rowid`, `parent`, and `fkid`.
- `PRAGMA foreign_key_list(table)`: returns SQLite-shaped rows with
  `id`, `seq`, `table`, `from`, `to`, `on_update`, `on_delete`, and `match`.

Limitations:

- One column per foreign key.
- The parent target must be the parent table's primary key.
- Constraints are immediate; deferred constraints are rejected.
- A parent delete is enforced only when the parent is in the writable primary
  database. Attached databases are read-only.
- `INSERT OR REPLACE` checks the replacement row; it does not run parent-side
  delete actions for the row it replaces.
- Foreign keys to a not-yet-created table are stored. They fail at the first
  write or check with `42P01` if the parent is still missing.

## Relational storage

Schema sidecar version 2 stores a `tables` list instead of one `table` object.
Each table keeps its own key, vector, columns, indexes, foreign keys, and
storage prefix.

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
  the catalog; attached tables remain read-only.

Schema version 1 is still readable. A v1 file loads as one unprefixed table.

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
`SET DEFAULT`, `NOT NULL` conflicts, transaction visibility, rollback, and
fail-closed composite/deferred/non-primary targets.

## Evidence

- `tests/test_sqlite_pragmas.py`: 11 passed.
- `tests/test_sqlite_foreign_keys.py`: 15 passed.
- Focused SQL suite (`test_sqlite_pragmas`, `test_sqlite_foreign_keys`,
  `test_sqlite_ddl`, `test_sqlite_corpus`, `test_sql_completion`,
  `test_sql_embedded`, `test_sql_c4`, `test_sql_planner`): 78 passed.
- Full Python suite: 1253 passed.
- SQLite corpus: 48/48 after changing the old "requires vector" case to
  "requires primary key".
- SQLite plan: 48 cases, 129 steps, 0 planned, 16 implemented, 5 unsupported.
- No new runtime dependencies. Only stdlib `os` was already present in the
  executor.

## Files

- `mycelium_ext/adapters/sql/parser.py`: `ForeignKeyDef`, `ColumnDef.references`,
  table/column `REFERENCES` parsing, actions, deferred rejection.
- `mycelium_ext/adapters/sql/catalog.py`: `ForeignKey`, `Table.prefix`,
  optional vector, schema v2 save/load, v1 compatibility.
- `mycelium_ext/adapters/sql/executor.py`: prefix mapping, vectorless rows,
  PRAGMA policy, FK checks, delete plans, `foreign_key_list`,
  `foreign_key_check`.
- `mycelium_ext/adapters/sql/planner.py`: vectorless tables fall back to scan.
- `sql/corpus/sqlite/corpus.json`: old vector-required case now checks the
  primary-key requirement.
- `tests/test_sqlite_pragmas.py`, `tests/test_sqlite_foreign_keys.py`,
  `tests/test_sqlite_ddl.py`, `tests/test_sql_completion.py`,
  `tests/test_sql_c4.py`.

## Tracker reconciliation

The session tracker held eight items. Logical mapping:

| Tracker item | Status |
| --- | --- |
| SQ12 durable PRAGMA setters | done before this lane; verified |
| `synchronous` to fsync policy | done |
| `journal_mode` storage policy | done |
| `foreign_keys` parsing and enforcement | done for the documented subset |
| Cross-table storage prerequisite | done (schema v2 prefixes) |
| Test lane per setting | done |
| `/labs` documentation | this PRD plus the SQ13 report |
| Pipeline check (PostgreSQL/MySQL/SQLite) | unchanged; all three corpora remain in CI |

## Next session

1. Add `ON UPDATE CASCADE|SET NULL` by allowing parent-key updates in a
   controlled path, or document primary-key updates as permanently rejected.
2. Add composite foreign keys if a real workload needs them.
3. Implement column defaults so `SET DEFAULT` can assign a declared value.
4. Decide whether `INSERT OR REPLACE` should run parent-side delete actions.
5. Add a D1/HTTP test that opens a multi-table schema and exercises a FK.
6. Consider a `PRAGMA legacy_alter_table` no-op or rejection; do not silently
   accept it.
