---
permalink: format-shards
layout: default
title: "Shard manifests"
description: "Shard key routing and the native and portable shard manifest schemas."
---

# Shard manifests

Key routing and shard manifest schemas. See the [byte formats overview](/mycelium/format) for the other format pages, and [MYCS3 and MYCS4 portable snapshots](/mycelium/format-portable) for shard snapshot containers.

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

`shard` entries must be contiguous, ordered by `id`, unique by `file`, and present on disk with a matching SHA-256 and count. Every key in a shard must route to that shard.

### 7.3 Portable manifest

Schema `mycelium-shard-portable@1` adds `version: 1`, `dim`, `shard_count`, `format` (`mycs3` or `mycs4`), `lane_visibility`, `lane`, `space`, `storage`, and per-shard `id`, `file`, `count`, `sha256`, `codec`, `code_nbytes`, `lane_id`, and `spec_hash`. A shard file is a normal `MYCS3` snapshot by default, or `MYCS4` when exported with `format="mycs4"`. The top manifest's routing `spec_hash` and each shard's SHA-256 are verified before decoding; readers compare every shard's lane block and space with the top manifest and with each other, and reject mismatches. Missing `lane`/`space` means unrecorded, not a wildcard, so older manifests stay readable.
