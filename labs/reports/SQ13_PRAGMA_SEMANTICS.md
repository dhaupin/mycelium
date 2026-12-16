# SQ13 - SQLite PRAGMA semantics and foreign keys

Status: implemented.

`PRAGMA synchronous`, `journal_mode`, and `foreign_keys` now control Mycelium
behavior instead of being recorded metadata. The durable design, limitations,
test lane, and handoff live in [PRD_SQLITE_PRAGMAS.md](../PRD_SQLITE_PRAGMAS.md).

Summary:

- `synchronous` maps to `store.fsync`; `NORMAL` is conservative because the
  engine has one durability switch. `OFF` still requires the unsafe opt-in.
- `journal_mode` selects WAL append/replay or snapshot-on-write, and controls
  whether `<database>.wal` is removed or left as a zero-byte marker.
- `foreign_keys` parses `REFERENCES` and `FOREIGN KEY`, persists the catalog
  entries, enforces inserts/updates/deletes, and exposes `foreign_key_list` and
  `foreign_key_check`.
- Schema version 2 stores multiple tables in one snapshot using per-table key
  prefixes. The original `documents` table stays unprefixed, so existing keys
  remain readable. Vectorless tables are allowed for relational parents.
- Supported FK actions are `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and
  `SET DEFAULT` (currently `NULL`). Composite, deferred, and non-primary-key
  targets fail closed.

Evidence:

- `tests/test_sqlite_pragmas.py`: 11 passed.
- `tests/test_sqlite_foreign_keys.py`: 15 passed.
- `tests/test_sqlite_ddl.py` plus `tests/test_sqlite_corpus.py`: 16 passed.
- Focused SQL suite: 78 passed.
- `python -m experiments.sql_corpus --dialect sqlite --no-write`: 48/48.
- PostgreSQL corpus 83/83 and MySQL corpus 21/21 still pass.
- Full Python suite: 1253 passed.
- SQLite plan: 48 cases, 129 steps, 0 planned, 16 implemented, 5 unsupported.

Not claimed at SQ13: SQLite file-format compatibility, rollback-journal byte
parity, deferred/composite foreign keys, `ON UPDATE`, or writable attached
databases.

> **Update 2026-12-16:** SQ17-SQ20 later add deferred and composite foreign
> keys, `ON UPDATE` actions, literal defaults, and writable attached databases
> (attached views and triggers fail closed). SQLite file-format compatibility
> and rollback-journal byte parity remain non-goals. See `docs/SQL.md` and
> `labs/TASKS.md`.
