---
permalink: format-journals
layout: default
title: "Delta journals, snapshots, and WAL"
description: "MYCD1-MYCD3 delta journal layout and replay, .myc native snapshots, and MYCW1/MYCW2 WAL framing."
---

# Delta journals, snapshots, and WAL

Journal and host-owned persistence formats. See the [byte formats overview](/mycelium/format) for the other format pages, and [MYCS3 and MYCS4 portable snapshots](/mycelium/format-portable) for portable snapshots.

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

CRC-32 uses polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, and final XOR `0xFFFFFFFF` (the same result as zlib/`binascii.crc32`). It covers the record from the `op` byte through the last vector byte, not the CRC field itself.

### 5.2 Legacy variants

| Magic | Header | CRC |
| --- | --- | --- |
| `MYCD1\n` | `u16 key_length`, `u32 payload_length`, `u32 dim` | no |
| `MYCD2\n` | same 10-byte header, always a put | yes |
| `MYCD3\n` | 11-byte header with `op` | yes |

A `MYCD3` reader may read `MYCD1`/`MYCD2`; a writer must compact a legacy journal before appending.

### 5.3 Replay

Replay is last-operation-wins per key:

1. Remove every base record whose key has any tombstone, then apply puts in journal order: a put after the last tombstone is present; a put before it is absent.
2. Base records keep their order; new puts append in journal order. A repeated put replaces in place; a put after a delete appends. A delete stores no vector or payload.

Readers reject a put whose vector dimension mismatches the base snapshot, a truncated record, an unknown operation, or a CRC mismatch.

Readers report `duplicates` (distinct repeated keys) and `duplicate_records` (extra records); replay keeps the last operation. The append-only layout is mergeable across git branches with the driver in [GIT_DELTA.md](/mycelium/git-delta).

## 6. Native snapshots and WAL (host-owned)

The shared core owns bytes, not files. These formats stay in the host:

### 6.1 `.myc` snapshot

The native Python snapshot is a `numpy.savez_compressed` archive:

- `meta`: JSON string with dim, count, space, metric, index/index modes, compact codec and bits, keys, payloads, `vector_dtype`, `lane_visibility`, `persist_index`/`persist_q8`, index options, and the compact fit receipt (`fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, `reconstruction`);
- `index_meta`: JSON string for serialized index metadata;
- `vectors`: `float32`/`float64` `(N, dim)` when non-compact, matching `meta.vector_dtype`; `codes`: `uint8` `(N, code_nbytes)` when compact;
- `compact_center`, `compact_scale`: `float32` fit arrays. The codec fits at that precision, so live codes reload identically and `fit_sha256` does not move;
- optional `idx_*` index arrays and `payload_index` (`uint8` binary `MYPI` state).

This is a Python persistence format, not a portable cross-language contract; its ZIP metadata is not byte-stable. Do not use it as a conformance vector.

### 6.2 `MYCW2` WAL

```text
magic "MYCW2\n" (6 bytes)
frame*
frame = u32 body_length (LE) + u32 crc32(body) (LE) + body
```

`crc32` is the standard zlib CRC-32 of the body bytes. A mismatch is a damaged frame: a writable reader truncates from that frame, reports `reason: "checksum"` in the repair record, and does not replay later frames; a read-only reader reports the same damage with `deferred: true` and leaves the file untouched.

Legacy `MYCW1` logs use `frame = u32 body_length + body` with no checksum and remain readable. The next append rewrites the whole log as `MYCW2` so existing records gain checksums. A legacy JSON-lines WAL stays JSON when appended. A pre-`MYCW2` binary cannot read the new magic, so flush before downgrading a database with a non-empty WAL.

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

Writable repair truncates a torn tail or checksum mismatch; a failed append restores its previous length before returning the error. Never append after a partial frame. WAL framing and replay stay in the host, not the shared core.
