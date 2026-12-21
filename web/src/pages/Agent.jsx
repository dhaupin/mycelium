import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const exitCodes = [
  ['0', 'success'],
  ['2', 'usage or validation error'],
  ['3', 'missing path or key'],
  ['4', 'path is locked or a conflict occurred'],
  ['5', 'integrity or verification failure'],
]

export default function Agent() {
  const meta = routeMeta('/agent')
  usePageMeta({ siteUrl: site.url, path: '/agent', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Agent lane</p>
          <h1>Machine-readable by default.</h1>
          <p className="lede">
            Local database commands accept <code>--json</code> and return an explicit exit code.
            No prompts, no scraping, and no hidden network calls.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/install">Install</Link>
            <a className="btn btn-ghost" href={`${site.repo}/blob/main/AGENTS.md`}>Read AGENTS.md</a>
          </div>
          <p className="sub">
            Install with <code>pip install mycelium-db</code> or{' '}
            <code>npm install mycelium-db</code>; use <code>npx mycelium-db</code> for a local
            Node install. Registry links are on the install page.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Plan, execute, verify</h2>
          <pre className="code">{`mycelium init demo.npz --dim 64 --json
mycelium put-many demo.npz --file batch.jsonl --json
mycelium search demo.npz --vector "$QUERY" -k 5 --where '{"bucket": 2}' --json
mycelium verify demo.npz --json
mycelium export demo.npz demo.mycs --json
npx mycelium-db inspect demo.mycs --json
python scripts/ops/audit.py soak --level smoke --solve-jobs 5`}</pre>
          <p className="sub">
            Write commands are explicit, reads do not mutate state, and <code>verify</code> checks
            integrity before you trust a file.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Exit codes</h2>
          <div className="table-wrap">
            <table className="attacks">
              <thead><tr><th>code</th><th>meaning</th></tr></thead>
              <tbody>
                {exitCodes.map(([code, meaning]) => (
                  <tr key={code}><td className="mod">{code}</td><td>{meaning}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="sub">
            With <code>--json</code>, both CLIs report errors as structured JSON. The Python CLI
            writes the error object to stdout and puts <code>code</code> and <code>message</code>{' '}
            inside <code>error</code>; the Node CLI writes to stderr and returns a numeric{' '}
            <code>code</code> and string <code>error</code>. Some messages include a next step. A
            missing key returns an error, not a traceback. The Python CLI uses all five codes; the
            Node CLI uses 0, 2, 3, and 5.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="grid">
            <article className="card">
              <h3>Stable identifiers</h3>
              <p>String keys are preserved exactly; duplicate keys in one batch are rejected. LaneSpec has a canonical hash used by reports and receipts. Python JSON responses carry <code>schema: "mycelium-cli@1"</code>.</p>
            </article>
            <article className="card">
              <h3>No hidden side effects</h3>
              <p>No interactive prompts in the installed CLI. No network access in the local DB path. The Python DB takes one writer per path; a second writer fails closed.</p>
            </article>
            <article className="card">
              <h3>Checksums at the boundary</h3>
              <p>MYCS3 carries a SHA-256 trailer over the length-prefixed manifest and codes. Portable shard manifests carry per-shard SHA-256 and relative filenames.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Agent-friendly surfaces</h2>
          <p className="sub">
            The opt-in audit runner follows the same rule: no background upload, no network in
            the local path, and a receipt for every run.{' '}
            <a href={`${site.docs.url}/audit`}>Run a community audit</a>.
          </p>
          <pre className="code">{`mycelium stats demo.npz --json
mycelium search demo.npz --vector "[0.1, 0.2, ...]" -k 5 --json
npx mycelium-db inspect demo.mycs --json
npx mycelium-db scan demo.mycs --prefix note- --limit 20 --json`}</pre>
        </div>
      </section>
    </>
  )
}
