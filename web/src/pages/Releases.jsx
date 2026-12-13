import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const registries = [
  ['npm', 'mycelium-db@0.2.0', 'SLSA provenance attestation.', 'https://www.npmjs.com/package/mycelium-db/v/0.2.0'],
  ['PyPI', 'mycelium-db==0.2.0', 'Wheel and sdist with integrity bundles.', 'https://pypi.org/project/mycelium-db/0.2.0/'],
  ['Native PyPI', 'mycelium-db-native==0.2.0', 'Linux, macOS, and Windows wheels.', 'https://pypi.org/project/mycelium-db-native/0.2.0/'],
  ['crates.io', 'mycelium-db 0.2.0', 'Published through trusted publishing.', 'https://crates.io/crates/mycelium-db/0.2.0'],
]

const notes = [
  'Remote replication over HTTP and a resumable key cursor.',
  'Change-feed rotation, durable consumer checkpoints, and pruning.',
  'MYCS4 codec descriptors and range-readable sections.',
  'SQL planner, EXPLAIN, and writable PostgreSQL-wire stage 1.',
  'Branches, three-way merge, transactions, backups, and vector shards.',
  'Fail-closed hardening for MYCS3, MYCS4, and MYCD3.',
]

export default function Releases() {
  const meta = routeMeta('/releases')
  usePageMeta({ siteUrl: site.url, path: '/releases', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Releases</p>
          <h1>0.2.0 is the first tagged, provenance-bearing release.</h1>
          <p className="lede">
            It is live on npm, PyPI, and crates.io, and the native PyPI wheel is live for Linux,
            macOS, and Windows.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            {registries.map(([name, version, note, href]) => (
              <article className="card" key={name}>
                <h3>{name}</h3>
                <p><a href={href}><code>{version}</code></a></p>
                <p>{note}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">0.2.0 · 2026-12-12</h2>
          <p className="sub">
            First tagged release. The tag is <code>v0.2.0</code>; it is immutable.
          </p>
          <ul>
            {notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
          <p className="sub">
            Full notes: <a href={`${site.repo}/blob/main/CHANGELOG.md`}>CHANGELOG.md</a> · release
            evidence: <a href={`${site.repo}/blob/main/labs/reports/T119_RELEASE.md`}>T119_RELEASE.md</a>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">0.1.0 · bootstrap</h2>
          <p className="sub">
            The untagged first upload. It proved the package names and the install paths, but it
            has no release tag and the npm upload has no provenance. Use 0.2.0.
          </p>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>Verify a release</h2>
          <pre className="code">{`pip install mycelium-db==0.2.0
npm install mycelium-db@0.2.0
cargo add mycelium-db@0.2.0
python scripts/check_published.py`}</pre>
          <p className="sub">
            The check compares all four public projects with the local version. The release lane
            is <code>.github/workflows/release.yml</code>; every publish job uses OIDC or trusted
            publishing, with no long-lived registry token.
          </p>
        </div>
      </section>
    </>
  )
}
