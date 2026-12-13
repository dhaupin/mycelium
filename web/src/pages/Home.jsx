import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const lanes = [
  ['packed-d4 6-bit', '48 B', '92.9%', 'smallest code'],
  ['packed-residual-e8 6+5', '93 B', '96.8%', 'default'],
  ['packed-e8 7+5', '101 B', '97.4%', 'accuracy lane'],
]

export default function Home() {
  const meta = routeMeta('/')
  usePageMeta({ siteUrl: site.url, path: '/', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">
            {site.name} <span className="dot">·</span> {site.badge} <span className="dot">·</span> MIT
          </p>
          <h1>A database engine for geometric vector codes.</h1>
          <p className="lede">
            Mycelium stores vectors as compact, decodable E8 and D4 codes. Python writes, Node
            reads and writes, and one checksummed snapshot moves between them without a service
            in the middle.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/hobbyist">Start in ten minutes</Link>
            <Link className="btn btn-ghost" to="/developer">Build with the API</Link>
          </div>
          <p className="sub">
            Package <code>mycelium-db</code> on npm, PyPI, and crates.io · Python{' '}
            <code>import mycelium</code> · Node CLI <code>mycelium-db</code>
          </p>
          <pre className="code">
            <span className="cm">$ pip install mycelium-db</span>{'\n'}
            <span className="kw">from</span> mycelium <span className="kw">import</span> MyceliumDB{'\n'}
            <span className="kw">with</span> MyceliumDB.open(<span className="ok">"notes.npz"</span>, dim=<span className="ok">64</span>, compact=<span className="kw">True</span>) <span className="kw">as</span> db:{'\n'}
            {'    '}db.put_many(keys, vectors, payloads){'\n'}
            {'    '}hits = db.search(query, k=<span className="ok">5</span>){'\n'}
            {'    '}db.export_portable(<span className="ok">"notes.mycs"</span>)
          </pre>
          <div className="chips">
            <span className="chip">93 B per 64D E8 code</span>
            <span className="chip">0.953 MB compact snapshot</span>
            <span className="chip">99.0% recall@10</span>
            <span className="chip">21.5 ms Node load</span>
          </div>
          <p className="sub">
            Measured on the committed fixed corpus and the 918-document Vant slice. Timings are
            one local core; they are receipts, not promises.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Three promises</h2>
          <p className="sub">What the storage layer guarantees, before any benchmark claims.</p>
          <div className="grid">
            <article className="card">
              <h3><span className="glyph">◆</span> Codes you can decode</h3>
              <p>Every stored vector has an exact decoder and a known error budget. No opaque embedding blob and no vendor-only index format.</p>
            </article>
            <article className="card">
              <h3><span className="glyph">◆</span> Portable by default</h3>
              <p>A checksummed MYCS3 snapshot is the interchange format. Python and Node read the same bytes, with the same keys and payloads.</p>
            </article>
            <article className="card">
              <h3><span className="glyph">◆</span> A frontier, not magic</h3>
              <p>E8, D4, residual, and packed lanes are measured on bytes, MSE, recall, and latency. The default lane is explicit and replaceable.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">How it works</h2>
          <p className="sub">Encode once, move bytes, decode the candidates that matter.</p>
          <div className="pipeline">
            <div className="pipe-step"><span className="pipe-n">1</span><div><strong>Encode</strong><span> A vector is quantized to a compact E8 or D4 code with an exact decoder.</span></div></div>
            <div className="pipe-step"><span className="pipe-n">2</span><div><strong>Snapshot</strong><span> The code, manifest, and fitted parameters become one checksummed MYCS3 file. Deltas append to a MYCD3 journal.</span></div></div>
            <div className="pipe-step"><span className="pipe-n">3</span><div><strong>Search</strong><span> A query is encoded the same way, candidates come from the code or an index, and the decoded vector reranks them exactly.</span></div></div>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Proof, not vibes</h2>
          <p className="sub">
            The public holdout is 20 Newsgroups LSA. Recall is against exact brute force, not a
            synthetic self-hit.
          </p>
          <div className="table-wrap">
            <table className="attacks">
              <thead>
                <tr><th>lane</th><th>bytes / 64D vector</th><th>real holdout recall@10</th><th>role</th></tr>
              </thead>
              <tbody>
                {lanes.map(([lane, bytes, recall, role]) => (
                  <tr key={lane}><td className="mod">{lane}</td><td>{bytes}</td><td>{recall}</td><td>{role}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Run it on your hardware</h2>
          <p className="sub">
            A 60-second smoke, a 24-hour soak, or a SIFT 100k/1M profile uses one command and a
            durable receipt. Opt in to data-only lane solves while you test if you want to
            contribute to the frontier.
          </p>
          <div className="cta-row">
            <a className="btn btn-primary" href={`${site.docs.url}/audit`}>Open the community audit ladder</a>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What is real</h2>
          <div className="grid">
            <article className="card">
              <h3>Shipping today</h3>
              <p>Python and Node read and write MYCS3 snapshots. MYCD3 deltas replay puts and tombstones with CRC32. One-writer local DB with WAL and checksums. Registry installs at 0.2.0.</p>
            </article>
            <article className="card">
              <h3>Not yet</h3>
              <p>Multi-writer consensus, cross-shard transactions, online shard rebalancing, and universal ranking claims. The frontier is corpus-specific.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>From the geometry lab</h2>
          <p className="sub">
            Mycelium started as a question about 4D geometry: can a lattice, a quasicrystal, or
            the 600-cell become a useful storage primitive? The store is the part that survived
            contact with benchmarks. The geometry notes and viewers are still public.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/research">Explore the geometry lab</Link>
            <a className="btn btn-ghost" href={site.repo}>Read the source</a>
            <a className="btn btn-ghost" href={`${site.docs.url}/`}>Read the docs</a>
          </div>
        </div>
      </section>
    </>
  )
}
