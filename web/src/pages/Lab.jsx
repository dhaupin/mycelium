import { useCallback, useEffect, useRef, useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases.json'

const WORKER = '/js/lane-lab-worker.mjs'

export default function Lab() {
  const meta = routeMeta('/lab')
  usePageMeta({ siteUrl: site.url, path: '/lab', title: meta.title, description: meta.description })
  const workerRef = useRef(null)
  const [consent, setConsent] = useState(false)
  const [runs, setRuns] = useState(1)
  const [transform, setTransform] = useState('identity')
  const [seed, setSeed] = useState(123)
  const [outliers, setOutliers] = useState(false)
  const [highRecall, setHighRecall] = useState(false)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState(0)
  const [status, setStatus] = useState('Idle. Nothing is running.')
  const [stats, setStats] = useState('0 / 1 run · 0 lanes · frontier 0')
  const [rows, setRows] = useState([])
  const [paretoIds, setParetoIds] = useState([])
  const [corpus, setCorpus] = useState('No sweep yet.')
  const [lastResult, setLastResult] = useState(null)
  const [badges, setBadges] = useState({ first: false, pareto: false, small: false, full: false })

  const stopWorker = useCallback((message) => {
    if (workerRef.current) {
      workerRef.current.terminate()
      workerRef.current = null
    }
    setRunning(false)
    if (message) setStatus(message)
  }, [])

  useEffect(() => () => stopWorker(), [stopWorker])

  const start = () => {
    if (!consent) return
    stopWorker()
    const count = Math.max(1, Math.min(1000, Math.floor(Number(runs) || 1)))
    setRuns(count)
    setRows([])
    setParetoIds([])
    setProgress(0)
    setLastResult(null)
    setStats(`0 / ${count} run${count === 1 ? '' : 's'} · 0 lanes · frontier 0`)
    setStatus(`Starting local job (${count} run${count === 1 ? '' : 's'})...`)
    setBadges({ first: true, pareto: false, small: false, full: false })
    setRunning(true)

    const worker = new Worker(WORKER, { type: 'module' })
    workerRef.current = worker
    worker.onmessage = (event) => {
      const message = event.data
      if (message.type === 'run-progress') {
        setProgress(message.run)
        setStats(`${message.run} / ${message.runs} run${message.runs === 1 ? '' : 's'} · ${message.lanes} lanes · frontier ${message.frontier}`)
        return
      }
      if (message.type !== 'done') return
      const nextRows = message.rows || []
      const nextPareto = message.pareto_ids || []
      setRows(nextRows)
      setParetoIds(nextPareto)
      setLastResult(message)
      setProgress(message.runs || 1)
      const best = message.best_bytes && Number.isFinite(message.best_bytes.bytes) ? `${message.best_bytes.bytes} B` : 'n/a'
      setStats(`${message.runs || 1} run${(message.runs || 1) === 1 ? '' : 's'} · ${nextRows.length} lanes · frontier ${nextPareto.length} · best ${best}`)
      setStatus(`Done in ${Number(message.elapsed_ms || 0).toFixed(0)} ms. ${message.runs || 1} run${(message.runs || 1) === 1 ? '' : 's'} local only; nothing was uploaded.`)
      const transformLabel = message.corpus.transform && message.corpus.transform !== 'identity'
        ? ` · ${message.corpus.transform} seed ${message.corpus.transform_seed}`
        : ''
      const highRecallLabel = message.corpus.high_recall ? ' · high-recall opt-in' : ''
      setCorpus(`${message.corpus.source}${transformLabel}${highRecallLabel} · ${message.corpus.train} fit · ${message.corpus.queries} queries · ${message.corpus.dim}D · ${message.runs || 1} run${(message.runs || 1) === 1 ? '' : 's'}`)
      setBadges({
        first: true,
        pareto: nextPareto.length > 0,
        small: nextRows.some((row) => row.bytes <= 32),
        full: nextRows.length === 56 || nextRows.length === 62,
      })
      setRunning(false)
      worker.terminate()
      workerRef.current = null
    }
    worker.onerror = (error) => {
      setStatus(`Worker error: ${error.message || 'unknown'}`)
      stopWorker('Stopped after error.')
    }
    worker.postMessage({
      type: 'run',
      dim: 64,
      train: 192,
      queries: 64,
      seed: 39,
      runs: count,
      transform,
      transformSeed: Math.max(0, Math.min(4294967295, Math.floor(Number(seed) || 0))),
      outlierDims: outliers ? 8 : 0,
      outlierScale: 8,
      highRecall,
      codecVersion: releases.local_version,
    })
  }

  const exportResult = () => {
    if (!lastResult) return
    const blob = new Blob([JSON.stringify(lastResult, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'mycelium-local-lane-sweep.json'
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Browser lab</p>
          <h1>Run the codec on your own device.</h1>
          <p className="lede">
            A local-only E8/D4 lane sweep. The fixed synthetic corpus and every codec run stay in
            this tab; it uses the same shared codec core that ships in <code>mycelium-db</code>.
            There is no upload endpoint and no background worker after the tab closes.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="card">
            <label className="field__check">
              <input className="field__check-input" type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
              Use this device for this job. The tab uses one CPU worker while it is open; I can stop it at any time.
            </label>
            <div className="field-row">
              <div className="field">
                <label className="field__label" htmlFor="lab-runs">Runs</label>
                <input className="field__control" id="lab-runs" type="number" min="1" max="1000" value={runs} onChange={(event) => setRuns(event.target.value)} />
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-transform">Transform</label>
                <select className="field__control" id="lab-transform" value={transform} onChange={(event) => setTransform(event.target.value)}>
                  <option value="identity">identity</option>
                  <option value="hadamard">hadamard</option>
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-seed">Seed</label>
                <input className="field__control" id="lab-seed" type="number" min="0" max="4294967295" value={seed} onChange={(event) => setSeed(event.target.value)} />
              </div>
              <label className="field__check">
                <input className="field__check-input" type="checkbox" checked={outliers} onChange={(event) => setOutliers(event.target.checked)} />
                Outlier fixture
              </label>
              <label className="field__check">
                <input className="field__check-input" id="lab-high-recall" type="checkbox" checked={highRecall} onChange={(event) => setHighRecall(event.target.checked)} />
                High-recall lanes (opt-in)
              </label>
            </div>
            <div className="cta-row">
              <button className="btn btn-primary" type="button" onClick={start} disabled={!consent || running}>Run job</button>
              <button className="btn btn-ghost" type="button" onClick={() => stopWorker('Stopped. No worker is running.')} disabled={!running}>Stop</button>
              <button className="btn btn-ghost" type="button" onClick={exportResult} disabled={!lastResult}>Export JSON</button>
              <span className="sub">{status}</span>
            </div>
            <progress value={progress} max={runs || 1} />
            <p className="sub">{stats}</p>
            <div className="chips">
              <span className="chip">first sweep {badges.first ? '✓' : ''}</span>
              <span className="chip">pareto hunter {badges.pareto ? '✓' : ''}</span>
              <span className="chip">byte forager {badges.small ? '✓' : ''}</span>
              <span className="chip">full grid {badges.full ? '✓' : ''}</span>
            </div>
          </div>
          <p className="sub">
            <strong>What is being computed?</strong> 56 reviewed E8/D4 lane parameter combinations
            on a deterministic 192-vector corpus with 64 held-out queries. The opt-in high-recall
            checkbox adds six e8-hp/e8-e8 lanes at 6+10, 6+14, and 6+16. Each run gets a new
            corpus seed; 100 runs is 5,600 lane evaluations, or 6,200 with high-recall lanes. Bytes, reconstruction MSE, and exact
            recall@10 are measured locally. A 100% result here is possible on this synthetic
            corpus; it is not a real-corpus claim or a promotion vote.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Results</h2>
          <p className="sub">{corpus}</p>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>lane</th><th>pareto runs</th><th>bytes</th><th>mean MSE</th><th>mean recall@10</th><th>mean search ms</th></tr></thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.lane_id} className={paretoIds.includes(row.lane_id) ? 'mod' : undefined}>
                    <td>{row.lane_id}</td>
                    <td>{row.pareto_runs}/{row.runs}</td>
                    <td>{row.bytes}</td>
                    <td>{row.mse.toExponential(2)}</td>
                    <td>{(row.recall_at_10 * 100).toFixed(1)}%</td>
                    <td>{row.search_ms.toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </>
  )
}
