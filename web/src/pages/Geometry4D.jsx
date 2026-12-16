import { useEffect, useRef, useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site from '../site.js'

function project(v, c1, s1, c2, s2, width, height, yaw, pitch, zoom) {
  const x = c1 * v[0] - s1 * v[1]
  const y = s1 * v[0] + c1 * v[1]
  const z = c2 * v[2] - s2 * v[3]
  const w = s2 * v[2] + c2 * v[3]
  const d4 = 3.2
  const f = d4 / Math.max(d4 - w, 0.05)
  const px = x * f
  const py = y * f
  const pz = z * f
  const cy = Math.cos(yaw)
  const sy = Math.sin(yaw)
  const x2 = px * cy - pz * sy
  const z2 = px * sy + pz * cy
  const cp = Math.cos(pitch)
  const sp = Math.sin(pitch)
  const y3 = py * cp - z2 * sp
  const z3 = py * sp + z2 * cp
  const persp = 1 / (1 + 0.12 * z3)
  const scale = Math.min(width, height) * 0.30 * zoom
  return [width / 2 + x2 * scale * persp, height / 2 - y3 * scale * persp]
}

export default function Geometry4D({ name, title, eyebrow, lede, description, note }) {
  usePageMeta({ siteUrl: site.url, path: `/${name}`, title: `${title} | ${site.name}`, description })
  const canvasRef = useRef(null)
  const s1Ref = useRef(null)
  const s2Ref = useRef(null)
  const v1Ref = useRef(null)
  const v2Ref = useRef(null)
  const autoRef = useRef(true)
  const yawRef = useRef(0.6)
  const pitchRef = useRef(-0.35)
  const zoomRef = useRef(1)
  const a1Ref = useRef(0)
  const a2Ref = useRef(0)
  const dataRef = useRef(null)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [autoSpin, setAutoSpin] = useState(true)

  useEffect(() => {
    let cancelled = false
    fetch(`/data/geometry/${name}.json`)
      .then((response) => {
        if (!response.ok) throw new Error(`${response.status} ${response.statusText}`)
        return response.json()
      })
      .then((payload) => { if (!cancelled) setData(payload) })
      .catch((fetchError) => { if (!cancelled) setError(fetchError.message || String(fetchError)) })
    return () => { cancelled = true }
  }, [name])

  useEffect(() => { dataRef.current = data }, [data])
  useEffect(() => { autoRef.current = autoSpin }, [autoSpin])

  useEffect(() => {
    if (!data) return undefined
    const canvas = canvasRef.current
    if (!canvas) return undefined
    const ctx = canvas.getContext('2d')
    const dpr = window.devicePixelRatio || 1
    let width = 0
    let height = 0
    let frameId = 0
    let dragging = false
    let lastX = 0
    let lastY = 0
    let pinch = 0

    const resize = () => {
      width = canvas.width = Math.floor(canvas.clientWidth * dpr)
      height = canvas.height = Math.floor(canvas.clientHeight * dpr)
    }

    const drawGroup = (group, c1, s1, c2, s2) => {
      const pts = group.vertices.map((v) => project(v, c1, s1, c2, s2, width, height, yawRef.current, pitchRef.current, zoomRef.current))
      ctx.strokeStyle = group.color
      ctx.globalAlpha = group.alpha === undefined ? 0.55 : group.alpha
      ctx.lineWidth = (group.width || 1.15) * dpr
      ctx.beginPath()
      for (const [i, j] of group.edges) {
        ctx.moveTo(pts[i][0], pts[i][1])
        ctx.lineTo(pts[j][0], pts[j][1])
      }
      ctx.stroke()
      ctx.globalAlpha = 0.95
      ctx.fillStyle = group.color
      for (const point of pts) {
        ctx.beginPath()
        ctx.arc(point[0], point[1], 1.7 * dpr, 0, 6.2832)
        ctx.fill()
      }
    }

    const drawPoints = (group, c1, s1, c2, s2) => {
      ctx.fillStyle = group.color
      ctx.globalAlpha = 0.95
      for (const v of group.vertices) {
        const q = project(v, c1, s1, c2, s2, width, height, yawRef.current, pitchRef.current, zoomRef.current)
        ctx.beginPath()
        ctx.arc(q[0], q[1], 2.6 * dpr, 0, 6.2832)
        ctx.fill()
      }
    }

    const frame = () => {
      if (autoRef.current) {
        a1Ref.current += 0.0055
        a2Ref.current += 0.0035
      }
      if (s1Ref.current) s1Ref.current.value = (a1Ref.current % 6.2832).toFixed(4)
      if (s2Ref.current) s2Ref.current.value = (a2Ref.current % 6.2832).toFixed(4)
      if (v1Ref.current) v1Ref.current.textContent = (a1Ref.current % 6.2832).toFixed(2)
      if (v2Ref.current) v2Ref.current.textContent = (a2Ref.current % 6.2832).toFixed(2)
      const c1 = Math.cos(a1Ref.current)
      const s1 = Math.sin(a1Ref.current)
      const c2 = Math.cos(a2Ref.current)
      const s2 = Math.sin(a2Ref.current)
      ctx.clearRect(0, 0, width, height)
      for (const group of dataRef.current.groups) drawGroup(group, c1, s1, c2, s2)
      for (const group of dataRef.current.points || []) drawPoints(group, c1, s1, c2, s2)
      ctx.globalAlpha = 1
      frameId = requestAnimationFrame(frame)
    }

    const onMouseDown = (event) => {
      dragging = true
      lastX = event.clientX
      lastY = event.clientY
    }
    const onMouseMove = (event) => {
      if (!dragging) return
      yawRef.current += (event.clientX - lastX) * 0.01
      pitchRef.current += (event.clientY - lastY) * 0.01
      lastX = event.clientX
      lastY = event.clientY
    }
    const onMouseUp = () => { dragging = false }
    const onWheel = (event) => {
      event.preventDefault()
      zoomRef.current = Math.max(0.2, Math.min(6, zoomRef.current * Math.exp(-event.deltaY * 0.001)))
    }
    const touchDistance = (touches) => Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY)
    const onTouchStart = (event) => {
      if (event.touches.length === 1) {
        dragging = true
        lastX = event.touches[0].clientX
        lastY = event.touches[0].clientY
        pinch = 0
      } else if (event.touches.length === 2) {
        dragging = false
        pinch = touchDistance(event.touches)
      }
      event.preventDefault()
    }
    const onTouchMove = (event) => {
      if (event.touches.length === 1 && dragging) {
        yawRef.current += (event.touches[0].clientX - lastX) * 0.01
        pitchRef.current += (event.touches[0].clientY - lastY) * 0.01
        lastX = event.touches[0].clientX
        lastY = event.touches[0].clientY
      } else if (event.touches.length === 2) {
        const distance = touchDistance(event.touches)
        if (pinch > 0) zoomRef.current = Math.max(0.2, Math.min(6, zoomRef.current * distance / pinch))
        pinch = distance
      }
      event.preventDefault()
    }
    const onTouchEnd = () => {
      dragging = false
      pinch = 0
    }

    resize()
    canvas.addEventListener('mousedown', onMouseDown)
    window.addEventListener('mouseup', onMouseUp)
    window.addEventListener('mousemove', onMouseMove)
    canvas.addEventListener('wheel', onWheel, { passive: false })
    canvas.addEventListener('touchstart', onTouchStart, { passive: false })
    canvas.addEventListener('touchmove', onTouchMove, { passive: false })
    canvas.addEventListener('touchend', onTouchEnd)
    window.addEventListener('resize', resize)
    frameId = requestAnimationFrame(frame)
    return () => {
      cancelAnimationFrame(frameId)
      canvas.removeEventListener('mousedown', onMouseDown)
      window.removeEventListener('mouseup', onMouseUp)
      window.removeEventListener('mousemove', onMouseMove)
      canvas.removeEventListener('wheel', onWheel)
      canvas.removeEventListener('touchstart', onTouchStart)
      canvas.removeEventListener('touchmove', onTouchMove)
      canvas.removeEventListener('touchend', onTouchEnd)
      window.removeEventListener('resize', resize)
    }
  }, [data])

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">{eyebrow}</p>
          <h1>{title}</h1>
          <p className="lede">{lede}</p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="geometry-stage">
            <canvas ref={canvasRef} className="geometry-canvas" aria-label={`${title} interactive 4D viewer`} />
          </div>
          {error && <p className="sub">Could not load the viewer data: {error}</p>}
          <div className="card">
            {data && (
              <div className="geometry-legend">
                {data.groups.map((group) => (
                  <span key={group.name}>
                    <i className="geometry-dot" style={{ background: group.color }} />
                    {group.name} <span className="sub">({group.vertices.length} v, {group.edges.length} e)</span>
                  </span>
                ))}
                {(data.points || []).map((group) => (
                  <span key={group.name}>
                    <i className="geometry-dot" style={{ background: group.color }} />
                    {group.name} <span className="sub">({group.vertices.length})</span>
                  </span>
                ))}
              </div>
            )}
            <div className="field-row">
              <div className="field">
                <label className="field__label" htmlFor={`${name}-xy`}>xy rotation</label>
                <input ref={s1Ref} className="field__control" id={`${name}-xy`} type="range" min="0" max="6.2832" step="0.0005" defaultValue="0" onChange={(event) => { a1Ref.current = Number(event.target.value) }} />
                <span className="sub" ref={v1Ref}>0.00</span>
              </div>
              <div className="field">
                <label className="field__label" htmlFor={`${name}-zw`}>zw rotation</label>
                <input ref={s2Ref} className="field__control" id={`${name}-zw`} type="range" min="0" max="6.2832" step="0.0005" defaultValue="0" onChange={(event) => { a2Ref.current = Number(event.target.value) }} />
                <span className="sub" ref={v2Ref}>0.00</span>
              </div>
              <label className="field__check">
                <input className="field__check-input" type="checkbox" checked={autoSpin} onChange={(event) => setAutoSpin(event.target.checked)} />
                Auto-spin
              </label>
            </div>
            <p className="sub">{note || 'Drag to orbit, scroll to zoom, and use the sliders to rotate the xy and zw planes.'}</p>
          </div>
        </div>
      </section>
    </>
  )
}
