---
permalink: lane-receipt
layout: default
title: "Lane receipt v1"
description: "Lane receipt v1 binds a lane id, space, fit metadata, and conformance evidence to one portable snapshot."
---

# Lane receipt v1

**Status:** draft. Python carries the lane, space, and fit fields in the `MYCS3`
and `MYCS4` manifests (implemented 2026-12-11); the full `lane-receipt@1`
sidecar is not written yet.
**Scope:** any vector store that keeps a compact or approximate index -- not only
Mycelium. A receipt makes a geometry decision travel with the data it produced.
**Related:** [portable snapshot manifest](/mycelium/format-portable#32-manifest), [LANES.md](/mycelium/lanes),
[DB.md](/mycelium/db), [CODEC_SEARCH.md](https://github.com/dhaupin/mycelium/blob/main/labs/CODEC_SEARCH.md).

## The problem

A compact store answers with an approximation, and every approximation depends
on choices made once: the lattice or product quantizer, the fit of its centers
and scales, the transform, and the embedding model that put the vectors in a
space. Those choices usually live in a sweep note or a person's memory. The
file that ships carries a codec name, and a codec name does not say which fit
or which space it belongs to.

Then two quiet failures follow:

1. **A lane claim cannot be audited.** "This collection was vetted at 0.94
   recall" refers to a run, a corpus and a fit. After a rebuild, nothing in the
   artifact can confirm or deny it.
2. **Two spaces look the same.** Two models that both emit 384D vectors produce
   files with the same `dim` and the same `codec`. Anything that merges them,
   shards them together, or compares them is silently wrong.

A receipt is one JSON block that answers: which lane, which space, which fit,
and what was measured on this exact file.

## Where it lives

Inside the snapshot manifest where the format allows it (`MYCS3` and `MYCS4`
today, fields `lane`, `space`, `fit_generation`, `fit_sha256`, `fit_basis`,
`saturation`, `reconstruction`). For a store whose format cannot change, the draft contract
proposes a sidecar `<snapshot>.receipt.json` with the same `receipt` object;
when both exist they must agree. Mycelium does not write that sidecar yet.

The `lane` block comes from `lane_block()` using the shared Python kernel table
in `mycelium/store/lane_spec.py`; callers do not rebuild its lane id or spec
hash. The edge validator uses the matching single kernel table and canonical
hash helpers in `web/functions/api/lanes/_lane.js`.

## Shape

```json
{
  "schema": "lane-receipt@1",
  "lane": {
    "spec": 1,
    "kernel": "d4",
    "dim": 4,
    "block": 4,
    "base_bits": 6,
    "residual_bits": 0,
    "fit": "per-block-center-scale",
    "packing": "little-endian-contiguous",
    "codec": "packed-d4",
    "lane_id": "d4.v1.d4.b4.q6",
    "spec_hash": "<sha256 of canonical lane spec>"
  },
  "space": "skills@<corpus sha256 prefix>",
  "fit": {
    "generation": 0,
    "sha256": "<sha256 of the float32 center/scale arrays>",
    "basis": "original",
    "saturation": {"coordinates": 0, "vectors": 0,
                   "total_coordinates": 1036, "limit": 31,
                   "worst_scale_ratio": 0.98},
    "reconstruction": {"vectors": 259, "rmse": 0.000142,
                       "mean_relative_l2": 0.000828, "max_abs": 0.000511}
  },
  "artifact": {"format": "MYCS3", "sha256": "<digest>", "bytes": 4681,
               "count": 259, "dim": 4},
  "corpus": {"git_commit": "<40 hex>", "path": "game/data/skills",
             "sha256": "<corpus digest>"},
  "vetting": {"recall_at_5": 0.6973, "queries": 259, "k": 10,
              "measured_on": "artifact", "reader": "python 3.12 / <version>"},
  "git": {"ref": "v<version>", "commit": "<40 hex>"}
}
```

### Field rules

| Field | Rule |
| --- | --- |
| `schema` | Fixed string `lane-receipt@1`. A new shape gets a new string. |
| `lane.spec_hash` | `SHA-256` of the canonical JSON lane spec ([FORMAT_CODECS.md](/mycelium/format-codecs) 4.4). The identity used for compatibility, never `lane_id` alone. |
| `lane.lane_id` | Human-readable, derived from the spec. Never parsed to recover the fit. |
| `space` | Opaque, caller-owned, never parsed by the store. Default `null` on a legacy artifact. |
| `fit.generation` | Monotonic refit counter. `0` is the first fit; every `refit()` increments it. |
| `fit.sha256` | `SHA-256` of the float32 center/scale arrays. Two artifacts with the same lane and generation may still have different fits; this hash says whether they do. |
| `fit.basis` | `"original"`, `"decoded"`, `"mixed"`, or `"empty"`. A refit after reopen measures decoded vectors, not the originals, and must say so. |
| `fit.saturation` | Count of coordinates the fitted codec would clamp, and how far past the limit the widest coordinate sits. `worst_scale_ratio > 1` means the fit no longer covers the data. |
| `fit.reconstruction` | `rmse`, `mean_relative_l2`, and `max_abs` between the original vectors and their decoded codes at fit time. Saturation alone misses a fit that clips nothing but still reconstructs poorly. |
| `artifact.sha256` | Digest of the snapshot file bytes, not the manifest. |
| `corpus` | The input's identity: a git commit, a path and a digest. Free-form beyond those three keys. |
| `vetting.measured_on` | `"artifact"` or `"store"`. A number from a live, exact store is not a lane result (#48) and must not be published as one. |
| `git` | Optional binding: the ref and commit that produced the artifact. |

## Six rules

1. **Optional, and absence is not agreement.** A reader that does not know the
   receipt ignores it. A missing `lane` or `space` means *unrecorded*; it never
   means *matches*. Code that combines artifacts fails closed on a missing
   identity, or asks the caller to assert one.
2. **The spec hash is the identity.** Two artifacts may share a shard set, a
   merge or a comparison only when `lane.spec_hash`, `dim` and `space` agree.
   Matching `codec` strings are not enough: two 6-bit D4 lanes with different
   fits are still the same lane, but a 4-bit D4 lane is not.
3. **Vet on the artifact.** Recall is measured by reading the file the consumer
   will read: `open_portable`, the Node reader, the browser codec. A live store
   that keeps the original vectors answers exactly and cannot fail. Record it
   as `measured_on`.
4. **A fit is versioned.** A refit increments `fit.generation`, changes
   `fit.sha256`, `fit.saturation`, `fit.reconstruction`, and the codes. That is
   a new artifact with a new digest; an in-place edit is forbidden. A lane id
   names the recipe; the fit generation names the data-dependent fit.
5. **Bind it to git.** The artifact digest plus the corpus commit is enough for
   anyone to rebuild the pair and check the number. A receipt is not a
   signature: it proves identity and provenance, not authorship.
6. **Forward compatible, backward strict.** A producer may add fields to the
   manifest that a reader can ignore (the receipt fields above). Any *other*
   addition, and any missing required field, is drift and must fail the
   conformance harness. `experiments/conformance/harness.py` holds the
   allowlist.

## Adoption in another store

Five steps, none of them Mycelium-specific:

1. Name the lane: kernel and bit widths, or a quantizer id, plus a canonical
   JSON spec and its hash.
2. Name the space: one opaque string, supplied by the caller, carried in the
   file.
3. Count saturation and reconstruction at fit time: how many coordinates hit
   the clamp, the worst ratio against the limit, and how far the decoded codes
   move the original vectors.
4. Measure recall on the artifact: fixed corpus, fixed queries, k, and the
   reader name.
5. Write it as `<snapshot>.receipt.json` next to the file, and commit the pair.

## What it does not do

- It does not choose a lane. It records one (see `labs/CODEC_SEARCH.md` for the
  sweep and `labs/PRD.md` for promotion).
- It does not prove a lane is good for a corpus it has not seen. The corpus
  digest says which data the number belongs to.
- It does not replace a transaction log, a schema, or a query planner. It is
  evidence about one artifact, and nothing more.
