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

## Lane rate floor

**RF-1 (crude bytes floor).** For a corpus of `N` vectors in dimension `d` with mean
per-dimension variance `var`, a lane whose codec reconstructs with MSE `D` has the crude floor
`floor_bits = max(log2(N/10), (d/2) * log2(var/D))` and ratio `bytes * 8 / floor_bits`. The first
term is a cell-count requirement (distinguish at least `N/10` groups to resolve the 10-neighbour
set); the second is the Gaussian rate-distortion function, exact for a Gaussian source and a
reference otherwise. Status: verified on `synthetic-64`, `fixed-64/128/384/768`, and
`digits-64`; every lane sits at ratio >= 1.6. The default `e8 6+5` is 1.72-1.86 on 64D/128D and
2.19-2.50 at 384D/768D; `d4 q8` is 1.95-3.38. Code: `scripts/lane_rate_floor.py`.

**RF-2 (d4 wins bytes, not rate efficiency).** At 384D and 768D, `d4 4x8` spends fewer bytes than
`e8 6+5`, but its much higher MSE leaves it further from the floor (2.76x and 3.38x versus 2.19x
and 2.50x). Bytes and rate efficiency are different questions. Status: verified on the same six
profiles.

## Open

- A recall bound for fixed-radius multi-probe search as a function of cell
  density and data distribution.
- Whether an 8D E8 product quantizer dominates 4D D4 at equal bits on real
  embeddings.
- Whether the duoprism intersection family contains other exceptional
  polytopes under non-generic rotations.
