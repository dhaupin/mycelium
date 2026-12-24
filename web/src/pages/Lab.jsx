import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases_ui.json'

const WORKER = '/js/lane-lab-worker.mjs'
const CORPUS = '/js/lane-corpus.mjs'
const LOCAL = '/js/lane-local-data.mjs'
const CUSTOM_PROFILES = [
  ['fixed-64', 'fixed-64 · 64D · 128 fit / 32 queries'],
  ['fixed-128', 'fixed-128 · 128D · 96 fit / 24 queries'],
  ['fixed-384', 'fixed-384 · 384D · 64 fit / 16 queries'],
  ['fixed-768', 'fixed-768 · 768D · 48 fit / 12 queries'],
]
const KERNEL_CHOICES = [
  ['d4', 'd4 · 4D blocks'],
  ['e8', 'e8 · 8D blocks with residual'],
  ['e8-hp', 'e8-hp · high-recall scalar residual'],
  ['e8-e8', 'e8-e8 · high-recall E8 residual'],
]
const TRANSFORM_CHOICES = ['identity', 'hadamard']
const SEARCH_CHOICES = [
  ['flat', 'flat · search decoded codes'],
  ['exact', 'exact · search raw vectors (upper bound)'],
]

function residualChoices(kernel) {
  if (kernel === 'd4') return [0]
  if (kernel === 'e8') return Array.from({ length: 7 }, (_, index) => index + 2)
  return Array.from({ length: 15 }, (_, index) => index + 2)
}

function defaultResidual(kernel) {
  if (kernel === 'd4') return 0
  if (kernel === 'e8') return 5
  return 10
}

function downloadJson(filename, payload) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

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
  const [filterText, setFilterText] = useState('')
  const [filterKernel, setFilterKernel] = useState('all')
  const [filterPareto, setFilterPareto] = useState(false)

  const [customConsent, setCustomConsent] = useState(false)
  const [customProfile, setCustomProfile] = useState('fixed-64')
  const [customKernel, setCustomKernel] = useState('e8')
  const [customBaseBits, setCustomBaseBits] = useState(6)
  const [customResidualBits, setCustomResidualBits] = useState(5)
  const [customTransform, setCustomTransform] = useState('identity')
  const [customSeed, setCustomSeed] = useState(0)
  const [customSearch, setCustomSearch] = useState('flat')
  const [customSubmitter, setCustomSubmitter] = useState('')
  const [customNotes, setCustomNotes] = useState('')
  const [customRunning, setCustomRunning] = useState(false)
  const [customStatus, setCustomStatus] = useState('No custom lane run yet.')
  const [customError, setCustomError] = useState('')
  const [customResult, setCustomResult] = useState(null)

  const [localConsent, setLocalConsent] = useState(false)
  const [localParsed, setLocalParsed] = useState(null)
  const [localStatus, setLocalStatus] = useState('No local file loaded. Nothing leaves this tab.')
  const [localResult, setLocalResult] = useState(null)

  const stopWorker = useCallback((message) => {
    if (workerRef.current) {
      workerRef.current.terminate()
      workerRef.current = null
    }
    setRunning(false)
    if (message) setStatus(message)
  }, [])

  useEffect(() => () => stopWorker(), [stopWorker])

  useEffect(() => {
    setCustomResult(null)
    setCustomError('')
    setCustomStatus((current) => (
      current === 'No custom lane run yet.' ? current : 'Lane settings changed. Run the lane again.'
    ))
  }, [
    customProfile,
    customKernel,
    customBaseBits,
    customResidualBits,
    customTransform,
    customSeed,
    customSearch,
    customSubmitter,
    customNotes,
  ])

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
    if (lastResult) downloadJson('mycelium-local-lane-sweep.json', lastResult)
  }

  const filteredRows = useMemo(() => {
    const needle = filterText.trim().toLowerCase()
    return rows.filter((row) => {
      if (needle && !String(row.lane_id || '').toLowerCase().includes(needle)) return false
      if (filterKernel !== 'all' && row.kernel !== filterKernel) return false
      if (filterPareto && !paretoIds.includes(row.lane_id)) return false
      return true
    })
  }, [rows, paretoIds, filterText, filterKernel, filterPareto])

  const visibleFrontier = filteredRows.filter((row) => paretoIds.includes(row.lane_id)).length

  const selectKernel = (value) => {
    setCustomKernel(value)
    setCustomResidualBits(defaultResidual(value))
  }

  const runCustomLane = async () => {
    if (!customConsent) return
    setCustomRunning(true)
    setCustomError('')
    setCustomResult(null)
    setCustomStatus('Running one lane locally...')
    try {
      const module = await import(/* @vite-ignore */ CORPUS)
      const submission = module.buildLaneSubmission({
        profile: customProfile,
        kernel: customKernel,
        baseBits: Number(customBaseBits),
        residualBits: Number(customResidualBits),
        transform: customTransform,
        transformSeed: Math.max(0, Math.min(4294967295, Math.floor(Number(customSeed) || 0))),
        searchProfile: customSearch,
        submitter: customSubmitter || 'browser-lab',
        notes: customNotes,
        codeVersion: releases.local_version,
      })
      const laneId = module.canonicalLaneId(submission.spec)
      setCustomResult({ submission, laneId })
      setCustomStatus(
        `Done locally in ${Number(submission.metrics.fit_ms + submission.metrics.encode_ms + submission.metrics.decode_ms + submission.metrics.search_ms).toFixed(1)} ms of measured codec work. Data only; nothing was uploaded.`,
      )
    } catch (error) {
      setCustomStatus('Stopped. Fix the lane fields and try again.')
      setCustomError(error?.message || 'unknown error')
    } finally {
      setCustomRunning(false)
    }
  }

  const downloadSubmission = () => {
    if (customResult) downloadJson(`mycelium-lane-${customResult.laneId}.json`, customResult.submission)
  }

  const residualOptions = residualChoices(customKernel)

  const handleLocalFile = async (event) => {
    const file = event.target.files?.[0]
    setLocalParsed(null)
    setLocalResult(null)
    if (!file) return setLocalStatus('No local file loaded. Nothing leaves this tab.')
    try {
      const module = await import(/* @vite-ignore */ LOCAL)
      if (file.size > module.LOCAL_LIMITS.maxFileBytes) throw new Error(`file is ${file.size} bytes; limit ${module.LOCAL_LIMITS.maxFileBytes} bytes`)
      const parsed = module.parseLocalVectors(await file.text())
      setLocalParsed(parsed)
      setLocalStatus(`Parsed ${parsed.rowCount} rows x ${parsed.dim}D locally (data hash ${parsed.dataHash.slice(0, 16)}). Never uploaded.`)
    } catch (error) {
      setLocalStatus(`Stopped: ${error?.message || 'could not read local file'}`)
      event.target.value = ''
    }
  }

  const runLocalLane = async () => {
    if (!localConsent || !localParsed) return
    setLocalResult(null)
    setLocalStatus('Running the default E8 6+5 lane locally...')
    try {
      const module = await import(/* @vite-ignore */ LOCAL)
      const result = module.buildLocalLaneResult({ kernel: 'e8', baseBits: 6, residualBits: 5, transform: 'identity', transformSeed: 0, searchProfile: 'flat' }, localParsed, { seed: 41 })
      setLocalResult(result)
      setLocalStatus(`Done locally: ${result.split.train_count} fit / ${result.split.query_count} queries. Local evidence only; never uploaded.`)
    } catch (error) {
      setLocalStatus(`Stopped: ${error?.message || 'unknown error'}`)
    }
  }

  const downloadLocalResult = () => {
    if (localResult) downloadJson(`mycelium-local-lane-${localResult.lane_id}.json`, localResult)
  }

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Browser lab</p>
          <h1>Run the codec on your own device.</h1>
          <p className="lede">
            A local-only E8/D4 lane sweep and one-lane builder. The fixed corpora and every codec
            run stay in this tab; it uses the same shared codec core that ships in{' '}
            <code>mycelium-db</code>. There is no upload endpoint and no background worker after
            the tab closes.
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
            corpus; it is not a real-corpus claim or a promotion vote. The JSON export on this
            card is a local sweep report, not a lane submission.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Results</h2>
          <p className="sub">{corpus}</p>
          <div className="field-row">
            <div className="field">
              <label className="field__label" htmlFor="lab-filter-lane">Filter lane id</label>
              <input className="field__control" id="lab-filter-lane" type="search" placeholder="e.g. e8.v1 or .q7" value={filterText} onChange={(event) => setFilterText(event.target.value)} />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="lab-filter-kernel">Kernel</label>
              <select className="field__control" id="lab-filter-kernel" value={filterKernel} onChange={(event) => setFilterKernel(event.target.value)}>
                <option value="all">all kernels</option>
                <option value="d4">d4</option>
                <option value="e8">e8</option>
                <option value="e8-hp">e8-hp</option>
                <option value="e8-e8">e8-e8</option>
              </select>
            </div>
            <label className="field__check">
              <input className="field__check-input" id="lab-filter-pareto" type="checkbox" checked={filterPareto} onChange={(event) => setFilterPareto(event.target.checked)} />
              Pareto rows only
            </label>
          </div>
          <p className="sub">
            Showing {filteredRows.length} of {rows.length} lane{rows.length === 1 ? '' : 's'} · {visibleFrontier} Pareto-highlighted in view · {paretoIds.length} on the full frontier
          </p>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>lane</th><th>pareto runs</th><th>bytes</th><th>mean MSE</th><th>mean recall@10</th><th>mean search ms</th></tr></thead>
              <tbody>
                {filteredRows.map((row) => (
                  <tr key={row.lane_id} className={paretoIds.includes(row.lane_id) ? 'mod' : undefined}>
                    <td>{row.lane_id}</td>
                    <td>{row.pareto_runs}/{row.runs}</td>
                    <td>{row.bytes}</td>
                    <td>{row.mse.toExponential(2)}</td>
                    <td>{(row.recall_at_10 * 100).toFixed(1)}%</td>
                    <td>{row.search_ms.toFixed(1)}</td>
                  </tr>
                ))}
                {rows.length > 0 && filteredRows.length === 0 && (
                  <tr><td colSpan="6">No lanes match these filters.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Build one lane for a submission</h2>
          <p className="sub">
            Choose a fixed corpus, codec kernel, transform, and search profile. The result is a
            data-only <code>mycelium-lane-submission@1</code> JSON file for a registered codec;
            nothing runs from the JSON and nothing is uploaded. Fixed profiles use the same
            generator and corpus hashes as the Python lane bench, so you can check the exported
            file with <code>mycelium lane verify &lt;file&gt;</code>.
          </p>
          <div className="card">
            <label className="field__check">
              <input className="field__check-input" id="lab-custom-consent" type="checkbox" checked={customConsent} onChange={(event) => setCustomConsent(event.target.checked)} />
              Use this device for this single-lane run. The run stays in this tab; nothing is uploaded.
            </label>
            <div className="field-row">
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-profile">Fixed corpus</label>
                <select className="field__control" id="lab-custom-profile" value={customProfile} onChange={(event) => setCustomProfile(event.target.value)}>
                  {CUSTOM_PROFILES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-kernel">Kernel</label>
                <select className="field__control" id="lab-custom-kernel" value={customKernel} onChange={(event) => selectKernel(event.target.value)}>
                  {KERNEL_CHOICES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-base">Base bits</label>
                <select className="field__control" id="lab-custom-base" value={customBaseBits} onChange={(event) => setCustomBaseBits(Number(event.target.value))}>
                  {[2, 3, 4, 5, 6, 7, 8].map((bits) => <option key={bits} value={bits}>{bits}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-residual">Residual bits</label>
                <select className="field__control" id="lab-custom-residual" value={customResidualBits} disabled={customKernel === 'd4'} onChange={(event) => setCustomResidualBits(Number(event.target.value))}>
                  {residualOptions.map((bits) => <option key={bits} value={bits}>{bits}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-transform">Transform</label>
                <select className="field__control" id="lab-custom-transform" value={customTransform} onChange={(event) => setCustomTransform(event.target.value)}>
                  {TRANSFORM_CHOICES.map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-transform-seed">Transform seed</label>
                <input className="field__control" id="lab-custom-transform-seed" type="number" min="0" max="4294967295" value={customSeed} disabled={customTransform === 'identity'} onChange={(event) => setCustomSeed(event.target.value)} />
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-search">Search profile</label>
                <select className="field__control" id="lab-custom-search" value={customSearch} onChange={(event) => setCustomSearch(event.target.value)}>
                  {SEARCH_CHOICES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
            </div>
            <div className="field-row">
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-submitter">Submitter label (optional)</label>
                <input className="field__control" id="lab-custom-submitter" type="text" maxLength="80" placeholder="browser-lab" value={customSubmitter} onChange={(event) => setCustomSubmitter(event.target.value)} />
              </div>
              <div className="field">
                <label className="field__label" htmlFor="lab-custom-notes">One-line hypothesis (optional)</label>
                <input className="field__control" id="lab-custom-notes" type="text" maxLength="1000" placeholder="what should this lane improve or cost?" value={customNotes} onChange={(event) => setCustomNotes(event.target.value)} />
              </div>
            </div>
            <div className="cta-row">
              <button className="btn btn-primary" id="lab-custom-run" type="button" onClick={runCustomLane} disabled={!customConsent || customRunning}>Run custom lane</button>
              <button className="btn btn-ghost" id="lab-custom-download" type="button" onClick={downloadSubmission} disabled={!customResult}>Download submission JSON</button>
              <span className="sub">{customStatus}</span>
            </div>
            {customError && <p className="sub" role="alert">{customError}</p>}
            {customResult && (
              <>
                <p className="sub">
                  <strong>{customResult.laneId}</strong> · profile {customResult.submission.corpus_profile} · spec hash <code>{customResult.submission.spec_hash.slice(0, 12)}</code> · corpus hash <code>{customResult.submission.corpus_hash.slice(0, 12)}</code>
                </p>
                <div className="table-wrap">
                  <table className="attacks">
                    <thead><tr><th>bytes</th><th>MSE</th><th>self-hit</th><th>recall@10</th><th>fit ms</th><th>encode ms</th><th>decode ms</th><th>search ms</th></tr></thead>
                    <tbody>
                      <tr>
                        <td>{customResult.submission.metrics.bytes_per_code}</td>
                        <td>{customResult.submission.metrics.mse.toExponential(3)}</td>
                        <td>{customResult.submission.metrics.self_hit.toFixed(3)}</td>
                        <td>{(customResult.submission.metrics.recall_at_10 * 100).toFixed(2)}%</td>
                        <td>{customResult.submission.metrics.fit_ms.toFixed(2)}</td>
                        <td>{customResult.submission.metrics.encode_ms.toFixed(2)}</td>
                        <td>{customResult.submission.metrics.decode_ms.toFixed(2)}</td>
                        <td>{customResult.submission.metrics.search_ms.toFixed(2)}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
          <p className="sub">
            <strong>What is being computed?</strong> The fixed synthetic profiles use held-out
            queries for recall@10 and a self-hit smoke check on the first 32 fit vectors. The
            <code>flat</code> search profile scans decoded vectors; <code>exact</code> scans raw
            vectors as an upper-bound reference. These synthetic profiles are for comparison and
            smoke checks, not a real-corpus claim or a promotion vote. A downloaded submission is
            data only. Check it locally before opening an issue.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Run on a local vector file</h2>
          <p className="sub">
            Read a JSON, JSONL, CSV, or TXT file in this tab. Limits: 8 MiB, 5,000 rows, 768D,
            128 MiB memory. Nothing is uploaded or saved. Export <code>mycelium-local-lane-result@1</code>{' '}
            is <strong>local evidence only</strong>.
          </p>
          <div className="card">
            <span className="chip">local evidence only · never uploaded</span>
            <label className="field__check">
              <input className="field__check-input" id="lab-local-consent" type="checkbox" checked={localConsent} onChange={(event) => setLocalConsent(event.target.checked)} />
              Run on this device; the file stays in this tab.
            </label>
            <div className="field">
              <label className="field__label" htmlFor="lab-local-file">Local vector file</label>
              <input className="field__control" id="lab-local-file" type="file" accept=".json,.jsonl,.csv,.txt" onChange={handleLocalFile} />
            </div>
            <div className="cta-row">
              <button className="btn btn-primary" id="lab-local-run" type="button" onClick={runLocalLane} disabled={!localConsent || !localParsed}>Run on local file</button>
              <button className="btn btn-ghost" id="lab-local-download" type="button" onClick={downloadLocalResult} disabled={!localResult}>Download local evidence JSON</button>
              <span className="sub" role="status">{localStatus}</span>
            </div>
            {localResult && (
              <p className="sub">
                <strong>{localResult.lane_id}</strong> · {localResult.split.train_count} fit / {localResult.split.query_count} queries · data hash <code>{localResult.data_hash.slice(0, 16)}</code> · <strong>local evidence only</strong> · bytes {localResult.metrics.bytes_per_code} · MSE {localResult.metrics.mse.toExponential(3)} · self-hit {localResult.metrics.self_hit.toFixed(3)} · recall@10 {(localResult.metrics.recall_at_10 * 100).toFixed(2)}% · scanned {localResult.metrics.candidates_scanned} · bytes read {localResult.metrics.bytes_read}
              </p>
            )}
          </div>
        </div>
      </section>
    </>
  )
}
