import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

export default function Privacy() {
  const meta = routeMeta('/privacy')
  usePageMeta({ siteUrl: site.url, path: '/privacy', title: meta.title, description: meta.description })
  return (
    <section className="section" style={{ paddingTop: 56 }}>
      <div className="wrap legal">
        <h1>Privacy</h1>
        <p className="sub">Last updated 2026-12-13. This page covers the public mycelium site, not the installed library.</p>

        <h2>What this site stores on your device</h2>
        <p>
          The site stores your theme and paint-scheme choice in <code>localStorage</code> under the
          keys <code>site-theme</code> and <code>site-paint-scheme</code>. It does not create an
          account, profile, or advertising identifier. Clearing site data removes those
          preferences.
        </p>

        <h2>What the host may process</h2>
        <p>
          Cloudflare Pages serves this site. Cloudflare may process request metadata such as IP
          address, user agent, path, timing, and security events under its own terms. The site
          does not add third-party advertising, analytics, or tracking pixels. The content
          security policy permits Cloudflare's own insights endpoint so the host can report
          aggregate performance and security data.
        </p>

        <h2>Lane receipts and the edge API</h2>
        <p>
          If a browser job is submitted to <code>/api/lanes/receipts</code>, the endpoint stores a
          bounded JSON receipt and a SHA-256 hash of the request IP. The receipt has a 30-day
          time to live and the per-client write gate is 60 seconds. The endpoint does not execute a
          submitted command, run compute, or accept credentials or cookies. Receipts are public:
          do not submit private vectors, keys, payloads, or personal data.
        </p>

        <h2>Browser lab and benchmark</h2>
        <p>
          The lab and benchmark pages run in one Web Worker on your device. Results stay in the
          tab. Export and copy are explicit actions; the benchmark's Submit button only copies a
          report and opens a normal GitHub issue form. GitHub then handles the content under its
          own privacy policy.
        </p>

        <h2>Community audit</h2>
        <p>
          <code>scripts/ops/audit.py</code> writes soak, scale, and solve receipts to a local work
          directory. It does not upload them. Publishing a receipt is a separate action you take.
        </p>

        <h2>External links</h2>
        <p>
          npm, PyPI, crates.io, GitHub, and the docs host are separate services with their own
          privacy policies. This page does not control what they collect.
        </p>

        <h2>Contact</h2>
        <p>
          Open an issue at <a href={`${site.repo}/issues`}>{site.repo}/issues</a>. For a security
          report, use the private channel in{' '}
          <a href={`${site.repo}/blob/main/SECURITY.md`}>SECURITY.md</a>.
        </p>
        <p><Link to="/" className="btn btn-ghost">Back home</Link></p>
      </div>
    </section>
  )
}
