# Findings: intersecting 4D duoprisms

Exploratory results from intersecting two `{5}x{12}` duoprisms ("pitwadips")
in R^4, plus a scan across `{p}x{q}`. Everything here is reproducible with the
scripts in `experiments/`.

## Setup

A duoprism `{p}x{q}` is the Cartesian product of a regular p-gon and q-gon in
two orthogonal planes. `{5}x{12}` has:

- 60 vertices (`5*12`), 120 edges (`2*5*12`), 17 facets (12 pentagonal prisms +
  5 dodecagonal prisms)
- volume = area(p-gon) * area(q-gon) = 7.1329 (unit circumradii)

We intersect it with a rotated copy and analyze the convex intersection
polytope (vertices, facets, 4-volume, and whether all vertices share a radius).

## Result 1: self-alignments are the product symmetry group

The copy coincides with the original (`shared = 60`) exactly when the p-gon
plane is rotated by a multiple of `2*pi/p` and the q-gon plane by a multiple of
`2*pi/q`. That is `C_p x C_q`, order `p*q = 60` for `{5}x{12}`. No other
rotations produce shared vertices.

## Result 2: the half-step doubling theorem (verified on 120 cases)

Rotating one polygon plane by **half a step** (`pi/p`) makes the intersection a
duoprism with that polygon doubled:

| rotation | intersection | vertices | facets |
|---|---|---|---|
| `pi/p` in the p-plane | `{2p} x {q}` | `2pq` | `2p + q` |
| `pi/p` and `pi/q` | `{2p} x {2q}` | `4pq` | `2p + 2q` |

Reason: the intersection of a regular p-gon with its `pi/p` rotation is a
regular 2p-gon, and the other plane is untouched. Consequences, all confirmed
numerically:

- **Volume** = `area(2p-gon, R) * area(q-gon)` with `R = cos(pi/p)/cos(pi/(2p))`.
- **All vertices lie on a common 3-sphere**, because a duoprism's vertices are
  `(2p-gon vertex, q-gon vertex)` and each factor is regular. This explains the
  "isogonal" family seen in the rotation scan: it is just a duoprism, and
  duoprisms are vertex-transitive.
- `family_scan.py` checks vertex count, facet count, volume, and spherical
  vertices across `p in 3..8`, `q in 3..12`, both modes: **120/120 for all four
  properties.**

## Result 3: generic rotations produce genuinely new polytopes

A generic rotation (not a half step) gives a 240-vertex, 34-facet polytope that
is **not** a duoprism. For `{5}x{12}` rotated by an isoclinic 6 degrees:

- 240 vertices, 34 facets, volume 6.8134 (95.5% of the original)
- radius CV 0.0397, so the vertices are *not* on a common sphere
- coordinate projections do not factor into two polygons

The combinatorics are strongly quantized. In a 60x60 grid over independent
`(a, b)` plane rotations, intersection vertex counts were only `{60, 120, 240}`
and facet counts only `{17, 22, 29, 34}`.

## Result 4 (negative): not the 600-cell, not a quaternion group

The half-step intersection has 120 vertices on `S^3`, the same count as the
600-cell / binary icosahedral group. It is tempting to identify them. It does
not hold:

- Quaternion multiplication is **not** closed on the normalized vertex set:
  all 14,400 products (over every choice of real axis, and up to sign) fall
  outside the set.
- The minimal angular separation is 22.7 degrees, versus 36 degrees for the
  600-cell, so it is not a comparable spherical code either.

The 120-count is a coincidence of `2pq` with 120, not an exceptional-group
identity.

## Result 5: Penrose tilings (exact, 2D)

The Penrose rhombus tiling is generated exactly as the dual of de Bruijn's
pentagrid: five families of equally spaced parallel lines. A pentagonal cell
with line indices `k` becomes a vertex at `P(k) = sum_j k_j xi_j`, where `xi_j`
are the five 5th roots of unity. Every edge has length 1, every rhombus has
acute angle 72 degrees (thick) or 36 degrees (thin), and the thick/thin ratio
converges to `phi`.

At radius 34: 4,465 vertices, 4,293 rhombi, thick/thin 1.6289 (phi 1.6180).
This is the "everything fits" property: the golden ratio is irrational, so the
pattern never repeats, yet the matching rules force a gap-free tiling.

## Result 6: what happens in 3D and 4D

A Penrose tiling is a 2D slice of a 5D cubic lattice. The dimension rule is
`n = d + (number of internal dimensions)`:

| physical | lattice | internal | object |
|---|---|---|---|
| 2D | 5D | 3D | Penrose tiling (5-fold, phi) |
| 3D | 6D | 3D | icosahedral quasicrystal |
| 4D | 8D | 4D | H4 / 600-cell analogue |

The cut-and-project engine (`mycelium.geometry.quasicrystal`) implements this
general recipe. The 2D case is exact via the pentagrid; the 3D and 4D
projections run but are **not yet validated** (the 3D point set's coordination
statistics look sparse, so the window or scaling still needs work).

The confirmed 4D objects are the regular polytopes:

- **600-cell**: 120 vertices, 720 edges. Its vertices are exactly the unit
  quaternions of the binary icosahedral group, and they are **closed under
  quaternion multiplication** (0 bad products out of 14,400). Edge length is
  `1/phi`. This is the strongest concrete "successor to vectors" result so far:
  in 4D, rotations are numbers you can multiply.
- **24-cell**: 24 vertices (the D4 roots), 96 edges. D4 is the densest lattice
  packing in 4D and the 24-cell is its Voronoi cell.

Contrast with Result 4: the 120-vertex duoprism intersection is *not* the
600-cell, even though both have 120 vertices on a sphere. Both are now viewable
side by side.

## Open questions

1. **D4 lattice / 24-cell as a vector primitive.** D4 is the densest lattice in
   4D (kissing number 24, Voronoi cell the 24-cell). If the goal is a
   vector-successor for a store (quantization, nearest-neighbour keys, LSH),
   this is the most concrete thread: decode/quantize keys with D4 and use the
   24-cell as the cell.
2. **Validate the 3D/4D cut-and-project.** Fix the window and density, then
   check the point set against known icosahedral diffraction peaks.
3. **Exceptional polytopes from deeper intersections.** Intersect three or more
   duoprisms, or use `{3}x{3}`, `{4}x{4}`, `{3}x{5}` etc., and look for the
   24-cell, 120-cell, or 600-cell.
4. **Algebraic field.** The intersection vertices of `{5}x{12}` should live in
   `Q(zeta_5, zeta_12)` (contains both `sqrt(5)` and `sqrt(3)`). Determine the
   exact ring and whether it supports a useful multiplication.
5. **Classify the generic 240-vertex polytopes.** Are any uniform? Compute
   f-vectors and compare against the uniform polychora tables.
6. **Parameter sweeps.** Vary p, q, radii, and rotations; score candidates on
   symmetry, volume ratio, vertex count, and computation cost.
7. **What operation is actually better than a vector?** The geometry is rich,
   but "successor to vectors" needs a concrete algebraic or algorithmic win.
   Candidates: quaternion multiplication (600-cell) and exact D4 decoding.

## Reproduce

```bash
python -m experiments.duoprism_intersection   # viewers + report.json
python -m experiments.duoprism_family_scan    # 120-case theorem check + CSV
python -m experiments.penrose_tiling          # Penrose viewer + stats
python -m experiments.regular_polytopes       # 600-cell / 24-cell viewers
python -m experiments.build_web               # static site in web/
python -m pytest -q                           # geometry test suite
```
