import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const POOLS_URL = '/data/pools.json'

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

export default function Pools() {
  const meta = routeMeta('/pools')
  const [state, setState] = useState({ pools: [], default: '*', status: 'Loading official pools...' })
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
                <code>forage symbiont</code> runs on this device. With no token it writes local
                receipts and stops. <code>--publish</code> is the only colony path.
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
                  </tr>
                </thead>
                <tbody>
                  {pools.map((pool) => {
                    const foray = pool.foray || {}
                    const units = (foray.grid?.base_bits || []).length *
                      (foray.grid?.residual_bits?.length || 1) *
                      (foray.grid?.fit?.length || 1) *
                      (foray.grid?.search?.length || 1)
                    return (
                      <tr key={pool.id}>
                        <td className="mod"><code>{pool.id}</code></td>
                        <td>{foray.foray}</td>
                        <td><code>{foray.corpus?.profile}</code></td>
                        <td>{laneLabel(foray)}</td>
                        <td>{units}</td>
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
            file; it does not upload work.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">See your work</h2>
          <p className="sub">
            The terminal views group local receipts and show pool progress. They are read-only and
            never contact a relay.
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
