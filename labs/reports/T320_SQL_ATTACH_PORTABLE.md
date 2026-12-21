# T320-SQL-3TGG5: attach a portable artifact as a read-only schema

## The gap

`ATTACH DATABASE` (SQ11/SQ19) opens another Mycelium snapshot so one session can
join it with the primary tables. It always called `MyceliumDB.open(...,
readonly=False)`, so attaching a portable `MYCS3`/`MYCS4` artifact failed:

```
SQLError 58030 cannot open database other.mycs: cannot read snapshot
other.mycs: This file contains pickled (object) data...
```

That is the artifact a sidecar consumer actually holds, and the message says
nothing useful. `T318-SQL-45K78` made the serving doors read one in place; the
SQL attach path was the remaining place that could not.

## The change

- `mycelium/portable.py` gains one public `PORTABLE_MAGICS` tuple and
  `looks_portable(path)`. The tuple was copied in three modules
  (`db.py`, `collection.py`, `cli.py`); they now import the one definition, and
  the `cli.py` `_looks_portable` helper is the shared function.
- `_attach` in the SQL executor checks the magic first and opens a portable
  artifact with `open_portable`, which is read-only by construction. The
  attached schema is therefore read-only, and the existing gate already refuses
  writes to a read-only attachment with `0A000` ("table documents is read-only
  in this catalog"). Nothing else in the attach path changed.

No storage or format change. A portable attachment is not written: the test
compares the artifact's SHA-256 before and after refused `INSERT`, `UPDATE`, and
`DELETE` statements.

## What it proves

`tests/test_sqlite_attach_portable.py` (8):

- a `MYCS3` artifact attaches, answers `SELECT`, joins with the primary table,
  appears in `<schema>.sqlite_master`, and shows in `PRAGMA database_list`;
- a `MYCS4` artifact attaches the same way;
- `INSERT`, `UPDATE`, and `DELETE` on the attached schema answer `0A000` and
  leave the artifact byte-identical;
- the primary schema stays writable while the portable schema is attached;
- `DETACH` closes it and the schema is gone;
- a truncated artifact answers `58030` instead of leaking a pickle error;
- attaching the primary database is still refused;
- `db`, `collection`, and `portable` share one magic tuple.

Full suite: 3,212 passed, 55 skipped.

## The scenario it serves

A sidecar or factory-floor process keeps its local rows and ships a read-only
`MYCS3` snapshot beside them. One SQL session can now join the two:

```sql
ATTACH DATABASE '/srv/snapshot.mycs' AS shipped;
SELECT l.order_id, s.model
  FROM documents l JOIN shipped.documents s ON l.model_id = s.id;
```

## Open item

`export_portable()` on a handle that was itself opened with `open_portable`
fails with the same pickle message rather than a clear "re-export a local
snapshot" error. That is a separate door and is not fixed here.
