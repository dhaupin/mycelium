import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

export default function Hobbyist() {
  const meta = routeMeta('/hobbyist')
  usePageMeta({ siteUrl: site.url, path: '/hobbyist', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Hobbyist lane</p>
          <h1>Search your own notes locally.</h1>
          <p className="lede">
            One install, one default setting, one portable file. You do not need to know how
            the compression works to use it.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/install">Install</Link>
            <Link className="btn btn-ghost" to="/developer">I need the API</Link>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">1. Install</h2>
          <pre className="code">pip install mycelium-db</pre>
          <p className="sub">
            Python 3.11+; pip installs numpy and scipy. No server, no account, and the local DB
            path makes no network calls at query time. From a checkout, use{' '}
            <code>git clone https://github.com/dhaupin/mycelium.git</code> and{' '}
            <code>pip install -e .</code>.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">2. Index and search</h2>
          <pre className="code">{`from mycelium import MyceliumDB

with MyceliumDB.open("notes.npz", dim=64, compact=True) as db:
    db.put_many(
        ["note-1", "note-2"],
        [vector_a, vector_b],
        [{"title": "First note"}, {"title": "Second note"}],
    )
    hits = db.search(query, k=5)
    for hit in hits:
        print(hit.key, hit.distance, hit.payload)
    db.export_portable("notes.mycs")`}</pre>
          <p className="sub">
            With vectors like these, each code takes 93 bytes; the snapshot adds a small
            manifest and payload overhead. Search uses the compact codes and stays close to an
            exact scan without carrying full vectors. The codes are lossy, so results can differ
            from exact flat search.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">3. Read it anywhere</h2>
          <pre className="code">{`mycelium-db search notes.mycs --vector "[0.1, 0.2, ...]" --k 5 --json`}</pre>
          <p className="sub">
            Node reads and writes the same file directly. There is no Python sidecar and no conversion
            step.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            <article className="card">
              <h3>What you get</h3>
              <p>Compact snapshots, search that stays close to an exact scan, one checksummed file across Python and Node, and local reads with no network hop.</p>
            </article>
            <article className="card">
              <h3>What stays out of your way</h3>
              <p>No codec tuning, lane sweeps, or benchmark setup. No service and no account. One writer per path, with checksummed saves where corrupt files fail instead of returning guesses.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Help test it while you use it</h2>
          <p className="sub">
            Run a 60-second audit on your laptop, or opt in to a few data-only lane solves.
            Nothing uploads automatically, and the commands work offline.
          </p>
          <a className="btn btn-ghost" href={`${site.docs.url}/audit`}>Run a community audit</a>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>When you outgrow the default</h2>
          <p className="sub">
            The developer lane exposes the codec registry, the portable file formats, and the
            lane benchmark rig. Changing how search runs does not rewrite stored vectors;
            private visibility controls publishing, not encryption.
          </p>
          <Link className="btn btn-primary" to="/developer">Open the developer lane</Link>
        </div>
      </section>
    </>
  )
}
