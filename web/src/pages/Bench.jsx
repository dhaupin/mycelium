import { useCallback, useEffect, useRef, useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases_ui.json'

const WORKER = '/js/bench-worker.mjs'
const ISSUE = 'https://github.com/dhaupin/mycelium/issues/new?title=Browser%20benchmark%20field%20report&body=The%20aggregate%20report%20is%20on%20the%20clipboard.%20Paste%20it%20below.%20No%20raw%20vectors%2C%20keys%2C%20payloads%2C%20identifiers%2C%20or%20full%20UA.'

const WORKLOADS = [
  ['build', 'build'],
  ['batch-put', 'batch put'],
  ['search', 'search'],
  ['mixed', 'mixed read/write'],
  ['delete-compact', 'delete/compact'],
  ['reload', 'reload'],
]

const TIERS = [
  ['1000', '1k'],
  ['10000', '10k'],
  ['100000', '100k'],
  ['1000000', '1M'],
]

function valueOr(value) {
  return value == null ? 'n/a' : String(value)
}

export default function Bench() {
  const meta = routeMeta('/bench')
  usePageMeta({ siteUrl: site.url, path: '/bench', title: meta.title, description: meta.description })
  const workerRef = useRef(null)
  const [consent, setConsent] = useState(false)
  const [workload, setWorkload] = useState('build')
  const [tier, setTier] = useState('1000')
  const [seed, setSeed] = useState(20261212)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState(0)
  const [progressMax, setProgressMax] = useState(1)
  const [status, setStatus] = useState('Idle. Nothing is running.')
  const [statusTone, setStatusTone] = useState('')
  const [report, setReport] = useState(null)
  const [error, setError] = useState(null)
  const [corpus, setCorpus] = useState('No run yet.')

  const stopWorker = useCallback((message) => {
    if (workerRef.current) {
      workerRef.current.terminate()
      workerRef.current = null
    }
    setRunning(false)
    if (message) {
      setStatus(message)
      setStatusTone('')
    }
  }, [])

  useEffect(() => () => stopWorker(), [stopWorker])

  const start = () => {
    if (!consent) return
    stopWorker()
    setReport(null)
    setError(null)
    setProgress(0)
    setProgressMax(1)
    setRunning(true)
    setStatus(`Running ${workload} at ${Number(tier).toLocaleString()} rows...`)
    setStatusTone('')
    const worker = new Worker(WORKER, { type: 'module' })
    workerRef.current = worker
    worker.onmessage = (event) => {
      const message = event.data
      if (message.type === 'progress') {
        setProgress(Number(message.done || 0))
        setProgressMax(Number(message.total || 1))
        setStatus(`${message.phase || 'working'} ${Number(message.done || 0)} / ${Number(message.total || 1)}...`)
        return
      }
      if (message.type === 'done') {
        setReport(message.report)
        setCorpus(`${message.report.workload} · ${Number(message.report.tier).toLocaleString()} rows · seed ${message.report.seed} · ${message.report.dim}D · ${message.report.engine_path}`)
        setStatus(`Done in ${Number(message.report.wall_ms || 0).toFixed(0)} ms. Field result; nothing was uploaded.`)
        setStatusTone('good')
        setRunning(false)
        worker.terminate()
        workerRef.current = null
        return
      }
      if (message.type === 'error') {
        setError(message)
        setStatus(`Failed closed (${message.code || 'error'}): ${message.message || 'unknown error'}`)
        setStatusTone('bad')
        setRunning(false)
        worker.terminate()
        workerRef.current = null
      }
    }
    worker.onerror = (workerError) => {
      setStatus(`Worker error: ${workerError.message || 'unknown'}`)
      setStatusTone('bad')
      stopWorker('Stopped after error.')
    }
    worker.postMessage({
      type: 'run',
      workload,
      tier: Number(tier),
      seed: Math.max(0, Math.min(4294967295, Math.floor(Number(seed) || 0))),
      dim: 32,
      queries: 64,
      k: 10,
      memoryBudgetMb: 512,
      codeVersion: releases.local_version,
    })
  }

  const exportReport = () => {
    if (!report) return
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'mycelium-browser-bench-field.json'
    a.click()
    URL.revokeObjectURL(url)
  }

  const copyReport = async () => {
    if (!report) return
    try {
      await navigator.clipboard.writeText(JSON.stringify(report, null, 2))
      setStatus('Aggregate report copied. Paste it into a GitHub issue if you choose to share it.')
      setStatusTone('good')
    } catch (copyError) {
      setStatus(`Clipboard unavailable: ${copyError.message || copyError}. Use Export JSON instead.`)
      setStatusTone('bad')
    }
  }

  const submitReport = async () => {
    if (!report) return
    try {
      await navigator.clipboard.writeText(JSON.stringify(report, null, 2))
    } catch (copyError) {
      setStatus(`Clipboard unavailable: ${copyError.message || copyError}. Use Export JSON instead.`)
      setStatusTone('bad')
      return
    }
    window.open(ISSUE, '_blank', 'noopener')
    setStatus('Report copied and the issue form opened. Nothing was sent automatically.')
    setStatusTone('good')
  }

  const latency = report?.latency || {}
  const cards = report ? [
    [report.workload, 'workload'],
    [String(report.tier), 'rows'],
    [latency.p50_ms == null ? 'n/a' : `${latency.p50_ms} ms`, 'p50'],
    [latency.p95_ms == null ? 'n/a' : `${latency.p95_ms} ms`, 'p95'],
    [latency.p99_ms == null ? 'n/a' : `${latency.p99_ms} ms`, 'p99'],
    [String(report.bytes_per_code), 'bytes/code'],
  ] : [
    ['n/a', 'workload'], ['n/a', 'rows'], ['n/a', 'p50'], ['n/a', 'p95'], ['n/a', 'p99'], ['n/a', 'bytes/code'],
  ]
  const rows = report ? [
    ['schema', report.schema],
    ['label', report.label],
    ['engine path', report.engine_path],
    ['workload', report.workload],
    ['rows', report.tier],
    ['seed', report.seed],
    ['dim', report.dim],
    ['queries', report.queries],
    ['k', report.k],
    ['fit ms', report.fit_ms],
    ['p50 ms', latency.p50_ms],
    ['p95 ms', latency.p95_ms],
    ['p99 ms', latency.p99_ms],
    ['QPS', report.qps],
    ['bytes/code', report.bytes_per_code],
    ['errors', report.errors],
    ['heap used MiB', report.heap_used_mb],
    ['wall ms', report.wall_ms],
    ['memory budget MiB', report.memory_budget_mb],
    ['memory estimate MiB', report.memory_estimate_mb],
    ['device cores', report.device_class?.cores_bucket],
    ['device memory', report.device_class?.device_memory_bucket],
    ['network', report.network],
    ['verification', report.verification],
  ] : []

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Browser benchmark arena</p>
          <h1>Fixed workloads on your own machine.</h1>
          <p className="lede">
            The work runs in one Web Worker and stays in this tab. The page does not upload
            benchmark results in the background. The only report action is the explicit Submit
            report button, which opens a GitHub issue form; nothing is sent automatically. Reports
            contain no raw vectors, keys, payloads, identifiers, IPs, or full user agent.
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
                <label className="field__label" htmlFor="bench-workload">Workload</label>
                <select className="field__control" id="bench-workload" value={workload} onChange={(event) => setWorkload(event.target.value)}>
                  {WORKLOADS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="bench-tier">Rows</label>
                <select className="field__control" id="bench-tier" value={tier} onChange={(event) => setTier(event.target.value)}>
                  {TIERS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="bench-seed">Seed</label>
                <input className="field__control" id="bench-seed" type="number" min="0" max="4294967295" value={seed} onChange={(event) => setSeed(event.target.value)} />
              </div>
            </div>
            <div className="cta-row">
              <button className="btn btn-primary" type="button" onClick={start} disabled={!consent || running}>Run fixed workload</button>
              <button className="btn btn-ghost" type="button" onClick={() => stopWorker('Stopped. No worker is running.')} disabled={!running}>Stop</button>
              <button className="btn btn-ghost" type="button" onClick={exportReport} disabled={!report}>Export JSON</button>
              <button className="btn btn-ghost" type="button" onClick={copyReport} disabled={!report}>Copy aggregate report</button>
              <button className="btn btn-ghost" type="button" onClick={submitReport} disabled={!report}>Submit report</button>
            </div>
            <p className={`sub ${statusTone}`}>{status}</p>
            <progress value={progress} max={progressMax} />
            <div className="grid">
              {cards.map(([value, label]) => (
                <article className="card" key={label}><h3>{value}</h3><p>{label}</p></article>
              ))}
            </div>
          </div>
          <p className="sub">
            <strong>What this is.</strong> The browser codec/index path, not a full MyceliumDB
            browser write mode. Every tier is checked against a 512 MiB memory estimate (the 1M
            tier at 32D estimates 355 MiB). An over-budget estimate fails closed with{' '}
            <code>memory_budget_exceeded</code>, and a browser allocation failure returns{' '}
            <code>allocation_failed</code> instead of freezing the tab. Results are field
            observations, never controlled scale evidence.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Result</h2>
          <p className="sub">{corpus}</p>
          {error && <pre className="code">{JSON.stringify(error, null, 2)}</pre>}
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>metric</th><th>value</th></tr></thead>
              <tbody>
                {rows.map(([name, value]) => (
                  <tr key={name}><td className="mod">{name}</td><td>{valueOr(value)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <details>
            <summary>Aggregate report</summary>
            <pre className="code">{report ? JSON.stringify(report, null, 2) : 'No report yet.'}</pre>
          </details>
          <p className="sub">
            The committed <a href="/data/browser_bench_example.json"><code>browser_bench_example.json</code></a>{' '}
            is a 1k-row example from the same fixed workloads. It is a field observation, not
            controlled scale evidence.
          </p>
        </div>
      </section>
    </>
  )
}
