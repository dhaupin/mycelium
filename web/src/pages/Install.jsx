import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const surfaces = [
  ['Python', 'pip install mycelium-db', 'Import mycelium. Optional native wheel: mycelium-db-native.'],
  ['Node', 'npm install mycelium-db', 'CLI mycelium-db. Reads and writes the same MYCS3 snapshots.'],
  ['Rust', 'cargo add mycelium-db', 'Library crate mycelium_core.'],
]

const published = [
  ['Python', '0.2.0', 'pip install mycelium-db'],
  ['Node', '0.2.0', 'npm install mycelium-db'],
  ['Rust', '0.2.0', 'cargo add mycelium-db'],
  ['Native Python', '0.2.0', 'pip install mycelium-db-native'],
]

export default function Install() {
  const meta = routeMeta('/install')
  usePageMeta({ siteUrl: site.url, path: '/install', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Install</p>
          <h1>Install mycelium-db.</h1>
          <p className="lede">
            The same package name on npm, PyPI, and crates.io. Start from a registry, or clone
            the repository when you want the examples, experiments, browser lab, and site build.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            {surfaces.map(([name, command, note]) => (
              <article className="card" key={name}>
                <h3>{name}</h3>
                <pre className="code"><code>{command}</code></pre>
                <p>{note}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">From a checkout</h2>
          <p className="sub">
            Clone when you want the research tree, runnable examples, and the generated site
            source:
          </p>
          <pre className="code">{`git clone https://github.com/dhaupin/mycelium.git
cd mycelium
pip install -e ".[dev,plot,experiments]"
python -m examples.quickstart`}</pre>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Pick a lane</h2>
          <div className="grid">
            <article className="card">
              <h3><Link to="/hobbyist">Start in ten minutes</Link></h3>
              <p>Install, index your notes, search locally, and export one portable snapshot.</p>
            </article>
            <article className="card">
              <h3><Link to="/developer">Build with the API</Link></h3>
              <p>Choose a codec lane, prove it on your corpus, and ship Python or Node without rewriting stored bytes.</p>
            </article>
            <article className="card">
              <h3><Link to="/agent">Automate it</Link></h3>
              <p>Stable JSON commands, explicit exit codes, and no interactive prompts.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What is published</h2>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>surface</th><th>version</th><th>install</th></tr></thead>
              <tbody>
                {published.map(([surface, version, command]) => (
                  <tr key={surface}><td>{surface}</td><td>{version}</td><td className="mod">{command}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="sub">
            0.2.0 is the first tagged, provenance-bearing release. npm and both PyPI projects
            carry attestations. 0.1.0 was the untagged bootstrap.
          </p>
        </div>
      </section>
    </>
  )
}
