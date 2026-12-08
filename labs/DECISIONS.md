# DECISIONS

Short architecture decision records. Format: context, decision, consequences.

## ADR-1 - D4 over Z4

Context: we need a 4D lattice for vector keys.
Decision: use D4 (even-sum integer lattice), not Z4.
Why: D4 is the densest 4D lattice; at equal density its normalized second
moment is about 8.6% lower; its Voronoi cell is the 24-cell, giving 24 natural
neighbour directions.
Consequences: covolume 2 means raw MSE is larger than Z4 at the same scale;
always compare at equal density. The parity constraint adds one branch to the
decoder.

## ADR-2 - Exact rerank

Context: quantized codes are lossy.
Decision: shortlist with the lattice (cells or ADC), then rerank candidates
with the original vectors.
Why: recall is measured against the original vectors; reranking recovers most
of the quantization loss.
Consequences: the index must store the original vectors (or a compressed
residual). Report both candidate count and rerank cost.

## ADR-3 - ADC over block voting

Context: high-D D4-PQ needs a shortlist.
Decision: default to asymmetric distance computation over decoded blocks,
followed by exact rerank. Keep block voting as a documented negative result.
Why: voting shortlisted 76% of the data and reached only 29.6% recall; ADC
reached 98.6% at 3%.
Consequences: ADC scans all codes unless wrapped in a coarse quantizer (T7).

## ADR-4 - Fixed-radius multi-probe

Context: a query cell alone misses neighbours near cell boundaries.
Decision: probe all D4 cells within a Euclidean radius (`cell_offsets`).
Why: simple, deterministic, and easy to reason about; radius 2.5 gives 99.7%
recall at 8.8% candidates.
Consequences: radius is a tuning knob, not an adaptive bound. A distance-based
stopping rule is future work.

## ADR-5 - Prebuilt static site

Context: Cloudflare Pages kept guessing build settings.
Decision: commit the generated `web/` and leave the CF build command empty with
output directory `web`.
Why: no build dependencies in the deploy; fast, predictable deploys.
Consequences: rebuild and commit `web/` after site changes. CF strips `.html`
from URLs (pretty URLs); internal `.html` links 308-redirect.

## ADR-6 - First real dataset: 20 Newsgroups LSA

Context: synthetic clusters are friendly; we need a real benchmark.
Decision: use 20 Newsgroups -> TF-IDF -> TruncatedSVD 64D as the first real
embedding set, with `load_digits`/Olivetti faces as fallbacks.
Why: no large download, deterministic, real text, and a standard pipeline.
Consequences: LSA is not a neural embedding; results are a sanity check, not a
claim about modern embedding workloads. Add a neural embedding set later.

## ADR-9 - IVFADC with residual D4-PQ

Context: flat ADC scans every code, so high-dimensional search is linear.
Decision: k-means coarse quantizer (`nlist` cells); encode `x - centroid` with
D4-PQ; probe `nprobe` cells, ADC-shortlist, then rerank exactly.
Why: coarse cells cut the scan set, and residual encoding keeps within-cell
variation visible to the quantizer. Encoding raw vectors made codes constant
inside a cell and destroyed recall.
Consequences: `nlist` and `nprobe` are tuning knobs. `nlist` should track the
data's cluster count: too small and cells are heterogeneous, too large and
cells are sparse and need more probes. Report the recall/scan curve, not one
point.

## ADR-8 - Affine normalization before D4 quantization

Context: raw D4-PQ collapsed on real LSA embeddings (mean code 0.1 bits, 5%
recall) because all coordinates sat inside one lattice cell.
Decision: fit a per-block center and scalar scale on the training data before
quantizing, for both the variable-length quantizer and the packed codec.
Why: the lattice has unit cell size; real embeddings often have much smaller
per-block spread, so without scaling every block maps to zero. A scalar scale
per block preserves isotropy within the block.
Consequences: codes are data-dependent and require a fit step. Quantization
error now depends on the scale: the unit-scale variable-length code uses ~2
bits/coordinate and compresses more; packed 6-bit codes use a finer scale and
have much lower MSE. Report both.

## ADR-7 - `labs/` for tracking

Context: long research sessions drift and can be interrupted.
Decision: keep `labs/TASKS.md`, `PRD.md`, `THEOREMS.md`, `LAWS.md`,
`EXPERIMENTS.md`, `DECISIONS.md`, and `GLOSSARY.md` in the repo.
Why: a fresh agent or human can resume from the task list and statuses.
Consequences: update `TASKS.md` before stopping; keep claims honest.
