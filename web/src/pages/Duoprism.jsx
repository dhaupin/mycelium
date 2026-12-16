import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const viewers = [
  { href: '/duoprism-halfstep-p', title: 'half-step (p-plane)', text: 'intersection is the duoprism {10}x{12}', color: '#4aa3ff' },
  { href: '/duoprism-halfstep-both', title: 'half-step (both planes)', text: 'intersection is the duoprism {10}x{24}', color: '#4aa3ff' },
  { href: '/duoprism-generic-6deg', title: 'generic 6 degrees', text: 'a new 240-vertex polytope, not a duoprism', color: '#ff5d8f' },
  { href: '/compare120', title: '120 vs 120', text: '600-cell and the duoprism intersection side by side', color: '#c792ff' },
]

export default function Duoprism() {
  const meta = routeMeta('/duoprism')
  usePageMeta({ siteUrl: site.url, path: '/duoprism', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Geometry lab</p>
          <h1>Duoprisms in 4D</h1>
          <p className="lede">
            The three duoprism viewers show two copies of the <code>{'{5}x{12}'}</code> duoprism
            at different 4D orientations. Blue and orange are the inputs; gold is their convex
            intersection. The 120 vs 120 card compares the 600-cell with a duoprism intersection.
          </p>
        </div>
      </section>
      <section className="section">
        <div className="wrap">
          <div className="grid">
            {viewers.map((viewer) => (
              <Link className="card" to={viewer.href} key={viewer.href}>
                <div className="bar" style={{ background: viewer.color }} />
                <h3>{viewer.title}</h3>
                <p>{viewer.text}</p>
              </Link>
            ))}
          </div>
          <p className="sub">
            Each viewer is a self-contained canvas renderer: a 4D rotation, then a perspective
            projection to 3D, then to the screen. Drag to orbit, scroll to zoom, and slide the
            xy/zw controls.
          </p>
        </div>
      </section>
    </>
  )
}
