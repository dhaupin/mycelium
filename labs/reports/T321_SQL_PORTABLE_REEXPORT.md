# T321-SQL-ZHZ03: repackage a portable artifact without a writable copy

## The gap

`MyceliumDB.export_portable()` called `export_snapshot(self.path, ...)`, and
`export_snapshot` re-loads the path with `MyceliumKV.load()`. On a handle opened
with `open_portable` that path is the artifact, so the reload failed with

```
cannot read snapshot other.mycs: This file contains pickled (object) data...
```

The error was already noted as an open item in `T320-SQL-3TGG5`. It matters
because the natural consumer move is to repackage what it was shipped: a
`MYCS3` artifact (the Node default) into `MYCS4` sections for range reads, or a
`MYCS4` artifact back to `MYCS3` for a reader that only speaks the older format.

## The change

- `mycelium/portable.py` splits the writer: `export_snapshot(path, ...)` keeps
  its signature and now loads the store then delegates to the new
  `export_store(store, ...)`, which holds the manifest/codec/section body
  unchanged.
- `MyceliumDB.export_portable()` calls `export_store(self.store, ...)` when the
  handle is portable, so the codes, decoded vectors, payloads, and fit metadata
  already in memory are written directly. Local handles keep the proven
  re-load path.
- `MyceliumDB.portable` is now a class attribute (`False`) instead of an
  attribute only `open_portable` sets, so every handle answers the question.

No format change: the writer body is the same code, moved.

## What it proves

`tests/test_portable_reexport.py` (6):

- `MYCS3 -> MYCS4`: keys, payloads, codes, dimension, and codec id are
  identical after repackaging, and the new artifact reopens and reads;
- `MYCS3 -> MYCS3` with a fixed `created` is **byte-identical** to the original
  (SHA-256), so repackaging cannot drift the payload;
- `MYCS4 -> MYCS3` round-trips the codes and keys;
- `sort_keys=True` still reorders;
- a repackaged `MYCS4` serves SQL (`WHERE n >= 1 ORDER BY n`) through the
  engine, so `T318`/`T320` compose with this one;
- a local handle reports `portable is False` and a portable handle `True`.

Full suite: 3,218 passed, 55 skipped.

## Why the byte-identity check is the point

A repackaged artifact is a *new* release artifact: two builds of the same
records must not differ, or every consumer's checksum and receipt breaks.
Writing from the in-memory store rather than re-reading the file also removes
one full snapshot load from the portable path.
