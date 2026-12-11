# T11: bounded duoprism / exceptional-polytope sweep

Date: 2026-12-11
Status: **rejected** for the named exceptional polytopes; the distinct-candidate
clause is supported
Harness: `python -m experiments.duoprism_exceptional`
Data: `labs/data/t11_duoprism_sweep.json`

## Hypothesis (stated before the run)

> A non-generic rotation, or a `{3}x{3}`, `{4}x{4}`, or `{3}x{5}` duoprism
> intersection, yields a known exceptional polytope (24-cell, 120-cell, or
> 600-cell) or a reproducible candidate with a distinct vertex/edge/f-vector
> signature.

The sweep is a fixed rational angle grid, so it needs no seed. `random_so4(seed=0)`
is included only as a seeded generic control.

## Method

`experiments/duoprism_exceptional.py` intersects each duoprism with a rotated
copy using the existing harness (`mycelium.geometry.duoprism`,
`mycelium.geometry.rotation`, `mycelium.geometry.intersection`). Every
intersection gets a full f-vector `(V, E, F, C)`:

- `V` from `HalfspaceIntersection` on the union of both facet sets,
- `E` from `intersection.hull_edges` (the true 1-skeleton),
- `C` from deduplicated Qhull facet hyperplanes,
- `F` by summing each 3D cell's 2-faces and halving.

The f-vector routine is validated against the textbook signatures it has to
distinguish:

| polytope | V | E | F | C |
| --- | ---: | ---: | ---: | ---: |
| 8-cell | 16 | 32 | 24 | 8 |
| 16-cell | 8 | 24 | 32 | 16 |
| 24-cell | 24 | 96 | 96 | 24 |
| 600-cell | 120 | 720 | 1200 | 600 |

The harness recomputes the four constructible signatures on every run
(`f_vector_self_check` in the JSON) and exits non-zero if any of them drifts.
The 120-cell has no constructor in this repo (`regular_polytopes.cell120`
raises), so its published `(600, 1200, 720, 120)` is used for comparison only.

Sweep coverage, 6,441 deterministic cases:

| family | cases | definition |
| --- | ---: | --- |
| plane-preserving | 1,728 | `R = R_xy(a) + R_zw(b)`, `a,b` on the rational grid |
| plane-mixing | 4,704 | `R = R_xz(a) + R_yw(b)` or `R = R_xw(a) + R_yz(b)` |
| random control | 3 | `random_so4(seed=0)` |
| cross | 6 | two different duoprisms, identity and half-step |

The grid is `0` plus `2*pi*k/m` for `m` in `{3,4,5,6,8,10,12}`, `k = 1..m//2`,
plus four generic angles (`0.37`, `1.0`, `pi/7`, `pi/11`) in the mixing family.
Negative angles are omitted: a coordinate reflection maps the duoprism to
itself and sends `R(a)` to `R(-a)`, so the f-vector is unchanged. Spot-checked
on nine sign-flipped pairs across the three duoprisms, all identical.

## Result: no exceptional signature appears

- Signature matches against 24-cell, 120-cell, 600-cell: **0 of 6,441**.
- Maximum vertex count: **71**, against 120 for the 600-cell and 600 for the 120-cell.
- Maximum mean vertex degree: **6.0**, against 8 for the 24-cell
  (`2E/V = 2*96/24 = 8`).
- 150 distinct f-vectors; the largest is `(71, 142, 87, 16)` from `{3}x{5}` with
  `R = R_yz(1.0 rad) + R_xw(4*pi/5)`.

The sweep does reach `V = 24`, which is the 24-cell's vertex count. It never
reaches `E = 96`; only two signatures at `V = 24` occur, `(24, 49, 36, 11)` and
`(24, 51, 39, 12)`. The closest approach to the 24-cell is 45 edges short, and
to the 600-cell 49 vertices and 578 edges short.

## Structural result: plane-preserving rotations are always duoprisms

If `R = R_xy(a) + R_zw(b)` then `R` preserves the two polygon planes, so

```text
A n R.A = (P x Q) n (R_xy P x R_zw Q) = (P n R_xy P) x (Q n R_zw Q),
```

a product of two 2D convex polygons, i.e. a duoprism with `n_p, n_q` sides where
`n_p <= 2p` and `n_q <= 2q`. A duoprism's f-vector is `(n_p n_q, 2 n_p n_q,
n_p n_q + n_p + n_q, n_p + n_q)`.

This was verified, not just stated: all **1,728 / 1,728** plane-preserving cases
match `V = n_p * n_q` from an independent 2D polygon intersection, and all
**1,728 / 1,728** match the duoprism f-vector formula `(V, 2V, V+C, C)`.

That proves the named polytopes cannot appear in this family:

| polytope | requirement | duoprism consequence |
| --- | --- | --- |
| 24-cell | `E = 4V` | duoprisms have `E = 2V` |
| 600-cell | `V = 120`, `E = 6V` | `V <= 4pq <= 64` for the three duoprisms, `E = 2V` |
| 120-cell | `V = 600`, `C = 120` | `V <= 64`; and `n_p n_q = 600`, `n_p + n_q = 120` has no integer solution |

Probe cases confirm the structure (all vertices degree 4):

| duoprism | rotation | V | (V, E, F, C) | expected |
| --- | --- | ---: | --- | --- |
| `{4}x{4}` | identity | 16 | (16, 32, 24, 8) | tesseract |
| `{4}x{4}` | `R_xy(pi/4)` | 32 | (32, 64, 44, 12) | `{8}x{4}` |
| `{4}x{4}` | `R_xy(pi/4) + R_zw(pi/4)` | 64 | (64, 128, 80, 16) | `{8}x{8}` |
| `{3}x{3}` | identity | 9 | (9, 18, 15, 6) | `{3}x{3}` |
| `{3}x{3}` | `R_xy(pi/3)` | 18 | (18, 36, 27, 9) | `{6}x{3}` |
| `{3}x{3}` | `R_xy(pi/3) + R_zw(pi/3)` | 36 | (36, 72, 48, 12) | `{6}x{6}` |
| `{3}x{5}` | identity | 15 | (15, 30, 23, 8) | `{3}x{5}` |
| `{3}x{5}` | `R_xy(pi/3) + R_zw(pi/5)` | 60 | (60, 120, 76, 16) | `{6}x{10}` |

Plane-mixing rotations break the product structure, so they are the only place
an exceptional signature could hide. They do not: 4,704 cases, maximum `V = 71`,
maximum mean degree 6.0, zero matches.

## Distinct candidates (the supported half of the hypothesis)

The sweep does produce reproducible, non-duoprism signatures. The largest is

```text
duoprism   {3}x{5}
rotation   R = R_yz(1.0) @ R_xw(4*pi/5)
V, E, F, C 71, 142, 87, 16
degrees    all 4 (simple polytope)
edges      142, 71 distinct lengths, cv 0.632
volume     1.796804 (ratio 0.581745 of the {3}x{5})
euler      V - E + F - C = 0
```

This is a distinct signature with no known name. It is not a candidate for a
lane: it is a geometry result only. It is reproducible from the command below.

## Verdict

**rejected** for the named exceptional polytopes. The 24-cell, 120-cell, and
600-cell do not appear in the sweep, and for the plane-preserving family they
are excluded by the product theorem rather than by sampling. The secondary
"distinct candidate" clause is supported.

Negative result kept: non-generic rotations of small duoprisms stay inside the
duoprism family, and plane-mixing rotations produce irregular simple polytopes
with at most 71 vertices, never an exceptional one.

## Reproduce

```bash
python -m experiments.duoprism_exceptional
python -m experiments.duoprism_exceptional --full --json /tmp/t11.json
```

The largest case alone:

```python
import numpy as np
from mycelium.geometry.duoprism import duoprism
from mycelium.geometry.rotation import general_rotation
from experiments.duoprism_exceptional import measure

V = duoprism(3, 5).vertices
R = general_rotation({"xw": 4 * np.pi / 5, "yz": 1.0})
print(measure(V, V @ R.T, 3, 5)["signature"])  # [71, 142, 87, 16]
```

Runtime is about 55 s in this sandbox. Output is deterministic; no RNG is used except
the labelled `random_so4(seed=0)` control.

## Caveats

- The sweep is bounded, not exhaustive over `SO(4)`. The plane-preserving
  exclusion is a proof; the plane-mixing exclusion is measured over 4,704 cases.
- An f-vector match is necessary, not sufficient, for congruence. No case even
  reaches that test.
- Vertex counts are scale-invariant, so the rejection does not depend on the
  unit circumradius of the input polygons.
- `F` is computed per cell; a degenerate cell with fewer than 3 vertices is
  skipped. No case in the sweep hit that path.

## Files

- `experiments/duoprism_exceptional.py`
- `labs/data/t11_duoprism_sweep.json`
- `tests/test_duoprism_exceptional.py`
