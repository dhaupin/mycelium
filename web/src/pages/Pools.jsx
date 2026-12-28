import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const POOLS_URL = '/data/pools.json'
const PROGRESS_MODULE = '/js/forage-progress.mjs'

function laneLabel(foray) {
  const grid = foray.grid || {}
  const kernels = (grid.kernel || []).map((name) => String(name).toUpperCase())
  const dims = grid.dim || []
  const base = grid.base_bits || []
  const residual = grid.residual_bits || []
  const withResidual = residual.some((value) => value !== 0)
  const bits = base.map((value) => (withResidual ? `${value}+${residual.join('/')}` : String(value)))
  return `${kernels.join('/')} ${dims.join('/')}D · ${bits.join(', ')} bits`
}

function unitsOf(foray) {
  return (foray.grid?.base_bits || []).length *
    (foray.grid?.residual_bits?.length || 1) *
    (foray.grid?.fit?.length || 1) *
    (foray.grid?.search?.length || 1)
}

function haulLabel(files) {
  const relative = files[0]?.webkitRelativePath || ''
  if (relative) return relative.split('/')[0]
  return `${files.length} file${files.length === 1 ? '' : 's'}`
}

export default function Pools() {
  const meta = routeMeta('/pools')
  const [state, setState] = useState({ pools: [], default: '*', status: 'Loading official pools...' })
  const [haul, setHaul] = useState({ phase: 'idle', label: '', progress: null, error: '' })
  usePageMeta({ siteUrl: site.url, path: '/pools', title: meta.title, description: meta.description })

  useEffect(() => {
    let live = true
    fetch(POOLS_URL)
      .then((response) => {
        if (!response.ok) throw new Error('pool catalog request failed')
        return response.json()
      })
      .then((json) => {
        if (!live) return
        setState({
          pools: Array.isArray(json?.pools) ? json.pools : [],
          default: json?.default || '*',
          status: '',
        })
      })
      .catch(() => {
        if (live) setState({ pools: [], default: '*', status: 'The pool catalog could not be loaded.' })
      })
    return () => { live = false }
  }, [])

  const { pools, default: defaultPool, status } = state

  const onPickHaul = async (event) => {
    const files = Array.from(event.target.files || [])
    event.target.value = ''
    if (!files.length) return
    const label = haulLabel(files)
    if (!pools.length) {
      setHaul({ phase: 'error', label, progress: null, error: 'The pool catalog is still loading. Try again in a moment.' })
      return
    }
    setHaul({ phase: 'loading', label, progress: null, error: '' })
    try {
      const module = await import(/* @vite-ignore */ new URL(PROGRESS_MODULE, window.location.origin).href)
      const entries = files
        .filter((file) => file.name.toLowerCase().endsWith('.json'))
        .map((file) => ({ path: file.webkitRelativePath || file.name, file }))
      const chosen = module.selectReceiptPaths(entries.map((entry) => entry.path))
      const byPath = new Map(entries.map((entry) => [entry.path, entry.file]))
      const withText = []
      for (const path of chosen) withText.push({ path, text: await byPath.get(path).text() })
      const progress = module.progressFromEntries(withText, { default: defaultPool, pools })
      setHaul({ phase: 'ready', label, progress, error: '' })
    } catch (failure) {
      setHaul({ phase: 'error', label, progress: null, error: failure?.message || String(failure) })
    }
  }

  const clearHaul = () => setHaul({ phase: 'idle', label: '', progress: null, error: '' })
  const progress = haul.phase === 'ready' ? haul.progress : null
  const progressById = new Map((progress?.pools || []).map((row) => [row.id, row]))

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Official pools</p>
          <h1>Run a public foray. Keep the receipt.</h1>
          <p className="lede">
            A pool is a public work selection, not an account or a membership. Run one locally,
            verify the receipt, and stop. Publish to a colony only when you choose.
          </p>
          <div className="cta-row">
            <Link className="btn btn--primary" to="/lanes">Compare lanes</Link>
            <Link className="btn" to="/colony">Colony view</Link>
            <a className="btn" href={`${site.docs.url}/forage`}>Forage contract</a>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What a pool is</h2>
          <div className="grid">
            <article className="card">
              <h3>Work selection</h3>
              <p>
                A pool names a pinned foray: a corpus, a code grid, and a lane-lab pin. It does not
                own a chain, allocate shards, or verify a receipt.
              </p>
            </article>
            <article className="card">
              <h3>Local by default</h3>
              <p>
                <code>forage symbiont</code> runs on this device. With no credentials it writes
                local receipts and stops. Pass <code>--publish</code>, or set both
                compute-chain credential variables, to use a colony chain;
                <code>--no-publish</code> keeps it local.
              </p>
            </article>
            <article className="card">
              <h3>No pool credential</h3>
              <p>
                There is no pool join to forget and no pool secret to leak. A colony is a Gistory
                chain with its own token and passphrase.
              </p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Your haul in this browser</h2>
          <p className="sub">
            Pick a local haul folder to see the same progress as{' '}
            <code>mycelium forage pools --dir ./haul</code>: units done per pool, signed and unsigned
            receipts, and what is left. Files are read in this tab only. Nothing is uploaded and no
            token is needed.
          </p>
          <div className="field-row">
            <div className="field">
              <label className="field__label" htmlFor="haul-folder">Haul folder</label>
              <input
                id="haul-folder"
                className="field__control"
                type="file"
                multiple
                webkitdirectory=""
                directory=""
                onChange={onPickHaul}
              />
              <p className="field__help">The folder from <code>forage run --out ./haul</code> or <code>forage symbiont --out ./haul</code>.</p>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="haul-files">Or receipt files</label>
              <input
                id="haul-files"
                className="field__control"
                type="file"
                multiple
                accept=".json,application/json"
                onChange={onPickHaul}
              />
              <p className="field__help">One or more <code>receipts/*.json</code> files.</p>
            </div>
          </div>
          <div className="community-actions">
            {haul.phase !== 'idle' && (
              <button className="btn btn--ghost" type="button" onClick={clearHaul}>Clear haul</button>
            )}
            <Link className="btn" to="/colony">Open the colony view</Link>
          </div>
          {haul.phase === 'loading' && <p className="sub" role="status">Reading {haul.label} in this tab...</p>}
          {haul.phase === 'error' && <p className="field__error" role="alert">{haul.error}</p>}
          {progress && (
            <>
              <p className="sub" role="status" data-testid="haul-summary">
                <strong>{haul.label}</strong>: <strong>{progress.done}</strong> of {progress.units} units
                done · {progress.left} left · {progress.signed} signed receipt
                {progress.signed === 1 ? '' : 's'} · {progress.unsigned} unsigned receipt
                {progress.unsigned === 1 ? '' : 's'}
              </p>
              <p className="sub">
                The browser counts receipts by shard and signature presence. It does not recompute
                metrics, hashes, or Ed25519 signatures. Run <code>mycelium forage verify ./haul</code>{' '}
                for that check, and <code>mycelium forage publish ./haul</code> to share receipts with
                a colony.
              </p>
            </>
          )}
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">The catalog</h2>
          <p className="sub">
            Default selector <code>{defaultPool}</code> combines every pool. Each row is a data-only
            foray; the schema is <code>mycelium-pools@1</code>.
          </p>
          {status && <p className="sub" role="status">{status}</p>}
          {pools.length > 0 ? (
            <div className="table-wrap">
              <table className="attacks" data-testid="official-pools">
                <thead>
                  <tr>
                    <th>pool</th>
                    <th>foray</th>
                    <th>corpus</th>
                    <th>geometry</th>
                    <th>units</th>
                    {progress && (
                      <>
                        <th>done</th>
                        <th>left</th>
                        <th>signed</th>
                        <th>unsigned</th>
                      </>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {pools.map((pool) => {
                    const foray = pool.foray || {}
                    const row = progressById.get(pool.id)
                    return (
                      <tr key={pool.id}>
                        <td className="mod"><code>{pool.id}</code></td>
                        <td>{foray.foray}</td>
                        <td><code>{foray.corpus?.profile}</code></td>
                        <td>{laneLabel(foray)}</td>
                        <td>{row ? row.units : unitsOf(foray)}</td>
                        {progress && (
                          <>
                            <td>{row ? row.done : 0}</td>
                            <td>{row ? row.left : 0}</td>
                            <td>{row ? row.signed : 0}</td>
                            <td>{row ? row.unsigned : 0}</td>
                          </>
                        )}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            !status && (
              <div className="card">
                <h3>No pools in this build</h3>
                <p>The committed catalog has no rows.</p>
              </div>
            )
          )}
          <p className="sub">
            Raw data: <a href={POOLS_URL}><code>pools.json</code></a>. The page fetches only this
            file and the progress module; it does not upload work.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">See your work</h2>
          <p className="sub">
            The terminal views group local receipts and show pool progress. They are read-only and
            never contact a relay. The browser views read the same data: the haul progress above
            stays in this tab, and the <Link to="/colony">colony view</Link> shows the device roster
            after you choose to contact the relay with a token.
          </p>
          <pre className="code">{`mycelium forage work ./haul
mycelium forage pools --dir ./haul
mycelium forage devices`}</pre>
          <p className="sub">
            <code>forage devices</code> reads a colony roster after the chain is pulled and
            decrypted locally. It shows names, last-seen times, claims, and receipts; it does not
            grant or revoke access.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Start with one unit</h2>
          <pre className="code">{`mycelium forage symbiont --pool '*' --out ./haul \\
  --max-units 1 --once --always
mycelium forage verify ./haul`}</pre>
          <p className="sub">
            No token, no chain, no upload. The run writes one signed or unsigned receipt per unit,
            depending on <code>--sign</code>.
          </p>
        </div>
      </section>
    </>
  )
}
