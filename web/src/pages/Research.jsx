import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const cards = [
  { href: '/penrose', title: 'Penrose tiling', text: '2D aperiodic, five-fold, golden ratio.', color: '#ffbf69' },
  { href: '/duoprism', title: 'Duoprisms', text: '{5}x{12} intersections and rotated copies in 4D.', color: '#6ab7ff' },
  { href: '/600cell', title: '600-cell', text: '120 vertices, the unit quaternions, closed under multiplication.', color: '#c6a2ff' },
  { href: '/24cell', title: '24-cell', text: 'The D4 lattice Voronoi cell and the densest 4D lattice packing.', color: '#7ef0b2' },
  { href: '/d4', title: 'D4 quantizer', text: 'Exact nearest-point keys and 24-cell search.', color: '#6ab7ff' },
  { href: '/findings', title: 'Findings', text: 'What worked, what did not, and what is still open.', color: '#ff7aa2' },
  { href: '/succession', title: 'Succession', text: 'One corpus across exact, D4, E8, shard, and portable generations.', color: '#ffbf69' },
  { href: '/d4-store', title: 'Store proof', text: 'Recall, candidates, snapshot size, and runtime parity.', color: '#7ef0b2' },
  { href: '/lanes', title: 'Lane frontier', text: 'Measured E8/D4 codecs and the promotion rules.', color: '#c6a2ff' },
  { href: '/lab', title: 'Browser lab', text: 'Opt-in local lane sweep in a Web Worker.', color: '#ff7aa2' },
]

export default function Research() {
  const meta = routeMeta('/research')
  usePageMeta({ siteUrl: site.url, path: '/research', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Research</p>
          <h1>The geometry behind the store.</h1>
          <p className="lede">
            mycelium started as a question about 4D geometry. Some of those experiments became a
            codec; some stayed negative results. Both are part of the record.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            {cards.map((card) => (
              <Link className="card" to={card.href} key={card.href}>
                <div className="bar" style={{ background: card.color }} />
                <h3>{card.title}</h3>
                <p>{card.text}</p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What is verified</h2>
          <ul className="sub">
            <li>The 2D Penrose pentagrid, the duoprism doubling theorem, and the 600-cell/24-cell constructions are exact in the committed tests.</li>
            <li>D4 quantization matches brute force on the tested cells; the integer key is bijective on the sampled range.</li>
            <li>Python and Node round-trip the same <code>MYCS3</code> snapshots and <code>MYCD3</code> deltas.</li>
            <li>The lane frontier and real-corpus holdout are reproducible from committed reports.</li>
          </ul>
          <h2 className="section-title">What is still a first pass</h2>
          <ul className="sub">
            <li>The 3D/4D cut-and-project code runs, but has not been validated against known icosahedral diffraction data.</li>
            <li>Generic duoprism intersections are not duoprisms; the 120-vertex case is not the 600-cell.</li>
            <li>Network shards, multi-writer replication, consensus, and cross-shard transactions are outside the current contract. Local one-way replication and an HTTP target exist.</li>
            <li>Synthetic 100% recall is not a real-corpus claim.</li>
          </ul>
          <h2 className="section-title">Why a store cares</h2>
          <p className="sub">
            The useful thread is not that 4D is exotic. It is that a lattice gives a decodable code
            with a bounded error and an integer key. D4 and E8 make that concrete: a vector becomes
            a short code, the code decodes back to a vector, and a reranker can use the decoded
            value. The geometry lab is where those choices were tested.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/d4-store">Read the store proof</Link>
            <Link className="btn btn-ghost" to="/findings">Read the findings</Link>
          </div>
        </div>
      </section>
    </>
  )
}
