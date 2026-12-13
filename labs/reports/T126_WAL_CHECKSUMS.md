# T126: WAL frame checksums

Status: done (2026-12-12)

## Problem

The S5 reliability slice found that a one-bit mutation inside a `MYCW1` WAL
frame could be replayed as a different finite vector or payload. The old frame
was only `<u32 body_length><body>`, so the reader had no integrity check and
181/200 mutated logs opened with at least one record. A torn tail was repaired,
but a valid-looking mutated body was not detectable.

## Format

New empty WALs use `MYCW2`:

```text
magic "MYCW2\n" (6 bytes)
frame = u32 body_length (LE) + u32 crc32(body) (LE) + body
```

The CRC-32 covers the body only. It is computed with `zlib.crc32` and stored
as an unsigned 32-bit little-endian value. A frame is decoded only after the
length and checksum agree.

`MYCW1` is still read as:

```text
magic "MYCW1\n" (6 bytes)
frame = u32 body_length (LE) + body
```

Legacy JSON-lines WALs remain readable.

## Compatibility

- A non-empty `MYCW1` file keeps appending `MYCW1` frames. The writer never
  mixes frame layouts inside one file.
- A flush replaces the WAL, so the next empty log uses `MYCW2`.
- An unknown non-empty magic now raises
  `ValueError("unrecognized WAL magic")` instead of appending behind an
  unreadable header.
- `encode_record` emits `MYCW2`; `encode_legacy_record` is available for
  legacy files and tests.

## Repair behavior

A checksum mismatch is treated as a damaged frame. A writable open stops at
that frame, truncates from its start, and reports the dropped tail through
`wal_repair`, `stats()["wal"]["repaired"]`, and `verify()`. `verify()["ok"]`
stays false until `acknowledge_repair()`. A read-only open stops without
truncating.

## Evidence

`tests/test_wal.py` covers:

- the `MYCW2` magic and CRC layout;
- a direct checksum mismatch in `decode_frame`;
- a mutated body that is repaired and reported through `verify()`;
- every one of eight frame bodies mutated, with the mutated key never replayed
  and every earlier key retained;
- `MYCW1` read and append compatibility;
- unknown magic failing closed.

Full validation on the change:

- Python: 859 passed, 18 skipped.
- Node: 242 passed.
- Docs: 141 markdown files, 0 missing local links.
- Release versions: 0.2.0 agree.
- `python -m examples.quickstart`: pass.
- Vant sidecar: 27 tests pass.

The compact receipt was regenerated because `MYCW2` frames are four bytes
larger than `MYCW1` frames. The WAL benchmark receipt was also regenerated:
5k x 32D puts use 0.769 MB and replay in 47.2 ms.

## Limits

- Existing `MYCW1` files remain unchecksummed until a flush replaces the WAL.
- CRC-32 detects accidental corruption, not a deliberate attacker who can
  rewrite both the body and checksum.
- This does not replace the 24-hour soak or power-loss gate.
- The checksum adds four bytes per frame; a `put_many` batch still costs one
  frame, one write, and one fsync.

## Files

- `mycelium/store/wal.py`
- `tests/test_wal.py`
- `tests/test_conditional_writes.py`
- `docs/FORMAT.md`
- `docs/DB.md`
- `labs/data/compact_receipt.json`
- `labs/data/wal_report.json`
