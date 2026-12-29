---
permalink: format-portable
layout: default
title: "MYCS3 and MYCS4 portable snapshots"
description: "MYCS3 and MYCS4 snapshot layouts, manifest fields, codec descriptors, compatibility, and malformed-input rules."
---

# MYCS3 and MYCS4 portable snapshots

Portable snapshot layouts and manifest rules. Shared rules are in [Format rules and version matrix](/mycelium/format-rules); codec bytes are in [Packed codecs and lane ids](/mycelium/format-codecs); see the [byte formats overview](/mycelium/format) for all format pages.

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

The range covers both length fields, compressed manifest, and codes, not the digest. `MYCS3` requires exactly 32 trailing bytes after the codes; extra bytes are an error. `MYCS2` is this layout without the digest; `MYCS1` uses an uncompressed JSON manifest with no digest. All three share the two length fields and little-endian integers.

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

`version` is the manifest schema version (`2` for `MYCS3`, `4` for `MYCS4`), not the magic version. Receipt rows (`lane`, `space`, `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, `reconstruction`) are optional and additive: readers ignore unknown rows, decoding does not change, and the conformance harness accepts only these names as additions; any other key is drift.

Validation rules:

- `count == len(keys) == len(payloads)`; `count * code_nbytes == codes_length`; every key is a string, and duplicate keys are invalid for a new snapshot.
- Every payload is strict JSON (`null`, booleans, strings, finite numbers, arrays, string-keyed objects); `NaN`/`Infinity` and non-string keys are rejected before a WAL or snapshot write.
- `dim` is a positive multiple of the codec block size; the `scalar-int8` pilot has block size one, so any positive `dim` is valid. Codec-specific fields below must be present and consistent.
- `codec_descriptor`, when present, must name a registered codec at descriptor version `1`, match `codec`, and carry the SHA-256 of canonical `params`. Params must agree with `dim`, `code_nbytes`, and any `bits`, `base_bits`, `residual_bits`, or `n_blocks`. Readers reject unknown ids, unsupported versions, digest mismatches, and descriptor/manifest disagreements.
- `lane_visibility`, when present, is `"public"` or `"private"`. A private lane is not exported by default; `--release-lane` (or `release_lane=True`) writes `"public"` after the owner publishes the codec recipe. `MYCS3` has no `SearchSpec`; visibility is a publication marker, not access control.

### 3.3 `packed-d4` manifest fields

`packed-d4` adds `bits` (2..8), `n_blocks = dim / 4`, `offset = 1 << (bits - 1)`, `mask = (1 << bits) - 1`, `code_nbytes = ceil(n_blocks * 4 * bits / 8)`, `center` (length `dim`, row-major block centers), and `scale` (length `n_blocks`).

### 3.4 `packed-e8` manifest fields

`packed-e8` adds `bits` (base bits per coordinate, 2..8), `n_blocks = dim / 8`, `offset = 1 << (bits - 1)`, `mask = (1 << bits) - 1`, `code_nbytes = ceil(n_blocks * (8 * bits + 1) / 8)`, `center` (length `dim`, row-major block centers), and `scale` (length `n_blocks`).

### 3.5 `packed-residual-e8` manifest fields

`packed-residual-e8` adds `base_bits` and `residual_bits` (each 2..8 per coordinate), `base_nbytes = ceil(n_blocks * (8 * base_bits + 1) / 8)`, `residual_nbytes = ceil(dim * residual_bits / 8)`, `code_nbytes = base_nbytes + residual_nbytes + 4`, `base_offset = 1 << (base_bits - 1)`, `residual_offset = 1 << (residual_bits - 1)`, `base_mask = (1 << base_bits) - 1`, `residual_mask = (1 << residual_bits) - 1`, `base_center` (length `dim`), and `base_scale` (length `n_blocks`).

The four trailing bytes are the residual scale as a little-endian float32.

### 3.6 `scalar-int8` manifest fields (pilot)

`scalar-int8` sets `bits = 8`, `n_blocks = code_nbytes = dim`, `fit = "per-dim-center-scale"`, `packing = "byte-per-dimension"`, and `center`/`scale` arrays of length `dim`. It is a registry pilot, not a default lane ([CODECS.md](/mycelium/codecs)), using the same `MYCS3` compact code slot; a reader dispatches on `codec` and validates `code_nbytes == dim`.

### 3.7 `MYCS4` section-directory snapshot

`MYCS4` keeps the same manifest fields and packed code bytes as `MYCS3`, but replaces the two length-prefixed blobs with a fixed header and a directory of independently checksummed sections. Bounded HTTP reads fetch the header, directory, manifest, and only the index/key/payload/code ranges needed.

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

Each 32-byte directory entry is `<section_id u32, flags u32, offset u64, length u64, crc32 u32, reserved u32>`. Entries are sorted by id and sections may not overlap. Required sections are `manifest` (1), `record_index` (2), `key_blob` (3), `payload_blob` (4), and `codes` (5); optional `lane_spec` (6) and `payload_index` (256) carry the lane spec and the binary `MYPI` payload index ([filters](/mycelium/filters)); readers ignore sections they do not need.

`record_index` stores `(count + 1)` pairs of `u64 key_offset` and `u64 payload_offset`, relative to their blobs. A record's code is at `codes.offset + index * code_nbytes`. The manifest carries a `content_hash` over canonical JSON without `content_hash`, `created`, or `updated`. Canonical numbers use 17 fractional digits in normalized exponential form so Python and Node produce the same hash.

Python exposes `mycelium.portable4.RangeSource`, `FileRangeSource`, `BytesRangeSource`, and `read_record()`; Node exposes `parseMycs4()` and `readMycs4Record()` for one-record bounded reads.

#### Codec descriptor

A `MYCS4` writer adds a `codec_descriptor` object to the manifest:

```json
{"id": "packed-residual-e8", "version": 1,
 "params": {"base_bits": 6, "base_mask": 63, "base_nbytes": 49, "base_offset": 32,
            "code_nbytes": 93, "dim": 64, "residual_bits": 5, "residual_mask": 31,
            "residual_nbytes": 40, "residual_offset": 16},
 "digest": "<sha256 of canonical params>"}
```

`params` holds decode parameters, not fit arrays (`center`/`scale`/ `base_center`/`base_scale` stay separate). The digest uses the same canonical JSON as `content_hash`, so Python and Node agree on the 17-digit form.

`codec` stays the dispatch id; readers resolve it and the descriptor id, require agreement, and reject unknown ids. `MYCS3` has no descriptor, and old `MYCS4` files without one remain readable through `codec`. Python exposes `codec_descriptor()` and `validate_codec_descriptor()`; Node exposes `validateCodecDescriptor()` and `normalizeCodecId()`.

`MYCS3` remains the default writer; `export_portable(..., format="mycs4")` and `mycelium export --format mycs4` opt in. A `MYCS3`-only reader rejects `MYCS4`; current Python and Node readers accept `MYCS1` through `MYCS4`.

### 3.8 Compatibility

- A `MYCS3` reader accepts `MYCS1`, `MYCS2`, and `MYCS3`; a `MYCS2` reader rejects an unknown magic, including `MYCS3`.
- A writer emits `MYCS1`/`MYCS2` only through an explicit compatibility flag.
- A `MYCS4` reader may accept `MYCS3`; a `MYCS3`-only reader rejects `MYCS4` with a clear unsupported-version error.
- Files are never mutated to upgrade. Conversion is export plus import (or repackaging an open portable handle); in-place file edits are not allowed.
- A codec release does not move the bytes. Codes written by the previous release decode under the current one, and the current encoder reproduces them byte for byte on `packed-d4` 64 B, `packed-residual-e8` 5+5 85 B, and 6+5 93 B (256/256 vectors, zero decode delta). Measured per release pair in the theorums `version-compat-64` thread; not a guarantee for older tags or a future format-breaking change.

### 3.9 Malformed input

Readers treat malformed bytes as input errors, not crashes:

- `MYCS1`-`MYCS4` reject a bad magic, truncated length prefix, invalid zlib, invalid JSON/UTF-8, checksum/CRC mismatch, unknown codec, duplicate key, and out-of-range `dim`, `count`, or `code_nbytes`. `MYCS3`/`MYCS4` validate `keys`/`payloads` against `count` and code length against `count * code_nbytes` before decoding.
- `MYCD1`-`MYCD3` validate the operation byte, record lengths, CRC, UTF-8 key, and JSON payload per record; duplicate delta keys are allowed and replay is last-write-wins.
- Format readers raise `ValueError` and never leak `struct.error`, `zlib.error`, `UnicodeDecodeError`, `IndexError`, or a partial snapshot. `tests/test_format_hardening.py` is the fixed-seed negative and fuzz harness.
- A packed residual code whose stored float32 scale or decoded vector is non-finite raises `ValueError` rather than returning `NaN`/`Inf`; the native and pure paths check the same thing. `verify()` decodes stored compact codes in bounded chunks and names the first key that does not decode, so a corrupt row cannot pass as `ok`.

See [Delta journals, snapshots, and WAL](/mycelium/format-journals) for `MYCD1`-`MYCD3` and WAL validation.
