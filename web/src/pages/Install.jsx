import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases_ui.json'

const surfaces = [
  ['Python', 'pip install mycelium-db', 'Python 3.11+. Import mycelium. Optional native wheel: mycelium-db-native.'],
  ['Node', 'npm install mycelium-db', 'Node 20+. CLI npx mycelium-db, or mycelium-db after a global install. Reads and writes the same MYCS3 snapshots across all six codecs.'],
  ['Rust', 'cargo add mycelium-db', 'Library crate mycelium_core.'],
]

const registrySurface = {
  npm: 'Node',
  PyPI: 'Python',
  'Native PyPI': 'Native Python',
  'crates.io': 'Rust',
}

const installCommand = {
  npm: 'npm install mycelium-db',
  PyPI: 'pip install mycelium-db',
  'Native PyPI': 'pip install mycelium-db-native',
  'crates.io': 'cargo add mycelium-db',
}

export default function Install() {
  const meta = routeMeta('/install')
  const latest = releases.releases[0] || {}
  const published = releases.registries.map((registry) => [
    registrySurface[registry.id] || registry.id,
    registry.version || 'unpublished',
    installCommand[registry.id] || registry.project,
  ])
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
              <h3><Link to="/hobbyist">Start locally</Link></h3>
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
                  <tr key={surface}><td>{surface}</td><td>{version}</td><td className="mod"><code>{command}</code></td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="sub">
            Local version is <code>{releases.local_version}</code>. The table above lists the
            published version on each registry. {latest.summary || 'See CHANGELOG.md for the release notes.'} Publish dates and status are on{' '}
            <Link to="/releases">/releases</Link>.
          </p>
        </div>
      </section>
    </>
  )
}
