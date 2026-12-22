---
permalink: format
layout: default
title: "Mycelium byte formats"
description: "Status: format freeze (T140), 2026-12-14. Scope: the bytes shared by Python, Node, and the browser codec."
---

# Mycelium byte formats

**Status:** format freeze (T140), 2026-12-14
**Scope:** the bytes shared by Python, Node, and the browser codec.
**Related:** [DB.md](/mycelium/db), [PACKAGE.md](/mycelium/package),
[SUCCESSION.md](/mycelium/succession), [SHARDING.md](/mycelium/sharding),
[BROWSER_COMPUTE.md](/mycelium/browser-compute), [FORMAT_PLAN.md](/mycelium/format-plan),
[../labs/PRD_ENGINE.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_ENGINE.md),
[../experiments/conformance/README.md](https://github.com/dhaupin/mycelium/blob/main/experiments/conformance/README.md),
[../labs/reports/e1-format-boundary-audit.md](https://github.com/dhaupin/mycelium/blob/main/labs/reports/e1-format-boundary-audit.md)

> **Naming note:** `MYCS3` here is **Mycelium Snapshot v3**, the portable
> snapshot format. It is not NOAA's **Multi-Year CORS Solution 3** (also
> abbreviated MYCS3), a geodetic product. See [LEGAL.md](https://github.com/dhaupin/mycelium/blob/main/LEGAL.md).

This document is the contract the conformance harness checks. If the code and
this document disagree, the code is wrong until the format is deliberately
revised. Run `python -m experiments.conformance` to see the current verdict.

A portable snapshot can be repackaged in place: `db.export_portable(out,
format="mycs4")` on a handle opened with `open_portable` rewrites the same
records from memory, so `MYCS3` and `MYCS4` convert in either direction without
a writable copy. With a fixed `created` timestamp the `MYCS3` round trip is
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

For `MYCS3` the whole file is not currently deterministic: the manifest carries
`created`/`updated` timestamps and is compressed, and the compressed bytes can
vary with the zlib implementation. The conformance contract therefore separates:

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

The harness must also prove that a one-byte mutation in each covered surface is
detected or changes the compared output. It does not yet compare canonical JSON
across runtimes; see section 8.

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

`MYCS4` is implemented in `mycelium/portable4.py` and read by the Python and
Node readers. A bounded HTTP reader is in `mycelium/remote.py`; see
[REMOTE.md](/mycelium/remote). The detailed layout is in [FORMAT_PLAN.md](/mycelium/format-plan).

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

That range includes both length fields, the compressed manifest, and the codes.
The digest itself is not hashed. `MYCS3` must have exactly 32 trailing bytes
after the codes; extra bytes are an error.

`MYCS2` is the same layout without the digest. `MYCS1` is the same layout with
an uncompressed JSON manifest and no digest. All three use the same two length
fields and little-endian integers.

### 3.2 Manifest

The manifest is a JSON object. The current writer emits these fields:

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

The `version` field is the manifest schema version, not the magic version. It
stays `2` for `MYCS3` and is `4` for `MYCS4`.

The receipt rows above (`lane`, `space`, `fit_generation`, `fit_sha256`,
`fit_basis`, `saturation`, `reconstruction`) are OPTIONAL and additive: a
producer may write them, a reader that does not know them ignores them, and
nothing about decoding changes. They carry the lane receipt
([LANE_RECEIPT.md](/mycelium/lane-receipt)). The conformance harness compares every
golden field and accepts only these names as additions;
any other extra key is drift.

Validation rules:

- `count == len(keys) == len(payloads)`.
- `count * code_nbytes == codes_length`.
- every key is a string; duplicate keys are invalid for a new snapshot.
- every payload is strict JSON: `null`, booleans, strings, finite numbers,
  arrays, and objects with string keys; `NaN`/`Infinity` and non-string keys
  are rejected before a WAL or snapshot is written.
- `dim` must be a positive multiple of the codec block size. The `scalar-int8`
  pilot has a block size of one, so any positive `dim` is valid.
- the codec-specific fields below must be present and consistent.
- `codec_descriptor`, when present, must name a registered codec, use
  descriptor version `1`, resolve to the same codec as the string `codec`, and
  carry a SHA-256 digest of its canonical `params`. The params must agree with
  `dim`, `code_nbytes`, and any `bits`, `base_bits`, `residual_bits`, or
  `n_blocks` in the manifest. Readers reject an unknown id, an unsupported
  version, a digest mismatch, or a descriptor/manifest disagreement.
- `lane_visibility`, when present, must be `"public"` or `"private"`. A private
  lane is not exported by default; `--release-lane` (or `release_lane=True` in
  Python) writes `"public"` after the owner explicitly chooses to publish the
  codec recipe. `MYCS3` does not carry a `SearchSpec` yet. Readers may decode
  either value; visibility is a publication marker, not an access-control
  mechanism.

### 3.3 `packed-d4` manifest fields

| Field | Type | Meaning |
| --- | --- | --- |
| `bits` | integer | bits per coordinate, 2..8 |
| `n_blocks` | integer | `dim / 4` |
| `offset` | integer | `1 << (bits - 1)` |
| `mask` | integer | `(1 << bits) - 1` |
| `code_nbytes` | integer | `ceil(n_blocks * 4 * bits / 8)` |
| `center` | array of numbers | length `dim`, row-major block centers |
| `scale` | array of numbers | length `n_blocks` |

### 3.4 `packed-e8` manifest fields

| Field | Type | Meaning |
| --- | --- | --- |
| `bits` | integer | base bits per coordinate, 2..8 |
| `n_blocks` | integer | `dim / 8` |
| `offset` | integer | `1 << (bits - 1)` |
| `mask` | integer | `(1 << bits) - 1` |
| `code_nbytes` | integer | `ceil(n_blocks * (8 * bits + 1) / 8)` |
| `center` | array of numbers | length `dim`, row-major block centers |
| `scale` | array of numbers | length `n_blocks` |

### 3.5 `packed-residual-e8` manifest fields

| Field | Type | Meaning |
| --- | --- | --- |
| `base_bits` | integer | base bits per coordinate, 2..8 |
| `residual_bits` | integer | residual bits per coordinate, 2..8 |
| `base_nbytes` | integer | `ceil(n_blocks * (8 * base_bits + 1) / 8)` |
| `residual_nbytes` | integer | `ceil(dim * residual_bits / 8)` |
| `code_nbytes` | integer | `base_nbytes + residual_nbytes + 4` |
| `base_offset` | integer | `1 << (base_bits - 1)` |
| `residual_offset` | integer | `1 << (residual_bits - 1)` |
| `base_mask` | integer | `(1 << base_bits) - 1` |
| `residual_mask` | integer | `(1 << residual_bits) - 1` |
| `base_center` | array of numbers | length `dim` |
| `base_scale` | array of numbers | length `n_blocks` |

The four trailing bytes are the residual scale as a little-endian float32.

### 3.6 `scalar-int8` manifest fields (pilot)

| Field | Type | Meaning |
| --- | --- | --- |
| `bits` | integer | `8` |
| `n_blocks` | integer | `dim` |
| `code_nbytes` | integer | `dim` |
| `fit` | string | `"per-dim-center-scale"` |
| `packing` | string | `"byte-per-dimension"` |
| `center` | array of numbers | length `dim` |
| `scale` | array of numbers | length `dim` |

The codec is a registry pilot, not a default lane. See
[CODECS.md](/mycelium/codecs). It uses the same `MYCS3` compact code slot; a reader
dispatches on `codec` and validates `code_nbytes == dim`.

### 3.7 `MYCS4` section-directory snapshot

`MYCS4` keeps the same manifest fields and packed code bytes as `MYCS3`, but
replaces the two length-prefixed blobs with a fixed header and a directory of
independently checksummed sections. The detailed layout is in
[FORMAT_PLAN.md](/mycelium/format-plan). The section directory is what makes bounded
HTTP reads possible: a reader fetches the header, directory, manifest, and only
the index/key/payload/code ranges it needs. See [REMOTE.md](/mycelium/remote).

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

Each 32-byte directory entry is `<section_id u32, flags u32, offset u64,
length u64, crc32 u32, reserved u32>`. Entries are sorted by id and sections
may not overlap. Required sections are `manifest` (1), `record_index` (2),
`key_blob` (3), `payload_blob` (4), and `codes` (5); `lane_spec` (6) and
`payload_index` (256) are optional. Section 256 carries the binary `MYPI`
payload index described in [filters](/mycelium/filters); readers that
do not need it ignore the section.

`record_index` stores `(count + 1)` pairs of `u64 key_offset` and
`u64 payload_offset`, relative to their blobs. A record's code is at
`codes.offset + index * code_nbytes`. The manifest carries a `content_hash`
over its canonical JSON without `content_hash`, `created`, or `updated`.
Canonical numbers use 17 fractional digits in normalized exponential form so
Python and Node produce the same hash.

A reader can fetch the header and directory once, then one record's index
entry, key, payload, and code with bounded ranges. Python exposes
`mycelium.portable4.RangeSource`, `FileRangeSource`, `BytesRangeSource`, and
`read_record()`. Node exposes `parseMycs4()` and `readMycs4Record()`.

#### Codec descriptor

A `MYCS4` writer adds a `codec_descriptor` object to the manifest:

```json
{
  "id": "packed-residual-e8",
  "version": 1,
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
  "digest": "<sha256 of canonical params>"
}
```

`params` holds the decode parameters, not the fit arrays; those stay in the
existing `center`/`scale`/`base_center`/`base_scale` fields. The digest uses
the same canonical JSON as `content_hash`, so Python and Node agree on the
17-digit number form.

The string `codec` stays the dispatch id. Readers resolve it and the descriptor
id, require them to agree, and reject an unknown id. `MYCS3` never carries the
descriptor; old `MYCS4` files without it remain readable through the string
field. Python exposes `codec_descriptor()` and `validate_codec_descriptor()`;
Node exposes `validateCodecDescriptor()` and `normalizeCodecId()`.

`MYCS3` remains the default writer. `export_portable(..., format="mycs4")` and
`mycelium export --format mycs4` opt in. A `MYCS3`-only reader rejects `MYCS4`
with an unsupported-version error; the current Python and Node readers accept
`MYCS1` through `MYCS4`.

### 3.8 Compatibility

- A `MYCS3` reader must accept `MYCS1`, `MYCS2`, and `MYCS3`.
- A `MYCS2` reader must not silently accept `MYCS3`; it must reject an unknown
  magic.
- A writer may emit `MYCS1`/`MYCS2` only through an explicit compatibility flag.
- A `MYCS4` reader may accept `MYCS3`; a `MYCS3`-only reader must reject `MYCS4`
  with a clear unsupported-version error.
- No in-place upgrade is allowed. Conversion is export plus import.

### 3.9 Malformed input

Readers treat malformed bytes as input errors, not crashes:

- `MYCS1`-`MYCS4` reject a bad magic, a truncated length prefix, invalid zlib,
  invalid JSON or UTF-8, a checksum or CRC mismatch, an unknown codec, a
  duplicate key, and an out-of-range `dim`, `count`, or `code_nbytes`.
- `MYCS3` and `MYCS4` validate `keys`/`payloads` against `count` and the codes
  length against `count * code_nbytes` before decoding.
- `MYCD1`-`MYCD3` validate the operation byte, record lengths, CRC, UTF-8 key,
  and JSON payload per record. Duplicate delta keys are allowed; replay is
  last-write-wins.
- All format readers raise `ValueError` for malformed input. They do not leak
  `struct.error`, `zlib.error`, `UnicodeDecodeError`, `IndexError`, or a
  partial snapshot.
- `tests/test_format_hardening.py` is the negative corpus and seeded fuzz
  harness. Seeds are fixed so a failure is reproducible.

## 4. Packed codecs

### 4.1 D4 lattice

`D4 = {x in Z^4 : sum(x) is even}`. Nearest-point decoding:

1. Round each coordinate to the nearest integer using round-half-to-even.
2. If the integer sum is even, that is the point.
3. Otherwise choose the coordinate with the largest absolute rounding deviation.
   Move it one step away from the input: add 1 when the input is at or above
   the rounded value, otherwise subtract 1.

`PackedD4Codec`:

- `n_blocks = dim / 4`
- `limit = 2^(bits - 1) - 1`
- `offset = 2^(bits - 1)`
- `bits_per_vector = n_blocks * 4 * bits`
- `nbytes = ceil(bits_per_vector / 8)`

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

- `n_blocks = dim / 8`
- `limit = 2^(base_bits - 1) - 1`
- `base_offset = 2^(base_bits - 1)`
- `bits_per_block = 8 * base_bits + 1`
- `base_nbytes = ceil(n_blocks * bits_per_block / 8)`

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

The standalone `packed-e8` codec is exactly this base section. Its manifest
uses `center`/`scale` and `bits`; the code length is
`ceil(n_blocks * (8 * bits + 1) / 8)`.

`PackedResidualE8Codec` adds a per-vector residual:

```text
base_code = encode_base(vector)
base      = decode_base(base_code)
residual  = vector - base
scale     = max(max(abs(residual)) / residual_limit, 1e-12)
quantized = clip(rint(residual / scale), -residual_limit - 1, residual_limit)
```

`residual_limit = 2^(residual_bits - 1) - 1`. The base code is a whole
`base_nbytes`-byte section; when `n_blocks * (8 * base_bits + 1)` is not a
multiple of 8, the unused high bits of the last base byte are zero. The
quantized residual values are written as `quantized + residual_offset` in
`residual_bits`, starting at bit `base_nbytes * 8`, not at the last used base
bit. The float32 residual scale follows the residual bits at byte offset
`base_nbytes + residual_nbytes`.

Full code length:

```text
residual_nbytes = ceil(dim * residual_bits / 8)
code_nbytes     = base_nbytes + residual_nbytes + 4
```

### 4.2.1 High-recall residual E8 codecs

Two opt-in codecs extend the same base E8 fit at 2-16 residual bits per
coordinate:

- `packed-residual-e8-hp`: scalar residual packed at `residual_bits` per
  coordinate. `residual_nbytes = ceil(dim * residual_bits / 8)` and
  `code_nbytes = base_nbytes + residual_nbytes + 4`, matching the layout of
  `packed-residual-e8`. The residual scale is rounded to float32 before
  quantization and stored as a little-endian float32 trailer.
- `packed-residual-e8-e8`: E8 lattice residual packed per 8D block with one
  parity/half bit. `residual_nbytes = ceil((dim / 8) * (8 * residual_bits + 1) / 8)`
  and `code_nbytes = base_nbytes + residual_nbytes + 4`.

Both manifests carry `codec`, `dim`, `base_bits`, `residual_bits`,
`residual_mode` (`scalar` or `e8`), `n_blocks`, `base_nbytes`, `residual_nbytes`,
`code_nbytes`, `base_offset`, `residual_offset`, `base_mask`, `residual_mask`,
`base_center`, and `base_scale`. Invalid bit widths, mode/codec mismatches, bad
block counts, wrong widths, or mismatched masks must fail closed.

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

`e8` residual bits are 2-8; `e8-hp` and `e8-e8` residual bits are 2-16. All
three residual kernels append `.r<residual_bits>` to the lane id.

An experimental transform appends one versioned tag:

```text
...t<transform_spec>-<transform>-s<seed>
```

Examples: `d4.v1.d64.b4.q6`, `e8.v1.d64.b8.q7.r5`,
`d4.v1.d64.b4.q6.t1-hadamard-s123`.

The transform is a lane preprocessing step, not a codec and not a `MYCS3`
container change. `hadamard` works on any even lane dimension; the FWHT runs in
contiguous blocks of the largest power-of-two divisor (64 for d64, 8 for d72,
128 for d384), so block-diagonal orthogonality preserves distances. The matrix
is generated from the seed; the seed and transform version are the only stored
metadata. Identity lanes keep their existing ids and hashes.

The `LaneSpec` canonical object is:

```json
{
  "base_bits": 6,
  "block": 8,
  "dim": 64,
  "fit": "per-block-center-scale",
  "kernel": "e8",
  "packing": "little-endian-contiguous",
  "residual_bits": 5,
  "spec": 1
}
```

Non-identity lanes add `transform`, `transform_seed`, and `transform_spec`.
`spec_hash` is `SHA-256(canonical_json(spec))`, lowercase hex. `lane_id` is
derived from `kernel`, `spec`, `dim`, `block`, `base_bits`, and `residual_bits`,
plus the transform tag when present; `fit`, `packing`, and transform metadata
are part of the hash.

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

CRC-32 uses polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, and final XOR
`0xFFFFFFFF` (the same result as zlib/`binascii.crc32`). It covers the record
from the `op` byte through the last vector byte, not the CRC field itself.

### 5.2 Legacy variants

| Magic | Header | CRC |
| --- | --- | --- |
| `MYCD1\n` | `u16 key_length`, `u32 payload_length`, `u32 dim` | no |
| `MYCD2\n` | same 10-byte header, always a put | yes |
| `MYCD3\n` | 11-byte header with `op` | yes |

A `MYCD3` reader may read `MYCD1`/`MYCD2`. A writer must not append a new record
to a legacy journal; it must compact first.

### 5.3 Replay

Replay is last-operation-wins per key:

1. Remove every base record whose key appears in any tombstone.
2. Apply puts in journal order.
3. A put after the last tombstone for that key is present; a put before it is
   absent.
4. Base records keep their original order; new puts append in journal order.
5. A repeated put replaces the row in place; a put after a delete appends.
6. A delete never stores a vector or payload.

Readers must reject a put whose vector dimension does not match the base
snapshot, a truncated record, an unknown operation, or a CRC mismatch.

A journal may repeat a key. Replay keeps the last operation, and readers report
`duplicates` (distinct repeated keys) and `duplicate_records` (extra records).
The append-only layout is mergeable across git branches with the driver in
[GIT_DELTA.md](/mycelium/git-delta).

## 6. Native snapshots and WAL (host-owned)

The shared core owns bytes, not files. These formats stay in the host:

### 6.1 `.myc` snapshot

The native Python snapshot is a `numpy.savez_compressed` archive containing:

- `meta`: JSON string with dim, count, space, metric, index and index modes,
  compact codec and bits, keys, payloads, `vector_dtype`, `lane_visibility`,
  `persist_index`/`persist_q8`, index options, and the compact fit receipt
  (`fit_generation`, `fit_sha256`, `fit_basis`, `saturation`,
  `reconstruction`);
- `index_meta`: JSON string for serialized index metadata;
- `vectors`: `float32` or `float64` array `(N, dim)` when non-compact, matching
  `meta.vector_dtype`;
- `codes`: `uint8` array `(N, code_nbytes)` when compact;
- `compact_center`, `compact_scale`: `float32` fit arrays. The codec fits at
  that precision, so the codes a live store writes are the codes a reload
  reproduces and `fit_sha256` does not move;
- optional `idx_*` arrays for index state;
- optional `payload_index`: `uint8` array holding the binary `MYPI` payload
  index state.

This is a Python persistence format. It is not a portable cross-language
contract, and its ZIP metadata is not byte-stable. Do not use it as a
conformance vector.

### 6.2 `MYCW2` WAL

```text
magic "MYCW2\n" (6 bytes)
frame*
frame = u32 body_length (LE) + u32 crc32(body) (LE) + body
```

`crc32` is the standard zlib CRC-32 of the body bytes. A mismatch is a damaged
frame: a writable reader truncates from that frame, reports
`reason: "checksum"` in the repair record, and does not replay later frames. A
read-only reader reports the same damage with `deferred: true` and leaves the
file untouched.

Legacy `MYCW1` logs use the same body format with
`frame = u32 body_length + body` and no checksum. They remain readable. On the
next append the writer rewrites the whole `MYCW1` log as `MYCW2`, so existing
records gain checksums. A legacy JSON-lines WAL remains JSON when appended.
A pre-`MYCW2` binary does not understand the new magic, so flush before
downgrading a database that has a non-empty WAL.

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

`MYCW2` has a per-frame CRC. A torn tail or checksum mismatch is truncated on
writable repair; a failed append is truncated back to its previous length
before the error returns. A reader must not append after a partial frame. WAL
framing and replay stay in the host, not in the shared byte core.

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

`shard` entries must be contiguous, ordered by `id`, unique by `file`, and
present on disk with a matching SHA-256 and count. Every key in a shard must
route to that shard.

### 7.3 Portable manifest

Schema `mycelium-shard-portable@1` adds `version: 1`, `dim`, `shard_count`,
`lane`, `space`, and per-shard `codec`/`code_nbytes`/`lane_id`/`spec_hash`. Each
shard file is a normal `MYCS3` snapshot. The top manifest's routing `spec_hash`
and each shard's SHA-256 are verified before the shard is decoded. Readers
compare every shard's lane block and space with the top manifest and with each
other; a mismatch is rejected. Missing `lane`/`space` means unrecorded, not a
wildcard, so older manifests stay readable.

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

Python uses `json.dumps(value, sort_keys=True, separators=(",", ":"))`. The
JavaScript receipt helper uses an explicit recursive serializer that sorts
`Object.keys(value)` and calls `JSON.stringify` on scalars. These are not the
same function:

| value | Python | JavaScript |
| --- | --- | --- |
| `{"mse": 1.0}` | `{"mse":1.0}` | `{"mse":1}` |
| `{"x": 1e-7}` | `{"x":1e-07}` | `{"x":1e-7}` |
| `{"s": "café"}` | `{"s":"caf\u00e9"}` | `{"s":"café"}` |
| `{"n": NaN}` | `{"n":NaN}` (invalid JSON) | `{"n":null}` |

The current lane and shard spec objects contain only integers and ASCII strings,
so their hashes are stable today. Receipt schemas with floats, non-ASCII labels,
or `-0` are runtime-local until one canonicalizer is implemented in both
runtimes. Do not compare a Python `spec_hash` with a JavaScript receipt id, and
do not add a float or non-ASCII field to a canonical object without a shared
fixture. RFC 8785 JCS or a documented Python subset is the planned fix.

## 9. Operations that must be byte-identical

| Operation | Compared bytes |
| --- | --- |
| D4 encode | packed code bytes |
| D4 decode | decoded float64 vector after fixed arithmetic |
| E8 base encode | base code bytes including parity bits |
| E8 residual encode | full code bytes including float32 scale |
| E8 decode | decoded float64 vector |
| `LaneSpec` | canonical JSON, lane id, spec hash |
| `MYCS3` codes | concatenated code bytes |
| `MYCS3` manifest | parsed content; exact bytes are per producer |
| `MYCD3` put frame | header + key + payload + vector + CRC |
| `MYCD3` delete frame | header + key + CRC |
| receipt id | canonical JSON + first 32 hex chars of SHA-256 |
| shard routing | shard index for a fixed key and count |
| shard spec | canonical JSON + spec hash |
| `MYCS4` sections | section bytes + directory |

Not byte-identical today:

- compressed manifest bytes across zlib implementations;
- `created`/`updated` timestamps;
- native `.myc` ZIP archives;
- index internals (IVF state, graph state);
- any host filesystem metadata.

For a canonical export, `export_snapshot(..., sort_keys=True, timestamps=False)`
orders records by key and omits `created`. Two stores with the same keys,
payloads, codes and fit then produce the same bytes on one zlib implementation.
That is the base-merge rule: take either compacted side, replay the merged
deltas, and re-export canonically; both sides agree instead of asking a human to
choose a binary.

## 10. Golden vectors

The harness should reuse these existing artifacts before adding new fixtures:

| Artifact | What it proves |
| --- | --- |
| `experiments/conformance/golden/` | D4/E8 `MYCS3` and `MYCD3` corpus; 123 parity checks across Python, Node, and the browser |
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

New fixtures must be small, deterministic, and checked in. Do not commit a
large generated snapshot when a seed and a short vector list reproduce it.

## 11. Known gaps

These were Phase 0 findings. Entries marked closed now have tests; the rest are
still open or explicitly out of scope:

1. `MYCS3` has no section directory, so a ranged reader cannot fetch one code
   without the full manifest and a byte-range request.
2. `MYCS3` compresses the manifest, so exact whole-file bytes are not stable
   across zlib versions.
3. `MYCS3` has no per-section checksum; the single trailer covers the whole
   payload.
4. Legacy `MYCW1` logs have no per-frame CRC; the writer rewrites them as
   `MYCW2` on the next append.
5. Node reads and writes all six registered codecs. Earlier releases wrote
   only the E8 family and kept `packed-d4` and `scalar-int8` read-only.
6. The Node portable shard reader does not verify key-to-shard routing; Python
   does.
7. Canonical JSON is not one function across Python and JavaScript. Integral
   floats, exponent formatting, and non-ASCII strings differ; see section 8.
8. The native `.myc` format is not a portable contract.
9. The `MYCS3` digest excludes the magic, so a one-byte magic change plus
   removal of the 32-byte trailer turns a checksummed file into an accepted
   `MYCS2` file. Legacy reads need an explicit opt-in or an authenticated
   version field.
10. Closed: Python and Node validate `code_nbytes` and the
    `base_center`/`base_scale` lengths against `(codec, dim, bits)` before
    decoding. A malformed manifest now raises instead of returning wrong
    vectors.
11. A torn `MYCD3` tail is rejected but not repairable, so one interrupted
    append makes the intact base snapshot unreadable too.
12. Python writers use native-endian `float32` in `packed.py` and `wal.py`;
    on a big-endian host they would not match the little-endian contract.
13. `MYCS3` carries manifest `"version": 2` and `MYCS4` carries `"version":
    4`; the container and manifest versions advance independently.
14. Python `LaneSpec.from_lane_id` and the JavaScript edge parser both reject
    non-canonical ids, including non-canonical transform suffixes. Keep the two
    parsers in sync when a new transform tag is added.
15. Closed: the `MYCS4` header bytes 40-63 are outside the header CRC. Both
    readers require them to be zero (ADR-55), so they are a reserved zero field
    rather than unchecked padding.

Each gap needs either a test that closes it or an explicit decision that it is
out of scope.
