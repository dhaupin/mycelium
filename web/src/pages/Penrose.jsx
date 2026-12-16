import { useEffect, useRef, useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site from '../site.js'

export default function Penrose() {
  usePageMeta({
    siteUrl: site.url,
    path: '/penrose',
    title: 'Penrose tiling | mycelium',
    description: 'A Penrose pentagrid: 4,293 rhombi with five-fold symmetry and a thick/thin ratio near the golden ratio, rendered in an interactive 2D canvas.',
  })
  const canvasRef = useRef(null)
  const dataRef = useRef(null)
  const fitRef = useRef({ cx: 0, cy: 0, extent: 1 })
  const viewRef = useRef({ scale: 1, ox: 0, oy: 0 })
  const gridRef = useRef(true)
  const [grid, setGrid] = useState(true)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    fetch('/data/geometry/penrose.json')
      .then((response) => {
        if (!response.ok) throw new Error(`${response.status} ${response.statusText}`)
        return response.json()
      })
      .then((payload) => { if (!cancelled) setData(payload) })
      .catch((fetchError) => { if (!cancelled) setError(fetchError.message || String(fetchError)) })
    return () => { cancelled = true }
  }, [])

  useEffect(() => { dataRef.current = data }, [data])
  useEffect(() => { gridRef.current = grid }, [grid])

  useEffect(() => {
    if (!data) return undefined
    const canvas = canvasRef.current
    if (!canvas) return undefined
    const ctx = canvas.getContext('2d')
    const dpr = window.devicePixelRatio || 1
    let width = 0
    let height = 0

    const resize = () => {
      width = canvas.width = Math.floor(canvas.clientWidth * dpr)
      height = canvas.height = Math.floor(canvas.clientHeight * dpr)
    }

    const toScreen = (x, y) => {
      const view = viewRef.current
      return [x * view.scale + view.ox, -y * view.scale + view.oy]
    }

    const resetView = () => {
      resize()
      let minX = Infinity
      let minY = Infinity
      let maxX = -Infinity
      let maxY = -Infinity
      for (const [x, y] of data.vertices) {
        if (x < minX) minX = x
        if (x > maxX) maxX = x
        if (y < minY) minY = y
        if (y > maxY) maxY = y
      }
      const cx = (minX + maxX) / 2
      const cy = (minY + maxY) / 2
      const extent = Math.max(maxX - minX, maxY - minY, 1e-9)
      fitRef.current = { cx, cy, extent }
      const scale = Math.min(width, height) * 0.92 / extent
      viewRef.current = { scale, ox: width / 2 - cx * scale, oy: height / 2 + cy * scale }
    }

    const drawGrid = () => {
      const { normals, offsets, colors } = data.grid
      const radius = fitRef.current.extent * 1.2 + 2
      ctx.lineWidth = dpr
      for (let j = 0; j < normals.length; j += 1) {
        ctx.strokeStyle = colors[j]
        ctx.globalAlpha = 0.35
        const nx = normals[j][0]
        const ny = normals[j][1]
        const px = -ny
        const py = nx
        for (let k = -60; k <= 60; k += 1) {
          const c = k + offsets[j]
          const bx = nx * c
          const by = ny * c
          const a = toScreen(bx - px * radius, by - py * radius)
          const b = toScreen(bx + px * radius, by + py * radius)
          ctx.beginPath()
          ctx.moveTo(a[0], a[1])
          ctx.lineTo(b[0], b[1])
          ctx.stroke()
        }
      }
      ctx.globalAlpha = 1
    }

    const draw = () => {
      ctx.clearRect(0, 0, width, height)
      if (gridRef.current) drawGrid()
      ctx.lineWidth = 0.6 * dpr
      ctx.strokeStyle = 'rgba(11, 13, 18, 0.9)'
      for (const [a, b, c, d, thick] of data.rhombi) {
        const A = toScreen(data.vertices[a][0], data.vertices[a][1])
        const B = toScreen(data.vertices[b][0], data.vertices[b][1])
        const C = toScreen(data.vertices[c][0], data.vertices[c][1])
        const D = toScreen(data.vertices[d][0], data.vertices[d][1])
        ctx.beginPath()
        ctx.moveTo(A[0], A[1])
        ctx.lineTo(B[0], B[1])
        ctx.lineTo(C[0], C[1])
        ctx.lineTo(D[0], D[1])
        ctx.closePath()
        ctx.fillStyle = thick ? 'rgba(255, 179, 71, 0.78)' : 'rgba(74, 163, 255, 0.72)'
        ctx.fill()
        ctx.stroke()
      }
    }

    let dragging = false
    let lastX = 0
    let lastY = 0
    let pinch = 0
    const onMouseDown = (event) => {
      dragging = true
      lastX = event.clientX
      lastY = event.clientY
    }
    const onMouseUp = () => { dragging = false }
    const onMouseMove = (event) => {
      if (!dragging) return
      viewRef.current.ox += (event.clientX - lastX) * dpr
      viewRef.current.oy += (event.clientY - lastY) * dpr
      lastX = event.clientX
      lastY = event.clientY
      draw()
    }
    const onWheel = (event) => {
      event.preventDefault()
      const mx = event.clientX * dpr
      const my = event.clientY * dpr
      const factor = Math.exp(-event.deltaY * 0.0015)
      const view = viewRef.current
      view.ox = mx + (view.ox - mx) * factor
      view.oy = my + (view.oy - my) * factor
      view.scale *= factor
      draw()
    }
    const distance = (touches) => Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY)
    const onTouchStart = (event) => {
      if (event.touches.length === 1) {
        dragging = true
        lastX = event.touches[0].clientX
        lastY = event.touches[0].clientY
        pinch = 0
      } else if (event.touches.length === 2) {
        dragging = false
        pinch = distance(event.touches)
      }
      event.preventDefault()
    }
    const onTouchMove = (event) => {
      if (event.touches.length === 1 && dragging) {
        viewRef.current.ox += (event.touches[0].clientX - lastX) * dpr
        viewRef.current.oy += (event.touches[0].clientY - lastY) * dpr
        lastX = event.touches[0].clientX
        lastY = event.touches[0].clientY
        draw()
      } else if (event.touches.length === 2) {
        const next = distance(event.touches)
        const mx = (event.touches[0].clientX + event.touches[1].clientX) / 2 * dpr
        const my = (event.touches[0].clientY + event.touches[1].clientY) / 2 * dpr
        if (pinch > 0) {
          const factor = next / pinch
          const view = viewRef.current
          view.ox = mx + (view.ox - mx) * factor
          view.oy = my + (view.oy - my) * factor
          view.scale *= factor
          draw()
        }
        pinch = next
      }
      event.preventDefault()
    }
    const onTouchEnd = () => {
      dragging = false
      pinch = 0
    }

    resetView()
    draw()
    canvas.addEventListener('mousedown', onMouseDown)
    window.addEventListener('mouseup', onMouseUp)
    window.addEventListener('mousemove', onMouseMove)
    canvas.addEventListener('wheel', onWheel, { passive: false })
    canvas.addEventListener('touchstart', onTouchStart, { passive: false })
    canvas.addEventListener('touchmove', onTouchMove, { passive: false })
    canvas.addEventListener('touchend', onTouchEnd)
    const onResize = () => { resize(); draw() }
    window.addEventListener('resize', onResize)
    return () => {
      canvas.removeEventListener('mousedown', onMouseDown)
      window.removeEventListener('mouseup', onMouseUp)
      window.removeEventListener('mousemove', onMouseMove)
      canvas.removeEventListener('wheel', onWheel)
      canvas.removeEventListener('touchstart', onTouchStart)
      canvas.removeEventListener('touchmove', onTouchMove)
      canvas.removeEventListener('touchend', onTouchEnd)
      window.removeEventListener('resize', onResize)
    }
  }, [data])

  useEffect(() => {
    if (!data || !canvasRef.current) return
    const canvas = canvasRef.current
    const ctx = canvas.getContext('2d')
    const dpr = window.devicePixelRatio || 1
    const width = canvas.width
    const height = canvas.height
    const view = viewRef.current
    const toScreen = (x, y) => [x * view.scale + view.ox, -y * view.scale + view.oy]
    ctx.clearRect(0, 0, width, height)
    if (grid) {
      const { normals, offsets, colors } = data.grid
      const radius = fitRef.current.extent * 1.2 + 2
      ctx.lineWidth = dpr
      for (let j = 0; j < normals.length; j += 1) {
        ctx.strokeStyle = colors[j]
        ctx.globalAlpha = 0.35
        const nx = normals[j][0]
        const ny = normals[j][1]
        const px = -ny
        const py = nx
        for (let k = -60; k <= 60; k += 1) {
          const c = k + offsets[j]
          const bx = nx * c
          const by = ny * c
          const a = toScreen(bx - px * radius, by - py * radius)
          const b = toScreen(bx + px * radius, by + py * radius)
          ctx.beginPath()
          ctx.moveTo(a[0], a[1])
          ctx.lineTo(b[0], b[1])
          ctx.stroke()
        }
      }
      ctx.globalAlpha = 1
    }
    ctx.lineWidth = 0.6 * dpr
    ctx.strokeStyle = 'rgba(11, 13, 18, 0.9)'
    for (const [a, b, c, d, thick] of data.rhombi) {
      const A = toScreen(data.vertices[a][0], data.vertices[a][1])
      const B = toScreen(data.vertices[b][0], data.vertices[b][1])
      const C = toScreen(data.vertices[c][0], data.vertices[c][1])
      const D = toScreen(data.vertices[d][0], data.vertices[d][1])
      ctx.beginPath()
      ctx.moveTo(A[0], A[1])
      ctx.lineTo(B[0], B[1])
      ctx.lineTo(C[0], C[1])
      ctx.lineTo(D[0], D[1])
      ctx.closePath()
      ctx.fillStyle = thick ? 'rgba(255, 179, 71, 0.78)' : 'rgba(74, 163, 255, 0.72)'
      ctx.fill()
      ctx.stroke()
    }
  }, [grid, data])

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Geometry lab</p>
          <h1>Penrose tiling (pentagrid)</h1>
          <p className="lede">
            A 2D aperiodic tiling with five-fold symmetry. The pentagrid construction places five
            families of parallel lines; their intersections become the rhombi, and the thick/thin
            rhombus count ratio converges to the golden ratio.
          </p>
        </div>
      </section>
      <section className="section">
        <div className="wrap">
          <div className="geometry-stage">
            <canvas ref={canvasRef} className="geometry-canvas" aria-label="Penrose tiling interactive viewer" />
          </div>
          {error && <p className="sub">Could not load the tiling: {error}</p>}
          <div className="card">
            <label className="field__check">
              <input className="field__check-input" type="checkbox" checked={grid} onChange={(event) => setGrid(event.target.checked)} />
              Show the pentagrid
            </label>
            <p className="sub">
              {data ? `${data.rhombi.length} rhombi, ${data.vertices.length} vertices, thick/thin ${data.ratio.toFixed(4)} (phi 1.6180)` : 'Loading tiling...'}
            </p>
            <p className="sub">Drag to pan, scroll or pinch to zoom.</p>
          </div>
        </div>
      </section>
    </>
  )
}
