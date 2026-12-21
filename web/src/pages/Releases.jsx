import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import releases from '../data/releases.json'

const statusCopy = {
  current: 'Matches the local version.',
  ahead: 'Ahead of the local version.',
  behind: 'Behind the local version.',
  unknown: 'Registry did not answer and no cached version exists.',
}

function dateLabel(value) {
  if (!value) return 'date unknown'
  return String(value).slice(0, 10)
}

function renderInline(text) {
  return String(text).split('`').map((part, index) => (index % 2 === 1 ? <code key={index}>{part}</code> : part))
}

function notesFor(release, limit = 6) {
  return release.sections.flatMap((section) => section.notes).slice(0, limit)
}

function noteCount(release) {
  return release.sections.reduce((total, section) => total + section.notes.length, 0)
}

export default function Releases() {
  const meta = routeMeta('/releases')
  usePageMeta({ siteUrl: site.url, path: '/releases', title: meta.title, description: meta.description })
  const latest = releases.releases[0] || {}
  const checked = dateLabel(releases.registry_checked_at)
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Releases</p>
          <h1>Release ledger.</h1>
          <p className="lede">
            {latest.summary || 'Release entries are read from CHANGELOG.md and the public registries.'}
          </p>
          <p className="sub">
            Local version <code>{releases.local_version}</code>. The registry cards below show the
            published version for each project; a <code>behind</code> status means the registry
            serves an older version than this checkout. The release ledger is generated from{' '}
            <code>CHANGELOG.md</code> and the npm, both PyPI projects, and crates.io
            APIs; it does not keep a second copy of the release story.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Registry status</h2>
          <div className="grid">
            {releases.registries.map((registry) => (
              <article className="card" key={registry.id}>
                <h3>{registry.id}</h3>
                <p>
                  <a href={registry.version_page || registry.page}>
                    <code>{registry.project}</code>{registry.version ? ` ${registry.version}` : ''}
                  </a>
                </p>
                <p>{statusCopy[registry.status] || statusCopy.unknown}</p>
                <p className="sub">
                  {registry.published_at
                    ? `Published ${dateLabel(registry.published_at)}.`
                    : 'Publish time not reported.'}
                  {registry.stale ? ' Cached; this build did not reach the registry.' : ''}
                </p>
              </article>
            ))}
          </div>
          <p className="sub">
            Registry snapshot: <strong>{releases.registry_status}</strong> · checked {checked}.
            {releases.registry_status === 'live'
              ? ' Every public project answered.'
              : <> Run <code>npm run releases:sync</code> to refresh the cached versions.</>}
          </p>
          {releases.warnings.length > 0 && (
            <ul>
              {releases.warnings.map((warning) => <li key={warning}>{warning}</li>)}
            </ul>
          )}
        </div>
      </section>

      {releases.releases.map((release) => {
        const notes = notesFor(release)
        const total = noteCount(release)
        return (
          <section className="section" key={release.version}>
            <div className="wrap">
              <h2 className="section-title">{release.version} · {release.date}</h2>
              {release.summary && <p className="sub">{renderInline(release.summary)}</p>}
              <ul>
                {notes.map((note) => <li key={note}>{renderInline(note)}</li>)}
              </ul>
              <p className="sub">
                Showing {notes.length} of {total} changelog entries.
                {' '}<a href={release.url}>Read the full {release.version} entry</a>.
              </p>
            </div>
          </section>
        )
      })}

      <section className="band band-cta">
        <div className="wrap">
          <h2>Verify a release</h2>
          <pre className="code">{`pip install mycelium-db==${releases.local_version}
npm install mycelium-db@${releases.local_version}
cargo add mycelium-db@${releases.local_version}
python scripts/check_published.py`}</pre>
          <p className="sub">
            The check compares all four public projects with the local version. The tag lane
            is <code>.github/workflows/publish.yml</code>; every publish job uses OIDC or trusted
            publishing, with no long-lived registry token. The release job waits for all four
            publisher jobs, then attaches the npm tarball, Python distributions, native wheels,
            and crate to the GitHub Release.
          </p>
          <p className="sub">
            To update the release notes on this page, edit <code>CHANGELOG.md</code> and run{' '}
            <code>npm run releases:sync</code>. The build runs the generator offline: it re-reads
            the changelog, keeps the last registry snapshot, and does not invent a release note.
          </p>
        </div>
      </section>
    </>
  )
}
