# T126 WAL frame checksums

The native WAL now carries a CRC-32 on every frame. A mutated body is rejected
instead of replayed as valid data.

## Format

`MYCW2` keeps the existing body format and changes the frame header:

```text
magic "MYCW2\n"
frame = u32 body_length + u32 crc32(body) + body
```

`crc32` is the standard zlib CRC-32 of the body bytes. The operation byte, key,
payload JSON, and vector or packed code are unchanged.

## Recovery

- A writable open verifies each checksum before decoding.
- A mismatch truncates from that frame, applies no later frames, and records
  `reason: "checksum"` in `stats()["wal"]["repaired"]` and
  `verify()["wal"]["repaired"]`.
- `acknowledge_repair()` clears the degraded state under the existing contract.
- A read-only open still does not truncate or repair.

## Compatibility

- `MYCW1` logs remain readable.
- The next append rewrites a `MYCW1` log as `MYCW2`, so existing records gain
  checksums without a manual migration.
- Legacy JSON-lines WALs still append as JSON.
- The frame body format did not change; only the header and magic changed.

## Tests

`tests/test_wal.py` covers:

- CRC layout and value;
- a mutated vector body rejected with `reason: "checksum"`;
- later intact frames dropped and named in the repair report;
- appending after the repair;
- `MYCW1` read compatibility and upgrade on append;
- existing torn-tail, legacy JSON, group-commit, and compaction cases.

`tests/test_compact_receipt.py` was refreshed because each compact frame now
carries four checksum bytes; `wal_bytes_before` is 169.

## Limits

- CRC-32 detects accidental corruption, not a deliberate attacker who can
  rewrite both the body and checksum.
- A `MYCW1` log stays unchecksummed until its next append or flush.
- A pre-`MYCW2` binary does not read the new magic; flush before downgrading.
- Checksum overhead is four bytes per frame; no throughput claim is made.
