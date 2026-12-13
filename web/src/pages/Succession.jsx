import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const generations = [
  ['exact-flat', '128', '0.00000000', '0.000000', '100.0%', '32827', '256.46'],
  ['d4-6', '128', '0.07358362', '0.109698', '95.0%', '9299', '72.65'],
  ['e8-6-5', '128', '0.00012031', '0.003045', '98.8%', '15134', '118.23'],
  ['e8-6-5-chained', '128', '0.07377803', '0.110738', '95.0%', '14289', '111.63'],
  ['e8-4-shard', '128', '0.00022399', '0.007408', '98.8%', '21440', '167.50'],
  ['portable-e8', '128', '0.00012031', '0.003045', '98.8%', '14072', '109.94'],
]

const checks = [
  'exact generation', 'd4 succession', 'e8 succession', 'chained d4 -> e8',
  'sharded succession', 'portable succession', 'sharded portable', 'rollback',
  'post-succession mutation', 'empty corpus', 'truncation rejected', 'portable tamper rejected',
]

export default function Succession() {
  const meta = routeMeta('/succession')
  usePageMeta({ siteUrl: site.url, path: '/succession', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Storage succession</p>
          <h1>A corpus must survive the storage mechanism.</h1>
          <p className="lede">
            This proof moves one deterministic corpus through an exact snapshot, D4, E8, a
            chained lossy transition, four shards, and a portable MYCS3 file. Keys and payloads
            stay exact; compact generations report reconstruction error and recall instead of
            claiming byte equality.
          </p>
          <div className="chips">
            <span className="chip">status proven</span>
            <span className="chip">records 128</span>
            <span className="chip">dim 64</span>
            <span className="chip">seed 7</span>
            <span className="chip">selected successor e8-6-5</span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Generations</h2>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>generation</th><th>count</th><th>MSE</th><th>max error</th><th>recall@10</th><th>bytes</th><th>B/vector</th></tr></thead>
              <tbody>
                {generations.map((row) => (
                  <tr key={row[0]}>{row.map((cell, i) => <td key={i} className={i === 0 ? 'mod' : undefined}>{cell}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What else is checked</h2>
          <div className="chips">
            {checks.map((check) => <span className="chip" key={check}>{check}</span>)}
          </div>
          <p className="sub">
            Post-migration mutation: 136 records after 16 inserts and 8 deletes, MSE{' '}
            <code>0.00013926</code>, recall@10 <code>100.0%</code>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            <article className="card">
              <h3>Least-volatile policy</h3>
              <p>Fewest changed generation fields wins first, then reconstruction loss, then bytes. The proof selects e8-6-5: it changes only compact from the exact generation, while D4 also changes the codec.</p>
            </article>
            <article className="card">
              <h3>Rejection boundary</h3>
              <p>A candidate that exceeds 1.0 MSE, falls below 0.9 recall, or changes more than 3 fields is rejected.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>Boundaries</h2>
          <p className="sub">
            This is a local, one-writer proof. It does not claim distributed succession, online
            migration under load, arbitrary third-party codecs, or real-embedding quality. The
            report is evidence, not a default-lane change.
          </p>
          <a className="btn btn-ghost" href="/data/succession_report.json">Raw report: succession</a>
        </div>
      </section>
    </>
  )
}
