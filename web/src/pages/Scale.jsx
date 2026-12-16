import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const rows = [
  ['mycelium', 'flat', '149.4', '0.9994', '319.82', '328.04', '334.06', '3.12', '82.5', '4888'],
  ['mycelium', 'e8ivf (nprobe 8)', '149.4', '0.9962', '156.03', '239.32', '251.30', '5.65', '82.9', '7662'],
  ['faiss', 'ivfpq (m 16, nbits 8, nlist 1024, nprobe 128)', '24.7', '0.5639', '1.64', '1.90', '2.22', '605.15', '9.3', '706'],
  ['faiss', 'ivfpq (m 64, nbits 8, nlist 1024, nprobe 256)', '72.7', '0.8748', '8.54', '9.45', '10.70', '116.03', '11.0', '908'],
  ['faiss', 'ivfpq (m 128, nbits 8, nlist 1024, nprobe 64)', '136.7', '0.9630', '4.48', '5.51', '5.99', '219.45', '171.5', '1178'],
  ['faiss', 'flat', '512.0', '0.9991', '47.44', '61.73', '72.72', '20.24', '0.3', '2033'],
  ['faiss', 'ivfflat (nlist 1024, nprobe 32)', '520.5', '0.9751', '0.58', '0.78', '0.90', '1659.98', '6.8', '2262'],
  ['pgvector', 'ivfflat (lists 1024; probes 32)', '550.6', '0.9728', '4.53', '6.56', '7.26', '214.46', '36.2', '1249'],
  ['qdrant', 'hnsw (ef_construct 200, m 16; hnsw_ef 64)', '763.4', '0.9668', '1.14', '1.22', '1.28', '880.37', '261.1', '726'],
  ['faiss', 'hnsw (M 32, efConstruction 200, efSearch 64)', '784.1', '0.9752', '0.22', '0.27', '0.29', '4685.15', '179.1', '3329'],
  ['pgvector', 'hnsw (ef_construction 200, m 16; ef_search 64)', '819.9', '0.9752', '5.39', '6.51', '7.17', '192.84', '343.6', '2129'],
]

export default function Scale() {
  const meta = routeMeta('/scale')
  usePageMeta({ siteUrl: site.url, path: '/scale', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Scale &amp; baselines</p>
          <h1>SIFT1M, one million 128D vectors.</h1>
          <p className="lede">
            S2 first slice: SIFT1M, one million 128D vectors, 1,000 held-out queries, and FAISS,
            pgvector, and Qdrant baselines tuned on a disjoint 200-query slice. This is evidence,
            not a million-scale or SLO claim.
          </p>
          <div className="chips">
            <span className="chip">corpus SHA-256 dd6f0a6e...ca5984</span>
            <span className="chip">base 1,000,000</span>
            <span className="chip">dim 128</span>
            <span className="chip">eval 1000</span>
            <span className="chip">tune 200</span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Recorded S2 table</h2>
          <p className="sub">
            AMD EPYC 9B14, 4 threads, 15.6 GB RAM. Ground truth: ann-benchmarks exact neighbors.
            These are the S2 first-slice rows; later T141/T143/T145 receipts may supersede
            latency or memory, not the baseline comparison.
          </p>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>engine</th><th>index</th><th>bytes / vector</th><th>recall@10</th><th>p50 ms</th><th>p95 ms</th><th>p99 ms</th><th>QPS</th><th>build s</th><th>RSS MB</th></tr></thead>
              <tbody>
                {rows.map((row, i) => (
                  <tr key={i}>{row.map((cell, j) => <td key={j} className={j === 0 ? 'mod' : undefined}>{cell}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="sub">
            Both test runs warm one query before timing. Mycelium's cold first query is recorded
            separately: 1.0 s for flat and 224 s for E8-IVF, which is a full lazy index build. Use
            p50/p95/p99 and warm QPS for the comparison. Later storage/query receipts are in the
            repository: <a href={`${site.repo}/blob/main/labs/reports/T141_COMPACT_STORAGE.md`}>T141</a>,{' '}
            <a href={`${site.repo}/blob/main/labs/data/t143_search.json`}>T143 data</a>, and{' '}
            <a href={`${site.repo}/blob/main/labs/data/t145_snapshot_layout.json`}>T145 data</a>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            <article className="card">
              <h3>What this shows</h3>
              <p>Flat is a correctness baseline. E8-IVF keeps recall above 0.99 while reducing p50 latency, but it is not a competitor-parity claim.</p>
            </article>
            <article className="card">
              <h3>What this is not</h3>
              <p>No universal ranking, no managed cloud service comparison, and no claim that one index wins on every corpus. The receipts are reproducible.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>Receipts</h2>
          <p className="sub">Raw baselines and the full report are committed with the project.</p>
          <div className="cta-row">
            <a className="btn btn-primary" href="/data/s2_baselines.json">Raw baselines JSON</a>
            <a className="btn btn-ghost" href={`${site.repo}/blob/main/labs/reports/S2_BASELINES.md`}>S2 report</a>
          </div>
        </div>
      </section>
    </>
  )
}
