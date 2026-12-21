import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases.json'

const lanes = [
  ['packed-d4 6-bit', '48 B', '92.9%', 'compact'],
  ['packed-residual-e8 6+5', '93 B', '96.8%', 'default'],
  ['packed-e8 7+5', '101 B', '97.4%', 'higher recall'],
]

const registryVersions = [...new Set(releases.registries.map((registry) => registry.version).filter(Boolean))]
const registryLabel = registryVersions.length ? registryVersions.join(', ') : 'no published version'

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
            reads and writes, and one checksummed portable <code>MYCS3</code> snapshot moves
            between them without a service in the middle.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/hobbyist">Start locally</Link>
            <Link className="btn btn-ghost" to="/developer">Build with the API</Link>
            <Link className="btn btn-ghost" to="/agent">Automate it</Link>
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
            <span className="chip">10k x 64D: 0.953 MB compact</span>
            <span className="chip">10k x 64D: 99.0% recall@10</span>
            <span className="chip">Historical MYCS2 918-chunk Vant slice: 21.5 ms load</span>
          </div>
          <p className="sub">
            These are historical receipts from the named test runs, not a claim about your corpus.
            The compact figures are the 10k x 64D receipt; the Node load is the historical
            918-chunk Vant MYCS2 slice. Timings are one local core; results vary by host.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Three properties</h2>
          <p className="sub">What the storage layer is tested for, before any benchmark claims.</p>
          <div className="grid">
            <article className="card">
              <h3><span className="glyph">◆</span> Codes you can decode</h3>
              <p>Every stored vector has a deterministic decoder and a measured error budget. Compact lanes are lossy: you get the quantized vector back, not the original input. No opaque embedding blob and no vendor-only index format.</p>
            </article>
            <article className="card">
              <h3><span className="glyph">◆</span> Portable by default</h3>
              <p>A checksummed MYCS3 snapshot is the interchange format. Python and Node read and write the same bytes, with the same keys and payloads.</p>
            </article>
            <article className="card">
              <h3><span className="glyph">◆</span> A measured frontier</h3>
              <p>E8, D4, residual, packed, and opt-in high-recall lanes are measured on bytes, MSE, recall, and latency. The default lane is explicit and replaceable.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">How it works</h2>
          <p className="sub">Encode once, move bytes, decode the candidates that matter.</p>
          <div className="pipeline">
            <div className="pipe-step"><span className="pipe-n">1</span><div><strong>Encode</strong><span> A vector is quantized to a compact E8 or D4 code with a deterministic decoder.</span></div></div>
            <div className="pipe-step"><span className="pipe-n">2</span><div><strong>Snapshot</strong><span> The code, manifest, and fitted parameters become one checksummed MYCS3 file. Deltas append to a MYCD3 journal.</span></div></div>
            <div className="pipe-step"><span className="pipe-n">3</span><div><strong>Search</strong><span> A query is encoded the same way, candidates come from the code or an index, and the decoded candidates are reranked with exact float32 distance. That is not exact original-vector recall.</span></div></div>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Measured holdout</h2>
          <p className="sub">
            The public holdout is 20 Newsgroups LSA. Recall is against exact brute force, not a
            synthetic self-hit. These are lane receipts on one corpus, not universal ranking
            claims.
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
          <p className="sub">
            Opt-in high-recall lanes (<code>e8-hp</code> and <code>e8-e8</code> at 6+10,
            6+14, and 6+16) are separate from the default. They are measured on real embeddings
            and SIFT, and the default stays <code>packed-residual-e8</code> 6+5. See{' '}
            <a href={`${site.docs.url}/high-recall`}>docs/HIGH_RECALL.md</a>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Run it on your hardware</h2>
          <p className="sub">
            A 60-second smoke, a 24-hour soak, or a SIFT 100k/1M profile with a local HDF5
            dataset each uses one command and writes a durable receipt. Opt in to data-only lane
            solves while you test if you want to contribute to the frontier.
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
              <p>Python and Node read and write MYCS3 snapshots. MYCD3 deltas replay puts and tombstones with CRC32. One-writer local DB with WAL and checksums. SQL, HTTP, replication, branches, and transactions run locally with no hosted service. Published registries serve {registryLabel}. Local version is {releases.local_version}; status is on <Link to="/releases">/releases</Link>.</p>
            </article>
            <article className="card">
              <h3>Not yet</h3>
              <p>Network key-hash shards, multi-writer consensus, cross-shard transactions, and online shard rebalancing. The frontier is corpus-specific, so the project claims no universal ranking.</p>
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
