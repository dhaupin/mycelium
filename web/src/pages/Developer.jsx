import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases_ui.json'

const contract = [
  ['MYCS3', 'magic, compressed manifest, codes, and a SHA-256 trailer over the manifest and codes'],
  ['MYCD3', 'append-only puts and tombstones with a CRC32 per record'],
  ['codec manifest', 'codec id, dimension, bit widths, block count, fitted center/scale, and code width'],
  ['portable shards', 'relative filenames, per-shard SHA-256, and a checksummed top-level manifest'],
]

export default function Developer() {
  const meta = routeMeta('/developer')
  usePageMeta({ siteUrl: site.url, path: '/developer', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Developer lane</p>
          <h1>Choose a lane. Prove it. Ship it.</h1>
          <p className="lede">
            The installed package is small on purpose: <code>MyceliumDB</code>,{' '}
            <code>MyceliumKV</code>, <code>LaneSpec</code>, and <code>SearchSpec</code>. The
            benchmark rig and the browser lab stay outside it.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/install">Install</Link>
            <Link className="btn btn-ghost" to="/scale">See the benchmarks</Link>
          </div>
          <pre className="code">{`pip install mycelium-db       # Python
npm install mycelium-db       # Node
cargo add mycelium-db         # Rust; library crate is mycelium_core`}</pre>
          <p className="sub">
            Local version is {releases.local_version}; registry versions and status are on{' '}
            <Link to="/releases">/releases</Link>. From a checkout, use{' '}
            <code>pip install -e .</code> and the research tree stays available.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Python API</h2>
          <pre className="code">{`from mycelium import LaneSpec, MyceliumDB, MyceliumKV, SearchSpec

with MyceliumDB.open("demo.npz", dim=64, compact=True) as db:
    db.put_many(keys, vectors, payloads)
    hits = db.search(query, k=10, where={"bucket": 2})
    db.export_portable("demo.mycs")`}</pre>
          <p className="sub">
            <code>MyceliumKV</code> is the lower-level store with its own WAL and snapshots.{' '}
            <code>MyceliumDB</code> wraps it with the one-writer lock and context-managed
            lifecycle, and adds portable export. A <code>LaneSpec</code> names the codec, bits,
            transform, search policy, and public/private scope. Changing search policy or
            visibility does not rewrite stored vectors. The search half is lane identity and
            validation metadata today, not a runtime query plan; <code>MYCS3</code> carries the
            codec half.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Node API</h2>
          <pre className="code">{`const { MyceliumSnapshot } = require("mycelium-db");
const snap = await MyceliumSnapshot.load("demo.mycs");
const hits = snap.search(query, 5);
console.log(hits[0].id, hits[0].distance);`}</pre>
          <p className="sub">
            The Node CLI exposes snapshot reads, writes, and verification with stable JSON:
          </p>
          <pre className="code">{`mycelium-db inspect demo.mycs --json
mycelium-db search demo.mycs --vector "[0.1, 0.2, ...]" --k 5 --json`}</pre>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">The file boundary is the contract</h2>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>surface</th><th>what it validates</th></tr></thead>
              <tbody>
                {contract.map(([surface, validates]) => (
                  <tr key={surface}><td className="mod">{surface}</td><td>{validates}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="sub">
            Readers reject an unknown codec, a code width that disagrees with the manifest, a bad
            checksum, a truncated file, or a delta with a broken CRC. Those are errors, not silent
            fallbacks.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Prove a lane</h2>
          <pre className="code">{`python -m experiments.lane_sweep
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5 --output /tmp/lane-result.json
python -m experiments.lane_submit --result /tmp/lane-result.json
python -m experiments.algo_arena --check-submission /tmp/proposal.json
python scripts/ops/audit.py solve --jobs 20`}</pre>
          <p className="sub">
            Each lane is a data-only spec: codec, bits, transform, search policy, and visibility.
            A private lane stays local until <code>mycelium export ... --release-lane</code>{' '}
            writes the codec recipe into one portable file. Private visibility is publication
            control, not encryption. The output is bytes per code, MSE, recall, and latency.
          </p>
          <div className="community-actions">
            <a className="btn btn-ghost" href={`${site.docs.url}/audit`}>Run a community audit</a>
            <a className="btn btn-ghost" href={`${site.docs.url}/codec-proposals`}>Propose a codec</a>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What can change without rewriting bytes</h2>
          <div className="grid">
            <article className="card"><h3>Search policy</h3><p>Flat, adc, ivf, graph, or exact, with an optional reranked candidate budget. The search half is lane metadata today, not a runtime query plan; <code>MYCS3</code> stores the codec half.</p></article>
            <article className="card"><h3>Filters and ranges</h3><p>Payload predicates with a payload index or scan plan that <code>--explain</code> shows; key ranges and cursors in scan, count, and delete.</p></article>
            <article className="card"><h3>Shard fanout</h3><p>Routed shards search in parallel with <code>search_workers</code>; the <code>(distance, key)</code> merge order stays deterministic.</p></article>
            <article className="card"><h3>Runtime</h3><p>Python and Node read and write the same portable file.</p></article>
          </div>
        </div>
      </section>
    </>
  )
}
