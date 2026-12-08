# THEOREMS

Status: `proved` (we have a proof/construction and a check), `known` (standard,
with a reference), `verified` (test/experiment only), `open`.

## D4 and the 24-cell

**D4-1 (lattice).** `D4 = {x in Z^4 : sum(x) is even}` is a lattice of
covolume 2. Status: known. Reference: Conway & Sloane, *Sphere Packings,
Lattices and Groups*.

**D4-2 (optimality).** D4 is the densest lattice packing in 4D; kissing number
24; Voronoi cell is the regular 24-cell. Status: known. Reference: same.

**D4-3 (decoding).** Round the input to `Z^4`. If the sum is even, that is the
nearest D4 point. If odd, change the coordinate with the largest fractional
deviation by one step away from the input. This is exact. Status: proved by
the standard parity argument; verified against brute force on 300 random
queries (0 mismatches). Code: `mycelium/lattice/d4.py::nearest_d4`.

**D4-4 (Voronoi vertices).** The D4 Voronoi cell has 24 vertices: the
permutations of `(+-1,0,0,0)` and `(+-1/2,+-1/2,+-1/2,+-1/2)`. It has 96 edges.
Status: known; verified in `voronoi_vertices()` and the D4 viewer.

**D4-5 (normalized second moment).** At equal point density, D4 has a lower
second moment than Z4: `G(D4) ~= 0.0766` versus `G(Z4) ~= 0.0833`, about 8.6%
lower. Status: known/verified on 40k uniform samples. Note raw MSE is not
comparable because D4 has covolume 2; normalize by `det^(2/d)`.

**D4-6 (integer key).** Zigzag each coordinate and apply the Cantor pairing
four times. This is a bijection from `Z^4` to `N`, hence from D4 points to
integers. Status: proved by construction; verified by encode/decode round-trip.
Code: `encode`/`decode` in `d4.py`.

**D4-7 (24 neighbours).** The 24 minimal nonzero vectors are
`{+-e_i +- e_j : i < j}`, norm `sqrt(2)`. These are the kissing vectors and the
cell-adjacency directions. Status: known; verified.

## Product quantization

**PQ-1 (block decomposition).** If `D = 4m`, splitting a vector into `m` 4D
blocks and quantizing each block to D4 gives a code of `m` integers. The
squared reconstruction error is the sum of block errors. Status: proved
(definition); verified by tests.

**PQ-2 (ADC).** For a query `q` and stored codes `c_i`, the asymmetric
distance `sum_b ||q_b - decode(c_i,b)||^2` equals the squared distance to the
decoded vector. Ranking by ADC then reranking with original vectors is
consistent. Status: proved; verified by exact search with full candidates.

## Quasicrystal geometry

**Q-1 (Penrose).** The 2D Penrose tiling is a cut-and-project of a 5D cubic
lattice through a 2D irrational plane. Status: known; the pentagrid generator
matches the thick/thin counts (verified).

**Q-2 (duoprism intersection).** Intersecting a duoprism with a rotated copy
produces a 240-vertex polytope whose structure depends on the rotation. The
120-vertex case is not the 600-cell. Status: verified (14,400/14,400 products
leave the set; minimum angle 22.7 degrees vs 36 degrees). Reference:
`docs/FINDINGS.md`.

**Q-3 (600-cell).** The 120 vertices of the 600-cell are the unit quaternions
and are closed under quaternion multiplication. Status: known; verified.

## Open

- A recall bound for fixed-radius multi-probe search as a function of cell
  density and data distribution.
- Whether an 8D E8 product quantizer dominates 4D D4 at equal bits on real
  embeddings.
- Whether the duoprism intersection family contains other exceptional
  polytopes under non-generic rotations.
