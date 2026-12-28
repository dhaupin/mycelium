---
permalink: format-rules
layout: default
title: "Format rules and version matrix"
description: "Shared format rules, the magic and version matrix, byte-identical surfaces, and reader validation rules for the Mycelium byte formats."
---

# Format rules and version matrix

Shared rules for all Mycelium byte formats. See the [byte formats overview](/mycelium/format) for the other format pages.

## 1. Rules

- All integers are unsigned little-endian unless stated otherwise; all floats are IEEE-754 binary32 little-endian unless stated otherwise. Text is UTF-8; JSON is UTF-8 without a BOM.
- Bit fields pack least-significant bit first into a little-endian integer, then write as little-endian bytes; unused high bits in the last byte are zero.
- A reader must reject truncation, trailing bytes, an unknown version, an unknown codec, a count/length mismatch, and a checksum mismatch. It must not infer a codec from the file name; the manifest names it.
- A writer must not change an existing format in place; a new layout gets a new magic or an explicit version field. Checksums detect corruption, not authorship; they are not signatures.

### What "byte-identical" means

For `MYCS3` the whole file is not deterministic today: `created`/`updated` timestamps and zlib compression make bytes vary with the zlib implementation. The conformance contract separates:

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

The harness must also prove that a one-byte mutation in each covered surface is detected or changes the compared output. It does not yet compare canonical JSON across runtimes; see [section 8](/mycelium/format-golden#8-canonical-json).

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

`MYCS4` is implemented in `mycelium/portable4.py` and read by Python and Node; `mycelium/remote.py` is the bounded HTTP reader ([REMOTE.md](/mycelium/remote)). Detailed layout: [FORMAT_PLAN.md](/mycelium/format-plan).

See [MYCS3 and MYCS4 portable snapshots](/mycelium/format-portable), [Delta journals, snapshots, and WAL](/mycelium/format-journals), and [Shard manifests](/mycelium/format-shards) for the concrete layouts.
