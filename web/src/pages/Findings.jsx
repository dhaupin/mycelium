import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const intersections = [
  ['half step in the p-plane (pi/p)', '{2p} x {q}', '2pq', '2p+q'],
  ['half steps in both planes', '{2p} x {2q}', '4pq', '2p+2q'],
  ['generic (e.g. isoclinic 6 deg)', 'new polytope', '240', '34'],
]

const roadmap = [
  ['Validate the 3D/4D cut-and-project', 'Fix the window and density, then check the point set against known icosahedral diffraction peaks.'],
  ['Exceptional polytopes from deeper intersections', 'Intersect three or more duoprisms, or use {3}x{3}, {4}x{4}, {3}x{5}, and look for the 24-cell, 120-cell, or 600-cell.'],
  ['Algebraic field', 'Determine the exact ring for the {5}x{12} intersection vertices and whether it supports a useful multiplication.'],
  ['Classify the generic 240-vertex polytopes', 'Check whether any are uniform; compute f-vectors and compare against the uniform polychora tables.'],
  ['Parameter sweeps', 'Vary p, q, radii, and rotations; score candidates on symmetry, volume ratio, vertex count, and computation cost.'],
  ['Define an operation', 'A real successor to vectors needs an algebraic or algorithmic win. Quaternion multiplication and exact D4 decoding are the two candidates.'],
]

export default function Findings() {
  const meta = routeMeta('/findings')
  usePageMeta({ siteUrl: site.url, path: '/findings', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Findings &amp; roadmap</p>
          <h1>What the experiments show, including the negative results.</h1>
          <p className="lede">Reproduce everything with the commands at the bottom.</p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">1. Duoprism intersections in 4D</h2>
          <p className="sub">
            A duoprism {'{5}x{12}'} has 60 vertices, 120 edges, 17 facets. Intersecting it with a
            rotated copy gives a convex polytope whose combinatorics are strongly quantized.
          </p>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>rotation</th><th>intersection</th><th>vertices</th><th>facets</th></tr></thead>
              <tbody>
                {intersections.map((row) => (
                  <tr key={row[0]}>{row.map((cell, i) => <td key={i} className={i === 0 ? 'mod' : undefined}>{cell}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="sub">
            The half-step result is exact: a regular p-gon intersected with its pi/p rotation is a
            regular 2p-gon. All 120 tested {'{p}x{q}'} cases match on vertex count, facet count,
            volume, and the fact that every vertex lies on a common 3-sphere. The generic
            240-vertex polytopes are genuinely new and not duoprisms.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">2. Penrose tilings</h2>
          <p className="sub">
            The Penrose rhombus tiling is generated exactly from de Bruijn's pentagrid: five
            families of equally spaced lines. Every edge has length 1, every rhombus has a 72°
            (thick) or 36° (thin) acute angle, and the thick/thin ratio converges to φ = 1.618.
          </p>
          <p className="sub">
            The tiling is the dual of the grid: each pentagonal cell becomes a vertex at{' '}
            <code>P(k) = sum k_j xi_j</code>. This is the everything-fits property: the golden
            ratio is irrational, so the pattern never repeats, yet the matching rules force a
            gap-free tiling.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">3. D4 vector quantization</h2>
          <p className="sub">
            D4 = {'{x in Z^4: sum(x) even}'} is the densest lattice packing in 4D: kissing number
            24, Voronoi cell the 24-cell. We implemented an exact nearest-point decoder and an
            integer key for every lattice point.
          </p>
          <div className="grid">
            <article className="card"><h3>Exact decoder</h3><p>0 mismatches against brute force on 300 random queries. Quantizing is O(1) per vector.</p></article>
            <article className="card"><h3>Better error than Z^4</h3><p>The scale-free second moment is 0.0767 versus 0.0839 for Z^4, an 8.6% reduction at equal point density.</p></article>
            <article className="card"><h3>Integer keys</h3><p>A bijective encode/decode maps each D4 point to one integer; 20,000 quantized vectors produced 19,967 unique keys (max bucket 2).</p></article>
            <article className="card"><h3>ANN index</h3><p>Quantize the query to a cell, search that cell plus its 24 neighbours: 99% recall@1 while examining 36 candidates out of 20,000 (0.18%).</p></article>
          </div>
          <p className="sub">
            Brute force is 0.52 ms/query. This is the concrete database primitive: keys are
            integers, decoding is exact, and the search is bounded by the 24-cell's 24 facets.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">4. Higher dimensions</h2>
          <p className="sub">
            A Penrose tiling is a 2D slice of a 5D cubic lattice. The dimension count is n = d +
            (number of internal dimensions): 2D Penrose: 5D → 2D (3 internal); 3D icosahedral
            quasicrystal: 6D → 3D (3 internal); 4D H4 / 600-cell: 8D → 4D (4 internal).
          </p>
          <p className="sub">
            The 600-cell is the discrete backbone of the 4D case: its 120 vertices are exactly the
            unit quaternions of the binary icosahedral group, and they are closed under quaternion
            multiplication (0 bad products out of 14,400). Caveat: the cut-and-project code for
            3D/4D runs, but the generated 3D point set has not yet been validated as the standard
            icosahedral quasicrystal. Treat it as a framework, not a confirmed result.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">5. Negative results</h2>
          <div className="grid">
            <article className="card"><h3>Not the 600-cell</h3><p>The 120-vertex duoprism intersection is not the 600-cell: quaternion multiplication is not closed on it (all 14,400 tested products over every real axis, up to sign, fall outside the set), its minimum angular separation is 22.7° versus 36°, and the 120-vertex count is a coincidence of 2pq, not an exceptional-group identity.</p></article>
            <article className="card"><h3>Not a duoprism</h3><p>Generic duoprism intersections are not duoprisms: their vertices are not on a common 3-sphere, and their coordinates do not factor into two polygons.</p></article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Roadmap</h2>
          <div className="pipeline">
            {roadmap.map(([title, note], i) => (
              <div className="pipe-step" key={title}><span className="pipe-n">{i + 1}</span><div><strong>{title}</strong><span> {note}</span></div></div>
            ))}
          </div>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>Reproduce</h2>
          <pre className="code">{`python -m experiments.duoprism_intersection
python -m experiments.duoprism_family_scan
python -m experiments.penrose_tiling
python -m experiments.regular_polytopes
python -m experiments.d4_quantization
python -m experiments.build_web   # refresh web/public/data (legacy copier)
npm run build
python -m pytest -q`}</pre>
        </div>
      </section>
    </>
  )
}
