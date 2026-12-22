import { useEffect, useState } from 'react'
import site from '../site.js'
import liveFrameSnapshot from '../../public/data/live-frame.json'

const FRAME_ID = 'lanes'
const FRAME_URL = '/data/live-frame.json'

function frameFrom(payload) {
  if (!payload || payload.schema !== 'mycelium-live-frame@1') return null
  const frame = payload.frames && payload.frames[FRAME_ID]
  if (!frame || !Array.isArray(frame.columns) || !Array.isArray(frame.rows)) return null
  if (!frame.rows.every((row) => Array.isArray(row.cells) && row.cells.length === frame.columns.length)) {
    return null
  }
  return frame
}

export function LaneFrame({ payload }) {
  const frame = frameFrom(payload)
  if (!frame) return null
  const sources = Array.isArray(frame.sources) ? frame.sources : []
  return (
    <div className="live-frame" data-live-frame={FRAME_ID}>
      <p className="sub">
        {frame.title} · scope {frame.scope} · <code>stable</code> is the default lane;{' '}
        <code>frontier</code> rows are measured candidates.
      </p>
      <div className="table-wrap">
        <table className="attacks">
          <thead>
            <tr>
              {frame.columns.map((column) => <th key={column}>{column}</th>)}
            </tr>
          </thead>
          <tbody>
            {frame.rows.map((row) => (
              <tr key={row.lane_id || row.cells[0]} className={row.status === 'stable' ? 'pareto' : undefined}>
                {row.cells.map((cell, index) => (
                  <td key={index} className={index === 0 ? 'mod' : undefined}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sources.length > 0 && (
        <p className="sub">
          Generated from{' '}
          {sources.map((source, index) => (
            <span key={source.path}>
              {index > 0 ? ' and ' : ''}
              <a href={`${site.repo}/blob/main/${source.path}`}><code>{source.path}</code></a>
            </span>
          ))}
          . Raw frame: <a href={FRAME_URL}><code>live-frame.json</code></a>.
        </p>
      )}
    </div>
  )
}

export function LiveFrameIsland() {
  const [payload, setPayload] = useState(liveFrameSnapshot)

  useEffect(() => {
    let active = true
    fetch(FRAME_URL)
      .then((response) => (response.ok ? response.json() : null))
      .then((next) => {
        if (active && frameFrom(next)) setPayload(next)
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [])

  return <LaneFrame payload={payload} />
}
