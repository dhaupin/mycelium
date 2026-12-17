---
permalink: format-plan
layout: default
title: "MYCS4 section-directory plan"
description: "The MYCS4 section-directory plan: ranged reads, per-section CRC-32, codec descriptors, and why MYCS3 stays the default writer."
---

# `MYCS4` section-directory plan

**Status:** implemented in Python and Node for full read and one-record range;
HTTP/R2 range sources shipped (T100/T102), 2026-12-14
**Decision:** `MYCS3` stays the default writer; `MYCS4` is opt-in for ranged
reads and per-section integrity.
**Related:** [FORMAT.md](/mycelium/format), [../labs/PRD_ENGINE.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_ENGINE.md),
[../labs/PRD_FEATURES.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_FEATURES.md)

## 1. Why a new container

`MYCS3` is one compressed manifest followed by one codes blob. A reader that
wants one record must read the whole manifest and know the code offset. That is
fine for a local file and wasteful for a browser or serverless range read.

`MYCS4` adds a fixed header and a section directory with offsets and lengths.
It keeps the packed code bytes unchanged. It does not change the codec, the
lattice rules, or the lane ids.

The goals are:

- fetch the header and directory once;
- fetch one record's key, payload, and code with bounded ranges;
- verify each section independently;
- keep the format deterministic enough for a byte-level conformance harness;
- keep `MYCS3` files readable without a migration step.

Non-goals:

- replacing the native `.myc` snapshot;
- moving filesystem, locks, or WAL into the format;
- compressing sections by default;
- adding a dependency on ZIP, Parquet, or a schema library.

## 2. Layout

All integers are little-endian. All sections are 8-byte aligned; padding bytes
are zero.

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

- entries are sorted by ascending `section_id`;
- `section_id` is unique;
- `offset >= 64 + directory_length`;
- `offset` is a multiple of 8;
- `offset + length <= file_length`;
- sections do not overlap, except that a zero-length section may share an
  offset with the next section;
- `file_length` is exact; trailing bytes are invalid;
- `crc32` covers exactly `length` bytes at `offset`.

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

`record_index` is relative to `key_blob` and `payload_blob`, not to the file.
The sentinel entry at index `count` gives the end offsets. A zero-record file
has one 16-byte entry with both offsets zero.

A record's code is at `codes.offset + index * code_nbytes`. It is not indexed
separately because the code width is fixed.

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

Codec-specific fields are the same as `MYCS3`; see
[FORMAT.md](/mycelium/format#34-packed-residual-e8-manifest-fields).

`codec_descriptor` is optional and additive. It names the codec id, descriptor
version, decode params, and a SHA-256 digest of the canonical params. The
`codec` string remains the dispatch id; readers resolve both and reject a
mismatch or an unknown id. A legacy `MYCS4` file without the descriptor is still
readable through `codec`.

`content_hash` is `SHA-256(canonical_json(manifest_without_content_hash_and_volatile_fields))`.
The volatile fields are `created` and `updated`. A conformance writer omits
them. A production writer may include them, but they are excluded from the
content hash and from byte-identity comparisons.

`codes_sha256` may be added as a manifest field when the codes section is too
large to verify in one pass. It is covered by `content_hash`.

## 5. Read paths

### Full read

1. Read the 64-byte header.
2. Validate magic, version, size, and header CRC.
3. Read the directory.
4. Validate ids, alignment, bounds, and overlap.
5. Read each required section; verify its CRC.
6. Parse the manifest; verify `content_hash`, count/code-width agreement, and
   the codec descriptor when present.
7. Decode codes through the codec named by the manifest.

### One-record read

1. Read header and directory.
2. Fetch the two 16-byte `record_index` entries at `index` and `index + 1`.
3. Fetch the key range from `key_blob`.
4. Fetch the payload range from `payload_blob`.
5. Fetch `code_nbytes` from `codes`.
6. Verify the record-index bounds and, optionally, the section CRCs.

A browser can do this with `Range` requests. A serverless function can do it
with its storage API. A local reader can still memory-map the whole file.

## 6. Integrity and versioning

- A reader must reject an unknown `header_version`, an unknown required flag,
  a directory whose entries are unsorted or overlapping, a section offset that
  is not aligned, a section that exceeds `file_length`, and a CRC mismatch.
- A reader must reject an unknown codec id, an unsupported descriptor version,
  a descriptor digest mismatch, or a descriptor/manifest disagreement.
- Flags are additive. Bit 0 is reserved for a compressed manifest; bit 1 for a
  compressed codes section. A v1 reader that does not understand a set bit must
  reject the file.
- `MYCS4` readers must accept `MYCS1`, `MYCS2`, and `MYCS3` through the legacy
  path.
- `MYCS3` readers must reject `MYCS4` with an unsupported-version error.
- Writers may emit `MYCS3` with an explicit `--format mycs3` flag. The default
  can move to `MYCS4` only after the conformance harness and both readers pass.
- No in-place conversion. Export to a new file, verify, then replace.

## 7. Compatibility and migration

| Reader | `MYCS1` | `MYCS2` | `MYCS3` | `MYCS4` |
| --- | --- | --- | --- | --- |
| Python `read_snapshot` / `load_portable` | yes | yes | yes | yes |
| Node `MyceliumSnapshot.load` | yes | yes | yes | yes |
| `MYCS3`-only reader (contract) | yes | yes | yes | reject |

The v1 implementation uses `mycelium.portable4.parse_snapshot()` and
`read_record()` in Python, and `parseMycs4()` and `readMycs4Record()` in Node.
`mycelium.portable.read_snapshot()` and `load_portable()` accept `MYCS4`, and
`MyceliumSnapshot.load()` accepts it in Node. `MYCS3` stays the default writer.

## 8. Acceptance tests

- Header and directory parse from a fixture; every offset and length matches
  the expected value.
- A one-byte mutation in the header, directory, manifest, record index, key
  blob, payload blob, and codes section is detected by CRC or content hash.
- A section offset that points outside the file is rejected.
- Overlapping sections are rejected.
- A missing required section is rejected.
- A zero-record file has one sentinel index entry and empty blobs.
- A full read and a one-record range read return the same key, payload, vector,
  and code.
- Python, Node, and the browser produce the same code bytes for the same
  `LaneSpec` and input vectors.
- A `MYCS3` fixture and an equivalent `MYCS4` fixture decode to the same
  keys, payloads, vectors, and top-k.
- A `MYCS3`-only reader still rejects a `MYCS4` file with a clear error.

## 9. Design questions (v1 outcomes)

These were the open design questions before v1. Section 10 records the freeze.

1. Should `payload_blob` store canonical JSON or a length-prefixed opaque byte
   string? Canonical JSON is easier to diff and hash; opaque bytes are easier
   to preserve exactly. Recommendation: canonical JSON for v1, because payloads
   are already JSON values.
2. Should `record_index` store a payload length as well as an offset? A sentinel
   plus the next offset is enough, but a length makes a single-record read
   cheaper and catches a bad next offset. Recommendation: keep offsets only in
   v1; add lengths in v2 if measurement shows a need.
3. Should `codes` be compressed? Not by default. Compression makes ranged
   reads and byte identity harder. Use HTTP compression on the manifest and
   key/payload blobs if needed.
4. Should `lane_spec` be required? No. The manifest already carries the codec
   parameters. The optional section is for consumers that want the full
   versioned lane description without reconstructing it.
5. Should `MYCS4` be implemented before the Rust spike? Only if the browser or
   serverless read path needs it. The conformance harness can cover `MYCS3`
   first; the section plan is a design gate, not a reason to delay Phase 1.

## 10. v1 freeze (ADR-55)

`MYCS4` version 1 is frozen. The 64-byte header carries fields in bytes 0-35,
CRC-32 in bytes 36-39, and a validated zero field in bytes 40-63. Checksums are
per section, not per record; `verify=True` is the whole-section integrity path.
`MYCS3` stays the default writer. IVF list locality is not persisted in v1; a
future index revision may add opt-in CSR `offsets` and `ids` without changing
`MYCS3` or `MYCS4` bytes.
