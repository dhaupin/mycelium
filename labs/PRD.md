# PRD - mycelium

## Vision

Explore 4D geometry as a successor to dense vectors for a database/key-value
store. The defining bet: put vectors on a dense 4D lattice (D4), so a vector
becomes an exact integer key with an exact decoder, and the 24-cell Voronoi
cell bounds the search.

Origin: intersecting two 12-5 duoprisms (`{5}x{12}`), a "toroid donut with hard
edges". The duoprism work is the geometry lab; the D4 work is the store thread.

## Problem

Vector databases are approximate and memory-heavy. Embeddings are high-D and
grow; indexes (HNSW, IVF-PQ) trade recall for speed and store codes that are
not exactly decodable. A lattice gives a principled alternative: dense packing,
exact nearest-point decoding, compact integer keys, and a bounded cell.

## Thesis

1. Quantize a vector to a dense lattice (D4 in 4D, E8 in 8D, or product
   quantization over blocks).
2. The lattice point is the key: an integer, exactly decodable.
3. The Voronoi cell (24-cell for D4) defines which keys can be nearest.
4. Search the query cell plus nearby cells, then rerank exactly.
5. Compress fixed-width codes for storage; use variable-length integer keys for
   hashing.

## Users and use cases

- Semantic search over embeddings (documents, images, code).
- Deduplication and clustering by quantized key.
- KV lookups keyed by a geometric cell.
- Research: quasicrystal / cut-and-project geometry as an indexing structure.

## Requirements

Functional:

- `encode(vector) -> key`, `decode(key) -> vector` (exact for lattice points).
- `put/get/delete` by key; `nearest(vector, k)` with recall control.
- Multi-probe search with a candidate budget.
- Product quantization for dimensions that are multiples of 4.
- Packed fixed-width codes with per-block scale/offset.

Non-functional:

- Reproducible experiments with fixed seeds and committed reports.
- Pure Python/numpy reference implementation; no hidden services.
- Static site under `web/`, deployable to Cloudflare Pages with no build step.
- Tests for every geometric claim that code depends on.

## Non-goals (for now)

- A distributed, durable, production database.
- GPU kernels or SIMD; a packed C/Rust core is a later step.
- Beating HNSW on every workload; the first target is a credible, honest
  baseline on real embeddings.

## Success metrics

- recall@10 at a fixed candidate budget on real embeddings.
- query latency versus exact brute force.
- bytes per vector (float32, variable-length keys, packed codes).
- build time and index size.
- exact decode round-trip and quantization error (normalized second moment).

## Milestones

- M1 (done): D4 quantizer, keys, 24-cell viewer, 4D index, D4-PQ.
- M2 (current): real embeddings + packed codes; honest baseline numbers.
- M3: IVF coarse quantizer for high-D; E8 comparison.
- M4: KV API with persistence and a small end-to-end demo.
- M5: geometry validation (3D/4D cut-and-project) and duoprism sweeps.
