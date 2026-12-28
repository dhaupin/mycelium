---
permalink: format
layout: default
title: "Mycelium byte formats"
description: "Status: format freeze (T140), 2026-12-14. Scope: the bytes shared by Python, Node, and the browser codec."
---

# Mycelium byte formats

**Status:** format freeze (T140), 2026-12-14 **Scope:** the bytes shared by Python, Node, and
the browser codec. **Related:** [DB.md](/mycelium/db), [PACKAGE.md](/mycelium/package),
[SUCCESSION.md](/mycelium/succession), [SHARDING.md](/mycelium/sharding),
[BROWSER_COMPUTE.md](/mycelium/browser-compute), [FORMAT_PLAN.md](/mycelium/format-plan),
[PRD_ENGINE.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_ENGINE.md), [conformance
README](https://github.com/dhaupin/mycelium/blob/main/experiments/conformance/README.md),
[format-boundary
audit](https://github.com/dhaupin/mycelium/blob/main/labs/reports/e1-format-boundary-audit.md)

> **Naming note:** `MYCS3` here is **Mycelium Snapshot v3**, the portable snapshot format, not NOAA's **Multi-Year CORS Solution 3** (also MYCS3), a geodetic product. See [LEGAL.md](https://github.com/dhaupin/mycelium/blob/main/LEGAL.md).

This document is the contract the conformance harness checks; if code and document disagree, the
code is wrong until the format is deliberately revised. Run `python -m experiments.conformance`
for the current verdict.

A portable handle opened with `open_portable` can repackage in place with
`db.export_portable(out, format="mycs4")`, converting `MYCS3` and `MYCS4` in either direction
without a writable copy. With a fixed `created` timestamp the `MYCS3` round trip is
byte-identical (T321-SQL-ZHZ03).

## 1. Rules

- All integers are unsigned little-endian unless stated otherwise.
- All floating-point values are IEEE-754 binary32 little-endian unless stated
  otherwise.
- Text is UTF-8. JSON is UTF-8 without a byte-order mark.
- Bit fields are packed least-significant bit first into a little-endian
  integer, then written as little-endian bytes. Unused high bits in the last
  byte are zero.
- A reader must reject truncation, trailing bytes, an unknown version, an
  unknown codec, a count/length mismatch, and a checksum mismatch.
- A reader must not infer a codec from the file name. The manifest names it.
- A writer must not change an existing format in place. A new layout gets a new
  magic or a new explicit version field.
- Checksums detect corruption, not authorship. They are not signatures.

### What "byte-identical" means

For `MYCS3` the whole file is not deterministic today: `created`/`updated` timestamps and zlib
compression make bytes vary with the zlib implementation. The conformance contract separates:

| Surface | Byte-identical rule |
| --- | --- |
| packed codec output | exact code bytes |
| `MYCS3` codes section | exact concatenated code bytes |
| `MYCS3` manifest content | parsed JSON content; exact manifest bytes are producer-specific |
| `MYCD3` record | exact frame bytes including CRC |
| receipt id | exact canonical JSON and SHA-256 prefix |
| lane id / spec hash | exact canonical JSON and SHA-256 |
| shard spec hash / routing | exact canonical JSON, SHA-256, and integer routing |
| `MYCS4` | exact section bytes and directory |

The harness must also prove that a one-byte mutation in each covered surface is detected or
changes the compared output. It does not yet compare canonical JSON across runtimes; see section
8.

## 2. Version matrix

| Magic | Meaning | Manifest | Codes | Integrity |
| --- | --- | --- | --- | --- |
| `MYCS1\n` | legacy portable snapshot | raw JSON | raw | none |
| `MYCS2\n` | compressed portable snapshot | zlib JSON | raw | none |
| `MYCS3\n` | current portable snapshot | zlib JSON | raw | SHA-256 trailer |
| `MYCS4\n` | section-directory portable snapshot | plain JSON section | raw sections | header + per-section CRC-32, manifest SHA-256 |
| `MYCD1\n` | legacy delta journal | - | - | none |
| `MYCD2\n` | compressed-era delta journal | - | - | CRC32 per record |
| `MYCD3\n` | current delta journal | - | - | CRC32 per record |
| `MYCW1\n` | legacy native WAL | - | - | none |
| `MYCW2\n` | current native WAL | - | - | CRC-32 per frame |

`MYCS4` is implemented in `mycelium/portable4.py` and read by Python and Node;
`mycelium/remote.py` is the bounded HTTP reader ([REMOTE.md](/mycelium/remote)). Detailed
layout: [FORMAT_PLAN.md](/mycelium/format-plan).

## 3. `MYCS3` portable snapshot

### 3.1 Layout

```text
offset  size                 field
0       6                    magic "MYCS3\n"
6       4                    manifest_length (u32 LE)
10      manifest_length      manifest bytes (zlib deflate)
...     4                    codes_length (u32 LE)
...     codes_length         concatenated fixed-width codes
...     32                   SHA-256 digest
```

The digest is:

```text
SHA-256(bytes from offset 6 through the end of the codes section)
```

The range includes both length fields, compressed manifest, and codes, not the digest. `MYCS3`
requires exactly 32 trailing bytes after the codes; extra bytes are an error. `MYCS2` is this
layout without the digest; `MYCS1` uses an uncompressed JSON manifest with no digest. All three
share the two length fields and little-endian integers.

### 3.2 Manifest

The manifest is a JSON object; the current writer emits these fields:

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `format` | string | yes | `"mycelium-snapshot"` |
| `version` | integer | yes | `2` for `MYCS3`; `4` for `MYCS4` |
| `created` | string | no | ISO-8601 timestamp; volatile |
| `updated` | string | no | ISO-8601 timestamp; volatile |
| `dim` | integer | yes | vector dimension |
| `count` | integer | yes | record count |
| `metric` | string | yes | `"l2"` today |
| `codec` | string | yes | `"packed-d4"`, `"packed-e8"`, `"packed-residual-e8"`, or a pilot: `"scalar-int8"`, `"packed-residual-e8-hp"`, or `"packed-residual-e8-e8"` |
| `codec_descriptor` | object | no | new `MYCS4` only: `{id, version, params, digest}`; absent in `MYCS3` and legacy `MYCS4` |
| `lane_visibility` | string | no | `"public"` (default) or `"private"` |
| `keys` | array of strings | yes | one key per record, in record order |
| `payloads` | array | yes | one JSON value per record, in record order |
| `code_nbytes` | integer | yes | bytes per packed code |
| `lane` | object | no | the lane that made these codes: `spec`, `kernel`, `dim`, `block`, `base_bits`, `residual_bits`, `fit`, `packing`, `codec`, `lane_id`, `spec_hash` ([LANE_RECEIPT.md](/mycelium/lane-receipt)) |
| `space` | string or null | no | opaque caller-supplied vector-space id; absent means unrecorded, never "matches" |
| `fit_generation` | integer | no | monotonic refit counter; absent means generation 0 |
| `fit_sha256` | string | no | SHA-256 of the float32 center/scale arrays that encoded these codes |
| `fit_basis` | string | no | `original`, `decoded`, `mixed`, or `empty`; how the fit was measured |
| `saturation` | object | no | `coordinates`, `vectors`, `total_coordinates`, `limit`, `worst_scale_ratio` for the fit that encoded these vectors |
| `reconstruction` | object or null | no | `vectors`, `rmse`, `mean_relative_l2`, `max_abs` measured against the original vectors at fit time |

`version` is the manifest schema version (`2` for `MYCS3`, `4` for `MYCS4`), not the magic
version. The receipt rows (`lane`, `space`, `fit_generation`, `fit_sha256`, `fit_basis`,
`saturation`, `reconstruction`) are optional and additive: readers ignore unknown rows, decoding
does not change, and the conformance harness accepts only these names as additions; any other
key is drift.

Validation rules:

- `count == len(keys) == len(payloads)`; `count * code_nbytes == codes_length`.
- Every key is a string; duplicate keys are invalid for a new snapshot.
- Every payload is strict JSON (`null`, booleans, strings, finite numbers,
  arrays, string-keyed objects); `NaN`/`Infinity` and non-string keys are
  rejected before a WAL or snapshot write.
- `dim` is a positive multiple of the codec block size; the `scalar-int8` pilot
  has block size one, so any positive `dim` is valid. Codec-specific fields
  below must be present and consistent.
- `codec_descriptor`, when present, must name a registered codec at descriptor
  version `1`, match the string `codec`, and carry the SHA-256 of canonical
  `params`. Params must agree with `dim`, `code_nbytes`, and any `bits`,
  `base_bits`, `residual_bits`, or `n_blocks`. Readers reject unknown ids,
  unsupported versions, digest mismatches, and descriptor/manifest disagreements.
- `lane_visibility`, when present, is `"public"` or `"private"`. A private lane
  is not exported by default; `--release-lane` (or `release_lane=True`) writes
  `"public"` after the owner publishes the codec recipe. `MYCS3` has no
  `SearchSpec`; visibility is a publication marker, not access control.

### 3.3 `packed-d4` manifest fields

`packed-d4` adds `bits` (2..8), `n_blocks = dim / 4`, `offset = 1 << (bits - 1)`, `mask = (1 <<
bits) - 1`, `code_nbytes = ceil(n_blocks * 4 * bits / 8)`, `center` (length `dim`, row-major
block centers), and `scale` (length `n_blocks`).

### 3.4 `packed-e8` manifest fields

`packed-e8` adds `bits` (base bits per coordinate, 2..8), `n_blocks = dim / 8`, `offset = 1 <<
(bits - 1)`, `mask = (1 << bits) - 1`, `code_nbytes = ceil(n_blocks * (8 * bits + 1) / 8)`,
`center` (length `dim`, row-major block centers), and `scale` (length `n_blocks`).

### 3.5 `packed-residual-e8` manifest fields

`packed-residual-e8` adds `base_bits` and `residual_bits` (each 2..8 per coordinate),
`base_nbytes = ceil(n_blocks * (8 * base_bits + 1) / 8)`, `residual_nbytes = ceil(dim *
residual_bits / 8)`, `code_nbytes = base_nbytes + residual_nbytes + 4`, `base_offset = 1 <<
(base_bits - 1)`, `residual_offset = 1 << (residual_bits - 1)`, `base_mask = (1 << base_bits) -
1`, `residual_mask = (1 << residual_bits) - 1`, `base_center` (length `dim`), and `base_scale`
(length `n_blocks`).

The four trailing bytes are the residual scale as a little-endian float32.

### 3.6 `scalar-int8` manifest fields (pilot)

`scalar-int8` sets `bits = 8`, `n_blocks = code_nbytes = dim`, `fit = "per-dim-center-scale"`,
`packing = "byte-per-dimension"`, and `center`/`scale` arrays of length `dim`. It is a registry
pilot, not a default lane ([CODECS.md](/mycelium/codecs)), using the same `MYCS3` compact code
slot; a reader dispatches on `codec` and validates `code_nbytes == dim`.

### 3.7 `MYCS4` section-directory snapshot

`MYCS4` keeps the same manifest fields and packed code bytes as `MYCS3`, but replaces the two
length-prefixed blobs with a fixed header and a directory of independently checksummed sections.
Bounded HTTP reads fetch the header, directory, manifest, and only the index/key/payload/code
ranges needed.

```text
0       6    magic "MYCS4\n"
6       2    header_version (u16, 1)
8       2    flags (u16, 0)
10      2    header_size (u16, 64)
12      4    section_count (u32)
16      8    file_length (u64)
24      8    directory_offset (u64, 64)
32      4    directory_length (u32, section_count * 32)
36      4    header_crc32 over bytes 0..35
40      24   reserved (zero)
64      ...  directory entries, then 8-byte-aligned sections
```

Each 32-byte directory entry is `<section_id u32, flags u32, offset u64, length u64, crc32 u32,
reserved u32>`. Entries are sorted by id and sections may not overlap. Required sections are
`manifest` (1), `record_index` (2), `key_blob` (3), `payload_blob` (4), and `codes` (5);
optional `lane_spec` (6) and `payload_index` (256) carry the lane spec and the binary `MYPI`
payload index ([filters](/mycelium/filters)); readers ignore sections they do not need.

`record_index` stores `(count + 1)` pairs of `u64 key_offset` and `u64 payload_offset`, relative
to their blobs. A record's code is at `codes.offset + index * code_nbytes`. The manifest carries
a `content_hash` over canonical JSON without `content_hash`, `created`, or `updated`. Canonical
numbers use 17 fractional digits in normalized exponential form so Python and Node produce the
same hash.

Python exposes `mycelium.portable4.RangeSource`, `FileRangeSource`, `BytesRangeSource`, and
`read_record()`; Node exposes `parseMycs4()` and `readMycs4Record()` for one-record bounded
reads.

#### Codec descriptor

A `MYCS4` writer adds a `codec_descriptor` object to the manifest:

```json
{"id": "packed-residual-e8", "version": 1,
 "params": {"base_bits": 6, "base_mask": 63, "base_nbytes": 49, "base_offset": 32,
            "code_nbytes": 93, "dim": 64, "residual_bits": 5, "residual_mask": 31,
            "residual_nbytes": 40, "residual_offset": 16},
 "digest": "<sha256 of canonical params>"}
```

`params` holds decode parameters, not fit arrays (`center`/`scale`/ `base_center`/`base_scale`
stay separate). The digest uses the same canonical JSON as `content_hash`, so Python and Node
agree on the 17-digit form.

`codec` stays the dispatch id; readers resolve it and the descriptor id, require agreement, and
reject unknown ids. `MYCS3` has no descriptor, and old `MYCS4` files without one remain readable
through `codec`. Python exposes `codec_descriptor()` and `validate_codec_descriptor()`; Node
exposes `validateCodecDescriptor()` and `normalizeCodecId()`.

`MYCS3` remains the default writer; `export_portable(..., format="mycs4")` and `mycelium export
--format mycs4` opt in. A `MYCS3`-only reader rejects `MYCS4` as an unsupported version; current
Python and Node readers accept `MYCS1` through `MYCS4`.

### 3.8 Compatibility

- A `MYCS3` reader accepts `MYCS1`, `MYCS2`, and `MYCS3`; a `MYCS2` reader
  rejects an unknown magic, including `MYCS3`.
- A writer emits `MYCS1`/`MYCS2` only through an explicit compatibility flag.
- A `MYCS4` reader may accept `MYCS3`; a `MYCS3`-only reader rejects `MYCS4`
  with a clear unsupported-version error.
- Files are never mutated to upgrade. Conversion is export plus import (or
  repackaging an open portable handle); in-place file edits are not allowed.

### 3.9 Malformed input

Readers treat malformed bytes as input errors, not crashes:

- `MYCS1`-`MYCS4` reject a bad magic, truncated length prefix, invalid zlib,
  invalid JSON/UTF-8, checksum/CRC mismatch, unknown codec, duplicate key, and
  out-of-range `dim`, `count`, or `code_nbytes`. `MYCS3`/`MYCS4` validate
  `keys`/`payloads` against `count` and codes length against
  `count * code_nbytes` before decoding.
- `MYCD1`-`MYCD3` validate the operation byte, record lengths, CRC, UTF-8 key,
  and JSON payload per record. Duplicate delta keys are allowed; replay is
  last-write-wins.
- Format readers raise `ValueError` and never leak `struct.error`,
  `zlib.error`, `UnicodeDecodeError`, `IndexError`, or a partial snapshot.
  `tests/test_format_hardening.py` is the fixed-seed negative and fuzz harness.

## 4. Packed codecs

### 4.1 D4 lattice

`D4 = {x in Z^4 : sum(x) is even}`. Nearest-point decoding:

1. Round each coordinate to the nearest integer using round-half-to-even.
2. If the integer sum is even, that is the point.
3. Otherwise choose the coordinate with the largest absolute rounding deviation.
   Move it one step away from the input: add 1 when the input is at or above
   the rounded value, otherwise subtract 1.

`PackedD4Codec`:

- `n_blocks = dim / 4`; `limit = 2^(bits - 1) - 1`; `offset = 2^(bits - 1)`
- `bits_per_vector = n_blocks * 4 * bits`; `nbytes = ceil(bits_per_vector / 8)`

Encoding per block:

```text
scaled = (block - center[block]) / scale[block]
point  = nearest_d4(scaled)
point  = clip(point, -limit, limit)
if sum(point) is odd:
    i = argmax(abs(point))
    if point[i] > -limit: point[i] -= 1
    else:                 point[i] += 1
write point[i] + offset in bits, LSB-first
```

Decoding reverses the bit reads:

```text
value = read_bits(bits) - offset
decoded = value * scale[block] + center[block * 4 + i]
```

`scale` is one value per 4D block. `center` is one value per coordinate.

### 4.2 E8 lattice

`E8 = D8 union (D8 + (1/2, ..., 1/2))`. Nearest-point decoding:

1. Decode the point against D8: round each coordinate half-to-even, and if the
   sum is odd, move the coordinate with the largest absolute deviation one step
   away from the input.
2. Decode `point - 0.5` against D8, then add `0.5` back.
3. Choose the closer of the integer and half-integer candidates. Ties go to the
   integer candidate.

`PackedE8Codec` base:

- `n_blocks = dim / 8`; `limit = 2^(base_bits - 1) - 1`; `base_offset = 2^(base_bits - 1)`
- `bits_per_block = 8 * base_bits + 1`; `base_nbytes = ceil(n_blocks * bits_per_block / 8)`

Encoding per block:

```text
scaled = (block - base_center[block]) / base_scale[block]
point  = nearest_e8(scaled)
parity = 1 if any coordinate is half-integer else 0
units  = floor(point)
units  = clip(units, -limit, limit)
if sum(units) is odd:
    for i in descending abs(units):
        if units[i] < limit:  units[i] += 1; break
        if units[i] > -limit: units[i] -= 1; break
write units[i] + base_offset in base_bits, then parity as 1 bit
```

Decoding:

```text
units[i] = read_bits(base_bits) - base_offset
parity   = read_bits(1)
decoded  = (units[i] + parity * 0.5) * base_scale[block] + base_center[block * 8 + i]
```

The standalone `packed-e8` codec is exactly this base section. Its manifest uses
`center`/`scale` and `bits`; the code length is `ceil(n_blocks * (8 * bits + 1) / 8)`.

`PackedResidualE8Codec` adds a per-vector residual:

```text
base_code = encode_base(vector)
base      = decode_base(base_code)
residual  = vector - base
scale     = max(max(abs(residual)) / residual_limit, 1e-12)
quantized = clip(rint(residual / scale), -residual_limit - 1, residual_limit)
```

`residual_limit = 2^(residual_bits - 1) - 1`. The base code is a whole `base_nbytes`-byte
section; when `n_blocks * (8 * base_bits + 1)` is not a multiple of 8, the unused high bits of
the last base byte are zero. The quantized residual values are written as `quantized +
residual_offset` in `residual_bits`, starting at bit `base_nbytes * 8`, not at the last used
base bit. The float32 residual scale follows the residual bits at byte offset `base_nbytes +
residual_nbytes`.

Full code length:

```text
residual_nbytes = ceil(dim * residual_bits / 8)
code_nbytes     = base_nbytes + residual_nbytes + 4
```

### 4.2.1 High-recall residual E8 codecs

Two opt-in codecs extend the same base E8 fit at 2-16 residual bits per coordinate:

- `packed-residual-e8-hp`: scalar residual at `residual_bits` per coordinate;
  `residual_nbytes = ceil(dim * residual_bits / 8)` and
  `code_nbytes = base_nbytes + residual_nbytes + 4`, matching
  `packed-residual-e8`. The residual scale is rounded to float32 before
  quantization and stored as a little-endian float32 trailer.
- `packed-residual-e8-e8`: E8 lattice residual per 8D block with one
  parity/half bit; `residual_nbytes = ceil((dim / 8) * (8 * residual_bits + 1) / 8)`
  and `code_nbytes = base_nbytes + residual_nbytes + 4`.

Both manifests carry `codec`, `dim`, `base_bits`, `residual_bits`, `residual_mode` (`scalar` or
`e8`), `n_blocks`, `base_nbytes`, `residual_nbytes`, `code_nbytes`, `base_offset`,
`residual_offset`, `base_mask`, `residual_mask`, `base_center`, and `base_scale`. Invalid bit
widths, mode/codec mismatches, bad block counts, wrong widths, or mismatched masks fail closed.

### 4.3 Rounding and parity rules

- Round-half-to-even is required for D4, D8, and residual quantization.
- Python uses `numpy.rint`; Node and the browser use the explicit `roundEven`
  helper. They must agree on exact halves.
- `floor` is required for E8 base units, not truncation toward zero.
- The parity repair loop is part of the format. It must use the same descending
  absolute-value order and the same first-eligible-coordinate rule in every
  language.
- Non-finite inputs (`NaN`, `+Inf`, `-Inf`) must be rejected before encoding.

### 4.4 Lane ids

A lane id is one of:

```text
d4.v1.d<dim>.b4.q<base_bits>
e8.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
e8-hp.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
e8-e8.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
```

`e8` residual bits are 2-8; `e8-hp` and `e8-e8` residual bits are 2-16. All three residual
kernels append `.r<residual_bits>` to the lane id.

An experimental transform appends one versioned tag:

```text
...t<transform_spec>-<transform>-s<seed>
```

Examples: `d4.v1.d64.b4.q6`, `e8.v1.d64.b8.q7.r5`, `d4.v1.d64.b4.q6.t1-hadamard-s123`.

The transform is a lane preprocessing step, not a codec or container change. `hadamard` works on
any even lane dimension; the FWHT runs in contiguous blocks of the largest power-of-two divisor
(64 for d64, 8 for d72, 128 for d384), so block-diagonal orthogonality preserves distances. The
matrix comes from the seed; only seed and transform version are stored. Identity lanes keep
their ids and hashes.

The `LaneSpec` canonical object is:

```json
{"base_bits": 6, "block": 8, "dim": 64, "fit": "per-block-center-scale",
 "kernel": "e8", "packing": "little-endian-contiguous", "residual_bits": 5, "spec": 1}
```

Non-identity lanes add `transform`, `transform_seed`, and `transform_spec`. `spec_hash` is
`SHA-256(canonical_json(spec))` in lowercase hex. `lane_id` derives from `kernel`, `spec`,
`dim`, `block`, `base_bits`, `residual_bits`, and the transform tag when present; `fit`,
`packing`, and transform metadata are in the hash.

## 5. `MYCD3` delta journal

### 5.1 Layout

```text
magic "MYCD3\n" (6 bytes)
record*
```

Each `MYCD3` record:

```text
u8       op            1 = put, 2 = delete
u16      key_length
u32      payload_length
u32      dim
bytes    key           UTF-8, key_length bytes
bytes    payload       UTF-8 JSON, payload_length bytes; empty for delete
bytes    vector        dim * float32 LE; empty for delete
u32      crc32         IEEE CRC-32 over header + key + payload + vector
```

CRC-32 uses polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, and final XOR `0xFFFFFFFF` (the
same result as zlib/`binascii.crc32`). It covers the record from the `op` byte through the last
vector byte, not the CRC field itself.

### 5.2 Legacy variants

| Magic | Header | CRC |
| --- | --- | --- |
| `MYCD1\n` | `u16 key_length`, `u32 payload_length`, `u32 dim` | no |
| `MYCD2\n` | same 10-byte header, always a put | yes |
| `MYCD3\n` | 11-byte header with `op` | yes |

A `MYCD3` reader may read `MYCD1`/`MYCD2`. A writer must not append a new record to a legacy
journal; it must compact first.

### 5.3 Replay

Replay is last-operation-wins per key:

1. Remove every base record whose key has any tombstone.
2. Apply puts in journal order: a put after the last tombstone is present; a
   put before it is absent.
3. Base records keep their order; new puts append in journal order. A repeated
   put replaces in place; a put after a delete appends. A delete stores no
   vector or payload.

Readers reject a put whose vector dimension mismatches the base snapshot, a truncated record, an
unknown operation, or a CRC mismatch.

Readers report `duplicates` (distinct repeated keys) and `duplicate_records` (extra records) for
repeated keys; replay keeps the last operation. The append-only layout is mergeable across git
branches with the driver in [GIT_DELTA.md](/mycelium/git-delta).

## 6. Native snapshots and WAL (host-owned)

The shared core owns bytes, not files. These formats stay in the host:

### 6.1 `.myc` snapshot

The native Python snapshot is a `numpy.savez_compressed` archive:

- `meta`: JSON string with dim, count, space, metric, index/index modes, compact
  codec and bits, keys, payloads, `vector_dtype`, `lane_visibility`,
  `persist_index`/`persist_q8`, index options, and the compact fit receipt
  (`fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, `reconstruction`);
- `index_meta`: JSON string for serialized index metadata;
- `vectors`: `float32`/`float64` `(N, dim)` when non-compact, matching
  `meta.vector_dtype`; `codes`: `uint8` `(N, code_nbytes)` when compact;
- `compact_center`, `compact_scale`: `float32` fit arrays. The codec fits at
  that precision, so live codes reload identically and `fit_sha256` does not
  move;
- optional `idx_*` index arrays and `payload_index` (`uint8` binary `MYPI`
  state).

This is a Python persistence format, not a portable cross-language contract; its ZIP metadata is
not byte-stable. Do not use it as a conformance vector.

### 6.2 `MYCW2` WAL

```text
magic "MYCW2\n" (6 bytes)
frame*
frame = u32 body_length (LE) + u32 crc32(body) (LE) + body
```

`crc32` is the standard zlib CRC-32 of the body bytes. A mismatch is a damaged frame: a writable
reader truncates from that frame, reports `reason: "checksum"` in the repair record, and does
not replay later frames. A read-only reader reports the same damage with `deferred: true` and
leaves the file untouched.

Legacy `MYCW1` logs use `frame = u32 body_length + body` with no checksum and remain readable.
The next append rewrites the whole log as `MYCW2` so existing records gain checksums. A legacy
JSON-lines WAL stays JSON when appended. A pre-`MYCW2` binary cannot read the new magic, so
flush before downgrading a database with a non-empty WAL.

The first body byte is the operation:

| Op | Name | Body after the op byte |
| ---: | --- | --- |
| 1 | put | key, payload, vector |
| 2 | put_many | `u32 count`, then count x (key, payload, vector) |
| 3 | delete | key |
| 4 | put_code | key, payload, code |
| 5 | put_many_code | `u32 count`, then count x (key, payload, code) |
| 6 | delete_many | `u32 count`, then count x key |
| 7 | batch | `u32 count`, then count x item |

Primitives:

- key = `u16 length` + UTF-8 bytes
- payload = `u32 length` + UTF-8 JSON
- vector = `u16 dim` + `dim * float32 LE`
- code = `u16 length` + raw bytes

Writable repair truncates a torn tail or checksum mismatch; a failed append restores its
previous length before returning the error. Never append after a partial frame. WAL framing and
replay stay in the host, not the shared core.

## 7. Shard manifests

### 7.1 Key routing

```text
shard = int.from_bytes(SHA-256(UTF-8(key))[:8], "big") % shard_count
```

This is storage routing, not vector-space partitioning.

### 7.2 Native manifest

Schema `mycelium-shard-manifest@1`:

```json
{
  "schema": "mycelium-shard-manifest@1",
  "spec": {
    "schema": "mycelium-shard@1",
    "spec": 1,
    "dim": 64,
    "shards": 4,
    "key_hash": "sha256"
  },
  "spec_hash": "<sha256 of canonical spec>",
  "storage": {"index": "flat", "compact": true, "compact_codec": "packed-residual-e8", "compact_bits": 6, "residual_bits": 5},
  "shards": [
    {"id": 0, "file": "shard-000.myc", "count": 128, "sha256": "<file digest>"}
  ]
}
```

`shard` entries must be contiguous, ordered by `id`, unique by `file`, and present on disk with
a matching SHA-256 and count. Every key in a shard must route to that shard.

### 7.3 Portable manifest

Schema `mycelium-shard-portable@1` adds `version: 1`, `dim`, `shard_count`, `format` (`mycs3` or
`mycs4`), `lane_visibility`, `lane`, `space`, `storage`, and per-shard `id`, `file`, `count`,
`sha256`, `codec`, `code_nbytes`, `lane_id`, and `spec_hash`. A shard file is a normal `MYCS3`
snapshot by default, or `MYCS4` when exported with `format="mycs4"`. The top manifest's routing
`spec_hash` and each shard's SHA-256 are verified before decoding; readers compare every shard's
lane block and space with the top manifest and with each other, and reject mismatches. Missing
`lane`/`space` means unrecorded, not a wildcard, so older manifests stay readable.

## 8. Canonical JSON

Canonical JSON is used where a hash must be stable:

- browser receipt ids (`web/functions/api/lanes/receipts.js`);
- `LaneSpec.spec_hash()`;
- `ShardSpec.spec_hash()`;
- succession fingerprints (`mycelium/store/succession.py`).

Rules:

- object keys sorted ascending by Unicode code point;
- no whitespace between tokens;
- arrays preserve order;
- strings use JSON escaping;
- numbers are finite JSON numbers; `NaN` and infinities are invalid;
- `null` is allowed;
- UTF-8 without a BOM.

Python uses `json.dumps(value, sort_keys=True, separators=(",", ":"))`; the JavaScript receipt
helper recursively sorts `Object.keys(value)` and calls `JSON.stringify` on scalars. They
differ:

| value | Python | JavaScript |
| --- | --- | --- |
| `{"mse": 1.0}` | `{"mse":1.0}` | `{"mse":1}` |
| `{"x": 1e-7}` | `{"x":1e-07}` | `{"x":1e-7}` |
| `{"s": "café"}` | `{"s":"caf\u00e9"}` | `{"s":"café"}` |
| `{"n": NaN}` | `{"n":NaN}` (invalid JSON) | `{"n":null}` |

Lane and shard specs contain only integers and ASCII strings, so their hashes are stable today.
Receipts with floats, non-ASCII labels, or `-0` stay runtime-local until both runtimes share one
canonicalizer. Do not compare a Python `spec_hash` with a JavaScript receipt id, or add a
float/non-ASCII field to a canonical object without a shared fixture. RFC 8785 JCS or a
documented Python subset is the planned fix.

## 9. Operations that must be byte-identical

Byte-identical: D4 encode (packed code bytes) and decode (float64 vector after fixed
arithmetic); E8 base encode (bytes with parity bits), residual encode (full bytes with float32
scale), and decode (float64 vector); `LaneSpec` (canonical JSON, lane id, spec hash); `MYCS3`
codes (concatenated bytes) and manifest (parsed content; exact bytes are per producer); `MYCD3`
put frame (header + key + payload + vector + CRC) and delete frame (header + key + CRC); receipt
id (canonical JSON + first 32 SHA-256 hex chars); shard routing (index for fixed key/count);
shard spec (canonical JSON + spec hash); `MYCS4` sections (section bytes + directory).

Not byte-identical today:

- compressed manifest bytes across zlib implementations;
- `created`/`updated` timestamps;
- native `.myc` ZIP archives;
- index internals (IVF state, graph state);
- any host filesystem metadata.

For canonical export, `export_snapshot(..., sort_keys=True, timestamps=False)` orders records by
key and omits `created`; two stores with the same keys, payloads, codes, and fit produce the
same bytes on one zlib implementation. For a base merge, take either compacted side, replay
merged deltas, and re-export canonically; both sides agree without choosing a binary.

## 10. Golden vectors

Reuse these artifacts before adding fixtures:

| Artifact | What it proves |
| --- | --- |
| `experiments/conformance/golden/` | D4/E8 `MYCS3` and `MYCD3` corpus; 185 parity checks across Python, Node, and the browser |
| `labs/reports/conformance_phase0.json` | committed conformance receipt; the test fails if a live run differs |
| `labs/data/codec_golden/packed_e8.json` | non-64D E8 residual code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_e8_base.json` | non-64D base-E8 code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_residual_e8_hp.json` | high-recall scalar-residual code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_residual_e8_e8.json` | high-recall E8-residual code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_e8_base.mycs` | a base-E8 `MYCS3` snapshot read by Node |
| `labs/reports/e1-format-boundary-audit.md` | mutation matrix, observed reader behavior, and open gaps |
| `labs/data/browser_receipt_example.json` | canonical receipt id `05ed38b125fee61a5fd7bd87a672714e` |
| `labs/data/lane_node_conformance.json` | E8 7+5, 101 B/code, 256 records, Node top-1 |
| `labs/data/lane_scores.jsonl` | lane ids and measured lane rows |
| `labs/data/lane_promotion_vote.json` | lane ids used by the promotion packet |
| `labs/data/succession_report.json` | generation labels, codecs, counts, checksums |
| `labs/data/succession_real_report.json` | real-corpus succession results |
| `tests/lane_receipts.test.mjs` | canonical receipt hash and normalization |
| `tests/test_lane_node_conformance.py` | Node 7+5 read contract |
| `tests/test_portable.py` | `MYCS1`/`MYCS2`/`MYCS3` read/write/checksum |
| `tests/test_portable4.py`, `tests/portable4_node.test.mjs` | `MYCS4` sections, record ranges, and Python/Node parity |
| `tests/test_portable_shards.py` | portable shard manifest and checksums |
| `tests/test_succession_break.py` | truncation, trailing bytes, tamper, rollback |

New fixtures must be small, deterministic, and checked in. Do not commit a large generated
snapshot when a seed and a short vector list reproduce it.

## 11. Known gaps

Phase 0 findings; closed entries have tests, the rest stay open or out of scope:

1. `MYCS3` has no section directory (ranged reads need the full manifest), its
   compressed manifest makes whole-file bytes unstable across zlib versions,
   and its single trailer gives no per-section checksum.
2. Legacy `MYCW1` logs have no per-frame CRC; the writer rewrites them as
   `MYCW2` on the next append.
3. Node reads and writes all six registered codecs. Earlier releases wrote only
   the E8 family and kept `packed-d4` and `scalar-int8` read-only.
4. The Node portable shard reader does not verify key-to-shard routing; Python
   does.
5. Canonical JSON is not one function across Python and JavaScript. Integral
   floats, exponent formatting, and non-ASCII strings differ; see section 8.
6. The native `.myc` format is not a portable contract.
7. The `MYCS3` digest excludes the magic, so a one-byte magic change plus
   removal of the 32-byte trailer turns a checksummed file into an accepted
   `MYCS2` file; legacy reads need an explicit opt-in or an authenticated
   version field.
8. Closed: Python and Node validate `code_nbytes` and `base_center`/`base_scale`
   lengths against `(codec, dim, bits)` before decoding; a malformed manifest
   now raises instead of returning wrong vectors.
9. A torn `MYCD3` tail is rejected but not repairable, so one interrupted
   append makes the intact base snapshot unreadable too.
10. Python writers use native-endian `float32` in `packed.py` and `wal.py`; on
    a big-endian host they would not match the little-endian contract.
11. `MYCS3` carries manifest `"version": 2` and `MYCS4` carries `"version":
    4`; the container and manifest versions advance independently.
12. Python `LaneSpec.from_lane_id` and the JavaScript edge parser both reject
    non-canonical ids, including non-canonical transform suffixes. Keep the two
    parsers in sync when a new transform tag is added.
13. Closed: the `MYCS4` header bytes 40-63 are outside the header CRC; both
    readers require them to be zero (ADR-55), so they are reserved rather than
    unchecked padding.

Each gap needs either a test that closes it or an explicit decision that it is out of scope.
