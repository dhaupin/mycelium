# mycelium

Explorations in 4D geometry, toward a new kind of store.

The current line of inquiry: **duoprisms in R^4** (Cartesian products of two
regular polygons) and what happens when two of them are intersected at
different 4D orientations. The premise is that 4D geometry may offer a richer
computational primitive than the ordinary vector.

## What is here

```
mycelium/geometry/   polytopes, duoprisms, SO(4) rotations + quaternions,
                     projections, convex intersection analysis
mycelium/viz/        self-contained interactive 4D viewer (HTML canvas)
experiments/         reproducible experiments and their outputs
tests/               correctness tests for the geometry core
docs/FINDINGS.md     results so far (including negative results)
```

## Quick start

```bash
pip install -e ".[dev,plot]"

python -m experiments.duoprism_intersection   # write interactive viewers
python -m experiments.duoprism_family_scan    # verify the doubling theorem
python -m pytest -q
```

Then open `experiments/out/index.html` (or serve that directory) to explore the
intersections in 4D: drag to orbit, scroll to zoom, and slide the two plane
controls to rotate the whole configuration.

## Headline result

For a duoprism `{p}x{q}`, intersecting it with a copy rotated by half a polygon
step (`pi/p`) in one plane yields the duoprism `{2p}x{q}`; half steps in both
planes yield `{2p}x{2q}`. Generic rotations instead produce new 240-vertex
polytopes that are not duoprisms. See `docs/FINDINGS.md` for details, formulas,
and the open questions.

## Status

Early research. The geometry core is tested; the store itself does not exist
yet. Next candidate direction: the D4 lattice / 24-cell as a vector-quantization
primitive for keys.