import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import laneTables from '../data/lane_tables.json'
import liveFrame from '../../public/data/live-frame.json'
import { LaneFrame } from '../components/LiveFrame.jsx'

const CANDIDATES_URL = '/data/codec_candidates.json'
const VERIFIED_URL = '/data/verified_lane_results.json'
const FRONTIER_URL = '/data/lane_frontier.json'

function metricValue(value, digits) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

function CandidateLedger() {
  const [data, setData] = useState({ rows: [], pareto: [] })
  useEffect(() => {
    let live = true
    fetch(CANDIDATES_URL)
      .then((response) => response.json())
      .then((json) => { if (live) setData({ rows: json?.rows || [], pareto: json?.pareto || [] }) })
      .catch(() => {})
    return () => { live = false }
  }, [])
  const { rows, pareto } = data
  return (
    <section className="section" id="verified-candidates">
      <div className="wrap" data-testid="codec-candidate-ledger">
        <h2 className="section-title">Verified candidate ledger</h2>
        <p className="sub">
          Locally reproduced rows. Verification does not promote a lane or change the default;
          declared status and default-lane decisions stay separate. Rebuild with{' '}
          <code>scripts/codec_ledger.py build</code> from data-only JSON; commands are never
          executed. Loads only the committed{' '}
          <a href={CANDIDATES_URL}><code>codec_candidates.json</code></a>; this page does not upload data.
        </p>
        <p className="sub" data-testid="codec-ledger-summary">{rows.length} verified candidates · {pareto.length} Pareto rows · promotion status not-promoted</p>
        <ul className="sub" data-testid="codec-candidate-table">
          {rows.map((row) => {
            const m = row.metrics || {}
            return <li key={`${row.spec_hash}|${row.corpus_profile}|${row.bench_backend}|${row.search_profile}`}><code>{row.lane_id}</code> — <code>{row.corpus_profile}</code> · {row.bench_backend || 'compute'} · {row.search_profile} · bytes/code {m.bytes_per_code ?? '—'} · MSE {metricValue(m.mse, 6)} · recall@10 {metricValue(m.recall_at_10, 4)} · queries {m.query_count ?? '—'}</li>
          })}
        </ul>
        <h3>Pareto frontier</h3>
        <p className="sub" data-testid="codec-pareto">
          {pareto.map((entry) => `${entry.lane_id} (${entry.corpus_profile}/${entry.bench_backend || 'compute'}, bytes ${entry.bytes_per_code}, MSE ${metricValue(entry.mse, 6)}, recall@10 ${metricValue(entry.recall_at_10, 4)})`).join(' · ')}
        </p>
      </div>
    </section>
  )
}

function VerifiedResults() {
  const [state, setState] = useState({ results: [], status: 'Loading verified lane results...' })
  useEffect(() => {
    let live = true
    fetch(VERIFIED_URL)
      .then((response) => {
        if (!response.ok) throw new Error('verified results request failed')
        return response.json()
      })
      .then((json) => {
        if (!live) return
        setState({
          results: Array.isArray(json?.results) ? json.results : [],
          status: '',
        })
      })
      .catch(() => {
        if (live) setState({ results: [], status: 'The verified-results JSON could not be loaded.' })
      })
    return () => { live = false }
  }, [])
  const { results, status } = state
  return (
    <section className="section" id="verified-results">
      <div className="wrap" data-testid="lane-verified-results">
        <h2 className="section-title">Verified lane results</h2>
        <p className="sub">
          Attested lane-result issues reproduced by the trusted default-branch workflow. Every row
          links to its issue, the trusted commit that did the reproduction, and the signed
          attestation proof. A verified result does not promote a lane or change the default.
        </p>
        {status && <p className="sub" role="status">{status}</p>}
        <p className="sub" data-testid="verified-results-summary">
          {results.length} attested result{results.length === 1 ? '' : 's'} recorded.
        </p>
        {results.length === 0 && !status ? (
          <div className="card">
            <h3>No attested lane results recorded yet</h3>
            <p>When the trusted workflow reproduces a lane-result issue, its signed result is published here.</p>
          </div>
        ) : (
          <ul className="sub" data-testid="verified-results-list">
            {results.map((entry) => {
              const issue = entry.issue || {}
              const measured = entry.measured_metrics || {}
              const proof = entry.attestation || {}
              return (
                <li key={`${issue.number}|${issue.body_sha256 || ''}`}>
                  <a href={`${site.repo}/issues/${issue.number}`}>#{issue.number}</a>{' '}
                  {issue.title} · <code>{entry.lane_id}</code> · <code>{entry.corpus_profile}</code> ·{' '}
                  <strong>{entry.reproduced ? 'reproduced' : 'not reproduced'}</strong> · bytes/code{' '}
                  {measured.bytes_per_code ?? '—'} · MSE {metricValue(measured.mse, 6)} · recall@10{' '}
                  {metricValue(measured.recall_at_10, 4)} · <a href={`${site.repo}/commit/${encodeURIComponent(String(entry.trusted_commit || ''))}`}>trusted commit</a>{' '}
                  · <a href={proof.url} rel="noopener noreferrer">attestation proof</a>
                  {entry.recorded_at ? <span> · recorded {entry.recorded_at}</span> : null}
                </li>
              )
            })}
          </ul>
        )}
        <p className="sub">
          Source: <a href={VERIFIED_URL}><code>verified_lane_results.json</code></a>. Data only; this page does not upload data.
        </p>
      </div>
    </section>
  )
}

function FrontierCost() {
  const [state, setState] = useState({ data: null, status: 'Loading floor and cost data...' })
  useEffect(() => {
    let live = true
    fetch(FRONTIER_URL)
      .then((response) => {
        if (!response.ok) throw new Error('lane frontier request failed')
        return response.json()
      })
      .then((json) => {
        if (!live) return
        if (!json || !Array.isArray(json.rows)) throw new Error('lane frontier has no rows')
        setState({ data: json, status: '' })
      })
      .catch(() => {
        if (live) setState({ data: null, status: 'The lane frontier floor data is not published in this build.' })
      })
    return () => { live = false }
  }, [])
  const { data, status } = state
  const rows = data?.rows || []
  const budget = data?.budget_ms
  return (
    <section className="section" id="frontier-floor">
      <div className="wrap" data-testid="lane-frontier-floor">
        <h2 className="section-title">Rate floor and search cost</h2>
        <p className="sub">
          RF-1 compares bytes per code with the rate-distortion floor for the measured MSE. A ratio
          above 1 means the lane uses more bytes than that floor. Search time and the budget flag
          show whether a frontier row fits the declared latency budget.
        </p>
        {status && <p className="sub" role="status">{status}</p>}
        {rows.length > 0 ? (
          <>
            <p className="sub" data-testid="lane-frontier-summary">
              {rows.length} frontier row{rows.length === 1 ? '' : 's'}
              {typeof budget === 'number' ? ` · search budget ${budget} ms` : ''}.
            </p>
            <div className="table-wrap">
              <table className="attacks">
                <thead>
                  <tr>
                    <th>lane</th>
                    <th>bytes/code</th>
                    <th>MSE</th>
                    <th>recall@10</th>
                    <th>search ms</th>
                    <th>RF-1 ratio</th>
                    <th>budget</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => {
                    const flag = row.within_budget === true ? 'within' : row.within_budget === false ? 'over' : '—'
                    return (
                      <tr key={row.lane_id}>
                        <td className="mod"><code>{row.lane_id}</code></td>
                        <td>{row.bytes_per_code ?? '—'}</td>
                        <td>{metricValue(row.mse, 6)}</td>
                        <td>{metricValue(row.recall_at_10, 4)}</td>
                        <td>{metricValue(row.search_ms, 3)}</td>
                        <td>{metricValue(row.rate_floor_ratio, 2)}</td>
                        <td>{flag}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          !status && (
            <div className="card">
              <h3>No frontier rows yet</h3>
              <p>The lane frontier file has no rows to show.</p>
            </div>
          )
        )}
        <p className="sub">
          Raw data: <a href={FRONTIER_URL}><code>lane_frontier.json</code></a>. Data only; this page does not upload data.
        </p>
      </div>
    </section>
  )
}

function LaneTable({ table, highlight }) {
  return (
    <div className="table-wrap">
      <table className="attacks">
        <thead>
          <tr>{table.header.map((cell) => <th key={cell}>{cell}</th>)}</tr>
        </thead>
        <tbody>
          {table.rows.map((row) => (
            <tr key={row[0]} className={row[0] === highlight ? 'pareto' : undefined}>
              {row.map((cell, i) => <td key={i} className={i === 0 ? 'mod' : undefined}>{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function Lanes() {
  const meta = routeMeta('/lanes')
  const { hash } = useLocation()
  usePageMeta({ siteUrl: site.url, path: '/lanes', title: meta.title, description: meta.description })
  useEffect(() => {
    if (!hash) return
    const timer = setTimeout(() => {
      const target = document.getElementById(hash.slice(1))
      if (target) target.scrollIntoView()
    }, 0)
    return () => clearTimeout(timer)
  }, [hash])
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Lane leaderboard</p>
          <h1>Two frontiers, neither universal.</h1>
          <p className="lede">
            The fixed synthetic corpus used by the community worker, and a real 20 Newsgroups LSA
            holdout. A lane enters only after conformance passes; promotion to the default
            requires review, a holdout check, a recorded decision, and a release.
          </p>
          <p className="sub">
            For the 1M-vector SIFT1M result and the fair-tuned FAISS, pgvector, and Qdrant baselines, see{' '}
            <Link to="/scale">scale &amp; baselines</Link>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Synthetic fixed corpus (T33)</h2>
          <p className="sub">
            corpus e2c290bab8c926e6 · dim 64 · samples 128 · recorded with an earlier code build
            (historical receipt) · passed 56/56 · pareto 15/56
          </p>
          <LaneTable table={laneTables.synthetic} highlight="e8.v1.d64.b8.q6.r5" />
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Real-corpus holdout</h2>
          <p className="sub">
            20 Newsgroups LSA, 2000 fit vectors and 300 held-out queries. This is the honest check
            that the synthetic self-hit table cannot provide. The metric is recall@10 against exact
            brute force on the source vectors.
          </p>
          <p className="sub">
            recorded with an earlier code build (historical receipt) · source 20newsgroups-lsa ·
            dim 64 · train 2000 · queries 300 · pareto 22/56 · corpus 3ce3c1fe703ff6a8
          </p>
          <LaneTable table={laneTables.real} highlight="e8.v1.d64.b8.q6.r5" />
          <p className="sub">
            Full real-corpus scores: <a href="/data/lane_real_scores.jsonl"><code>lane_real_scores.jsonl</code></a>.
            Raw report: <a href="/data/lane_real_report.json"><code>lane_real_report.json</code></a>.
          </p>
        </div>
      </section>

      <CandidateLedger />

      <VerifiedResults />

      <FrontierCost />

      <section className="section" id="live-frame">
        <div className="wrap">
          <h2 className="section-title">Live lane frame</h2>
          <p className="sub">
            Generated from the committed lane receipts. The table is in the page HTML. After load,
            the page reads the same JSON again and refreshes the rows if the file changed.
          </p>
          <pre-island data-pre-island="live-frame">
            <LaneFrame payload={liveFrame} />
          </pre-island>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Promotion dry run</h2>
          <p className="sub">
            Simulated role panel, not a community vote. This exercises the proposal, evidence,
            ballot, dissent, and quorum mechanics. It is advisory and cannot change the default.
          </p>
          <div className="chips">
            <span className="chip">proposal e8.v1.d64.b8.q6.r5 → e8.v1.d64.b8.q7.r5</span>
            <span className="chip">simulated voters 24</span>
            <span className="chip">keep 13</span>
            <span className="chip">promote 11</span>
            <span className="chip">abstain 0</span>
            <span className="chip">recommendation keep-e8.v1.d64.b8.q6.r5</span>
            <span className="chip">binding false</span>
          </div>
          <p className="sub">
            The split is the useful part: hobbyist, edge, and release roles kept 6+5; accuracy
            and agent roles promoted 7+5; community reviewers split 3 promote / 1 keep. On 20
            Newsgroups, 7+5 gains +0.6 recall points for +8 B/code. A larger digits holdout also
            gains +0.60, but a raw-pixel run gains only +0.02, so that result depends on
            preprocessing. The default remains packed-residual-e8 6+5.
          </p>
          <div className="grid">
            <article className="card">
              <h3>Why the default stays</h3>
              <p>The maintainer decision keeps 6+5; no confirmed community roster exists yet. The challenger adds 8 B/code (+8.6%) and would change the new-collection default.</p>
            </article>
            <article className="card">
              <h3>What is missing</h3>
              <p>Four confirmed seats are needed before ballots open. Nominate real people and follow the roster on <Link to="/community">/community</Link>; ballots stay closed until all four seats are filled.</p>
            </article>
          </div>
          <p className="sub">
            Raw vote: <a href="/data/lane_promotion_vote.json"><code>lane_promotion_vote.json</code></a>.
            Mechanism: <a href={`${site.repo}/blob/main/docs/PROMOTION.md`}>docs/PROMOTION.md</a>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Default decision</h2>
          <p className="sub">
            The maintainer recorded a single-authority decision on 2026-12-16 to keep
            packed-residual-e8 6+5. This is not a community vote: no real roster or ballot
            exists, and no aliases or same-owner accounts were used.
          </p>
          <div className="chips">
            <span className="chip">authority maintainer</span>
            <span className="chip">result keep-e8.v1.d64.b8.q6.r5</span>
            <span className="chip">community vote false</span>
            <span className="chip">quorum false</span>
            <span className="chip">binding true for the decision</span>
            <span className="chip">default unchanged</span>
          </div>
          <p className="sub">
            Decision packet: <a href={`${site.repo}/blob/main/labs/data/lane_vote_packet.json`}><code>lane_vote_packet.json</code></a>.
            Rules: <a href={`${site.repo}/blob/main/docs/VOTES.md`}>docs/VOTES.md</a>.
            Roster collection, ballots, and votes: <Link to="/community">/community</Link>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Opt-in high-recall lanes</h2>
          <p className="sub">
            Two high-recall codecs are available when the default 6+5 lane is not enough:{' '}
            <code>packed-residual-e8-hp</code> and <code>packed-residual-e8-e8</code>, at 6+10,
            6+14, and 6+16. They are pilots, not defaults, and existing collections do not
            change. <code>mycelium lane-recommend --high-recall</code> or{' '}
            <code>--near-exact</code> selects from measured rows; the browser lab has an opt-in
            checkbox for the same lanes. See{' '}
            <a href={`${site.docs.url}/high-recall`}>docs/HIGH_RECALL.md</a>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Status ladder</h2>
          <p className="sub">
            proposed → measured → reproduced → vetted → accepted → default → deprecated.
            Measured means a schema-valid data submission. Reproduced means the fixed-corpus
            metrics match a known score row. Vetted requires review, a real-corpus holdout, and
            conformance in Python and Node. Accepted and default require a release, never a silent
            rewrite of existing collections.
          </p>
        </div>
      </section>

      <section className="band band-cta" id="submit">
        <div className="wrap">
          <h2>Submit a result or propose a codec</h2>
          <p className="sub">
            Submit data, not code. The validator never executes a command, and the arena never
            imports anything named by a proposal.
          </p>
          <div className="grid">
            <article className="card">
              <h3>Lane result</h3>
              <p>For a registered codec, run the fixed-corpus worker and validate its JSON result.</p>
              <pre className="code">{`python -m experiments.lane_worker --lane e8.v1.d64.b8.q7.r5 --output /tmp/lane-result.json
python -m experiments.lane_submit --result /tmp/lane-result.json`}</pre>
              <p className="sub">
                Issue: <a href={`${site.repo}/issues/new?template=lane_result.md`}>lane result</a>.
                Guide: <a href={`${site.docs.url}/codec-proposals`}>find and submit a codec or lane</a>.
                Reference payload: <a href="/data/lane_submission_example.json"><code>lane_submission_example.json</code></a>.
                Full scores: <a href="/data/lane_scores.jsonl"><code>lane_scores.jsonl</code></a>.
                Raw report: <a href="/data/lane_sweep_report.json"><code>lane_sweep_report.json</code></a>.
                Schema: <a href="/data/lane_submission.schema.json"><code>lane_submission.schema.json</code></a>.
              </p>
            </article>
            <article className="card">
              <h3>New codec or kernel</h3>
              <p>
                Start with a data-only proposal JSON. Check its shape locally, then open an issue
                with the codec proposal template. A maintainer reviews it and adds the in-process
                code, golden fixtures, and Python/Node parity tests before it becomes an opt-in
                pilot.
              </p>
              <pre className="code">python -m experiments.algo_arena --check-submission path/to/proposal.json</pre>
              <p className="sub">
                Example: <a href="/data/algo_submission_example.json"><code>algo_submission_example.json</code></a>.
                Schema: <a href={`${site.repo}/blob/main/schemas/algo_submission.schema.json`}><code>algo_submission.schema.json</code></a>.
                Issue: <a href={`${site.repo}/issues/new?template=codec_proposal.md`}>codec proposal</a>.
                Start here: <a href={`${site.docs.url}/codec-proposals`}>find and submit a codec or lane</a>.
                Guides: <a href={`${site.docs.url}/algorithms`}>algorithm arena</a> and{' '}
                <a href={`${site.docs.url}/codecs`}>codec contract</a>.
              </p>
            </article>
          </div>
          <p className="sub">
            Current default: packed-residual-e8, base 6 + residual 5. See{' '}
            <a href={`${site.repo}/blob/main/labs/LANE_DEFAULT.md`}>labs/LANE_DEFAULT.md</a> for
            the promotion checklist.
          </p>
        </div>
      </section>
    </>
  )
}
