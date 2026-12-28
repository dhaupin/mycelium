---
permalink: format-plan
layout: default
title: "MYCS4 section-directory plan"
description: "The MYCS4 section-directory plan: ranged reads, per-section CRC-32, codec descriptors, and why MYCS3 stays the default writer."
---

# `MYCS4` section-directory plan

**Status:** implemented in Python and Node for full read and one-record range; HTTP/R2 range sources shipped (T100/T102), 2026-12-14
**Decision:** `MYCS3` stays the default writer; `MYCS4` is opt-in for ranged
reads and per-section integrity.
**Related:** [FORMAT.md](/mycelium/format), [PRD_ENGINE](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_ENGINE.md), [PRD_FEATURES](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_FEATURES.md)

## 1. Why a new container

`MYCS3` is one compressed manifest followed by one codes blob; reading one
record needs the whole manifest and code offset, which is wasteful for browser or
serverless range reads. `MYCS4` adds a fixed header and section directory with
offsets and lengths, keeping packed code bytes, codecs, lattice rules, and lane
ids unchanged.

Goals: fetch the header and directory once; fetch one record's key, payload, and
code with bounded ranges; verify sections independently; stay deterministic for a
byte-level conformance harness; and keep `MYCS3` readable without migration.
Non-goals: `.myc` replacement, filesystem/locks/WAL in the format, default
section compression, and ZIP/Parquet/schema libraries.

## 2. Layout

All integers are little-endian; sections are 8-byte aligned and padding bytes are zero.

```text
offset  size                 field
0       6                    magic "MYCS4\n"
6       2                    header_version (u16, 1)
8       2                    flags (u16)
10      2                    header_size (u16, 64)
12      4                    section_count (u32)
16      8                    file_length (u64)
24      8                    directory_offset (u64, 64)
32      4                    directory_length (u32, section_count * 32)
36      4                    header_crc32 (u32)
40      8                    reserved0 (0)
48      8                    reserved1 (0)
56      8                    reserved2 (0)
64      directory_length      section entries
...     ...                  sections, 8-byte aligned
```

`header_crc32` covers bytes `0..35` (magic through `directory_length`). It uses
the same IEEE CRC-32 as `MYCD3`.

### 2.1 Directory entry

```text
offset  size  field
0       4     section_id (u32)
4       4     flags (u32)
8       8     offset (u64)
16      8     length (u64)
24      4     crc32 (u32)
28      4     reserved (0)
```

Directory rules:

- entries are sorted by ascending, unique `section_id`;
- `offset >= 64 + directory_length`, aligned to 8; `offset + length <= file_length`;
- sections do not overlap, except a zero-length section may share an offset with the next;
- `file_length` is exact (no trailing bytes); `crc32` covers exactly `length` bytes at `offset`.

## 3. Section ids

| Id | Name | Required | Contents |
| ---: | --- | --- | --- |
| 1 | `manifest` | yes | canonical JSON, UTF-8, uncompressed |
| 2 | `record_index` | yes | `(count + 1)` entries of `u64 key_offset`, `u64 payload_offset` |
| 3 | `key_blob` | yes | concatenated UTF-8 keys |
| 4 | `payload_blob` | yes | concatenated canonical JSON payloads |
| 5 | `codes` | yes | `count * code_nbytes` raw packed codes |
| 6 | `lane_spec` | no | canonical JSON `LaneSpec` |
| 7-255 | reserved | no | must be ignored by a v1 reader |
| 256 | `payload_index` | no | binary `MYPI` payload index state |
| 257+ | application | no | private extensions |

`record_index` offsets are relative to `key_blob`/`payload_blob`, not the file. The
sentinel at `count` gives end offsets; a zero-record file has one 16-byte entry with
both zero. A record's code is at `codes.offset + index * code_nbytes` (fixed width).

## 4. Manifest

The `manifest` section is canonical JSON:

```json
{
  "code_nbytes": 93,
  "codec": "packed-residual-e8",
  "codec_descriptor": {
    "digest": "<sha256 of canonical params>",
    "id": "packed-residual-e8",
    "params": {
      "base_bits": 6,
      "base_mask": 63,
      "base_nbytes": 49,
      "base_offset": 32,
      "code_nbytes": 93,
      "dim": 64,
      "residual_bits": 5,
      "residual_mask": 31,
      "residual_nbytes": 40,
      "residual_offset": 16
    },
    "version": 1
  },
  "content_hash": "<sha256>",
  "count": 128,
  "dim": 64,
  "format": "mycelium-snapshot",
  "metric": "l2",
  "version": 4
}
```

Codec-specific fields match `MYCS3`; see [MYCS3 and MYCS4 portable snapshots](/mycelium/format-portable#35-packed-residual-e8-manifest-fields).

`codec_descriptor` is optional and additive: codec id, version, decode params, and
SHA-256 of canonical params. `codec` stays the dispatch id; readers reject a
mismatch or unknown id, while a legacy `MYCS4` without the descriptor stays
readable through `codec`.

`content_hash` is `SHA-256(canonical_json(manifest_without_content_hash_and_volatile_fields))`.
Volatile `created` and `updated` are excluded from the hash and byte-identity
comparisons; a conformance writer omits them. `codes_sha256` may be added when
the codes section is too large to verify in one pass; `content_hash` covers it.

## 5. Read paths

### Full read

1. Read the 64-byte header; validate magic, version, size, and header CRC.
2. Read the directory; validate ids, alignment, bounds, and overlap.
3. Read each required section; verify its CRC.
4. Parse the manifest; verify `content_hash`, count/code-width, and codec descriptor.
5. Decode codes through the codec named by the manifest.

### One-record read

1. Read the header and directory; fetch the two 16-byte `record_index` entries
   at `index` and `index + 1`.
2. Fetch the key, payload, and code ranges from `key_blob`, `payload_blob`, and `codes`.
3. Verify the record-index bounds and, optionally, the section CRCs.

A browser can use `Range` requests; a serverless function its storage API; a local reader memory-maps the whole file.

## 6. Integrity and versioning

- Reject an unknown `header_version`, required flag, unsorted/overlapping directory,
  unaligned offset, section past `file_length`, or CRC mismatch; also an unknown
  codec id, unsupported descriptor version, digest mismatch, or descriptor/manifest
  disagreement.
- Flags are additive: bit 0 reserves a compressed manifest, bit 1 compressed codes;
  a v1 reader rejects an unknown set bit.
- `MYCS4` readers accept `MYCS1`, `MYCS2`, and `MYCS3` via the legacy path;
  `MYCS3` readers reject `MYCS4`.
- Writers may emit `MYCS3` with `--format mycs3`. The default moves to `MYCS4` only
  after the conformance harness and both readers pass. No in-place conversion:
  export, verify, then replace.

## 7. Compatibility and migration

| Reader | `MYCS1` | `MYCS2` | `MYCS3` | `MYCS4` |
| --- | --- | --- | --- | --- |
| Python `read_snapshot` / `load_portable` | yes | yes | yes | yes |
| Node `MyceliumSnapshot.load` | yes | yes | yes | yes |
| `MYCS3`-only reader (contract) | yes | yes | yes | reject |

The v1 implementation uses `mycelium.portable4.parse_snapshot()`/`read_record()`,
plus Node `parseMycs4()`/`readMycs4Record()`. `mycelium.portable.read_snapshot()`,
`mycelium.portable_reader.load_portable()`, and `MyceliumSnapshot.load()` accept `MYCS4`;
`MYCS3` stays the default.

## 8. Acceptance tests

- Header and directory parse from a fixture with exact offsets and lengths.
- A one-byte mutation in the header, directory, manifest, record index, key, payload,
  or codes fails CRC or content hash. Offsets past file end, overlapping sections,
  and missing required sections are rejected.
- A zero-record file has one sentinel index entry and empty blobs.
- A full read and one-record range read return the same key, payload, vector, and
  code; Python, Node, and the browser emit the same code bytes for a `LaneSpec`.
- Equivalent `MYCS3`/`MYCS4` fixtures decode to the same keys, payloads, vectors, and
  top-k; a `MYCS3`-only reader rejects `MYCS4` with a clear error.

## 9. v1 freeze (ADR-55)

`MYCS4` version 1 is frozen: payloads are canonical JSON; `record_index` stores
offsets only (a v2 may add lengths); `codes` are uncompressed by default; and
`lane_spec` is optional because the manifest carries codec parameters. The 64-byte
header holds fields in bytes 0-35, CRC-32 in bytes 36-39, and a validated zero field
in bytes 40-63. Checksums are per section, not per record; `verify=True` is the
whole-section integrity path. `MYCS3` stays the default, and IVF list locality is
not in v1; a future revision may add opt-in CSR `offsets`/`ids` without changing bytes.
