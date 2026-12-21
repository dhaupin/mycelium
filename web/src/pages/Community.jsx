import { useEffect, useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const POINTER = '/data/community/community.manifest.json'
const READER = '/js/community-reader.mjs'

function detailFor(record) {
  const data = record.data || {}
  if (record.type === 'evidence') return data.path || ''
  if (record.type === 'role') return data.mandate || ''
  if (record.type === 'submission') return data.spec_hash ? `spec ${String(data.spec_hash).slice(0, 12)}...` : ''
  if (record.type === 'signoff') return data.state || ''
  return record.synthetic ? 'synthetic; no authority' : ''
}

export default function Community() {
  const meta = routeMeta('/community')
  usePageMeta({ siteUrl: site.url, path: '/community', title: meta.title, description: meta.description })
  const [state, setState] = useState({ phase: 'loading' })

  useEffect(() => {
    let cancelled = false
    import(/* @vite-ignore */ READER)
      .then(({ loadCommunitySnapshot }) => loadCommunitySnapshot(POINTER))
      .then((result) => {
        if (cancelled) return
        const records = result.records.map((record) => record.payload)
        const byType = new Map()
        for (const record of records) {
          const list = byType.get(record.type) || []
          list.push(record)
          byType.set(record.type, list)
        }
        const store = (byType.get('store') || [])[0] || { data: {} }
        setState({
          phase: 'ready',
          records,
          store,
          proposal: (byType.get('proposal') || [])[0],
          sha256: result.sha256,
          bytes: result.bytes,
          visibility: result.lane_visibility,
        })
      })
      .catch((error) => {
        if (!cancelled) setState({ phase: 'error', code: error.code || 'error', message: error.message || String(error) })
      })
    return () => { cancelled = true }
  }, [])

  const ready = state.phase === 'ready'
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Community, on MyceliumDB</p>
          <h1>The store is the source of truth.</h1>
          <p className="lede">
            This page reads a read-only MYCS3 snapshot generated from a local MyceliumDB store.
            The maintainer recorded a decision to keep 6+5; no community ballot was opened.
            No voters, aliases, or votes are invented here.
          </p>
          <div className="chips">
            <span className="chip"><a href={`${site.repo}/issues/119`}>future seat nominations</a></span>
            <span className="chip"><a href={POINTER}>community.mycs pointer</a></span>
            <span className="chip"><a href="/data/community/community_receipt.json">receipt</a></span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Snapshot state</h2>
          {state.phase === 'loading' && <p className="sub">Loading snapshot...</p>}
          {state.phase === 'error' && (
            <div className="card">
              <h3>Failed closed: {state.code}</h3>
              <p>{state.message}</p>
              <p className="sub">
                A stale pointer, tampered byte, or unknown schema fails closed. The generator
                rejects a non-public lane before publishing. The page shows no records rather than guessing.
              </p>
            </div>
          )}
          {ready && (
            <>
              <p className="sub">
                Verified {state.sha256.slice(0, 16)}... · {state.visibility}
              </p>
              <div className="grid">
                <article className="card"><h3>{state.records.length}</h3><p>records</p></article>
                <article className="card"><h3>{state.store.data.status || 'unknown'}</h3><p>status</p></article>
                <article className="card"><h3>{state.store.data.roster_status || 'unknown'}</h3><p>roster</p></article>
                <article className="card"><h3>{state.store.data.collection?.ballots_open ? 'open' : 'not open'}</h3><p>ballots</p></article>
                <article className="card"><h3>{state.store.data.binding ? 'true' : 'false'}</h3><p>binding</p></article>
                <article className="card"><h3>{state.store.data.decision?.authority || 'none'}</h3><p>authority</p></article>
                <article className="card"><h3>{state.store.data.decision?.result || 'none'}</h3><p>decision</p></article>
                <article className="card"><h3>{state.bytes}</h3><p>snapshot bytes</p></article>
              </div>
              <p className="sub">
                Binding is true for the maintainer decision. The community vote is false,
                the roster is empty, and no ballots exist.
              </p>
            </>
          )}
        </div>
      </section>

      {ready && (
        <>
          <section className="section">
            <div className="wrap">
              <h2 className="section-title">Proposal</h2>
              {state.proposal ? (
                <>
                  <p className="sub">
                    {state.proposal.data.from || '?'} → {state.proposal.data.to || '?'} ·{' '}
                    {state.proposal.data.scope || ''}
                  </p>
                  <p className="sub">{state.proposal.data.evidence_summary || ''}</p>
                </>
              ) : (
                <p className="sub">No proposal record in this snapshot.</p>
              )}
            </div>
          </section>

          <section className="section">
            <div className="wrap">
              <h2 className="section-title">Records</h2>
              <div className="table-wrap">
                <table className="attacks">
                  <thead><tr><th>type</th><th>id</th><th>status</th><th>source</th><th>note</th></tr></thead>
                  <tbody>
                    {state.records.map((record) => (
                      <tr key={`${record.type}/${record.id}`}>
                        <td className="mod">{record.type}</td>
                        <td>{record.id}</td>
                        <td>{record.status}</td>
                        <td>{record.source}</td>
                        <td>{detailFor(record)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <details>
                <summary>Raw snapshot records</summary>
                <pre className="code">{JSON.stringify(state.records, null, 2)}</pre>
              </details>
            </div>
          </section>
        </>
      )}

      <section className="band band-cta">
        <div className="wrap">
          <h2>Reproduce</h2>
          <pre className="code">{`python -m experiments.community_store
npm run build
python -m pytest -q tests/test_community_store.py tests/test_community_web.py`}</pre>
          <p className="sub">
            The snapshot is built from the lane vote packet, the lane submission, the evidence gate,
            and the Node conformance receipt. It is public and read-only. The edge stays a bounded
            validation surface, not a database runtime.
          </p>
        </div>
      </section>
    </>
  )
}
