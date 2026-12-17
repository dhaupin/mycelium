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
        <p className="sub">Last updated 2026-12-16. This page covers the public mycelium site, not the installed library.</p>

        <h2>Who runs this site</h2>
        <p>
          <code>mycelium.creadev.org</code> is an independent open-source project maintained by
          dhaupin and Creadev.org contributors. This page explains what the public site collects and
          how to ask a privacy question. It is not legal advice. For a privacy request, open an issue
          at <a href={`${site.repo}/issues`}>{site.repo}/issues</a>; do not put sensitive personal
          data in a public issue.
        </p>

        <h2>What this site stores on your device</h2>
        <p>
          The site stores your theme and paint-scheme choice in <code>localStorage</code> under the
          keys <code>site-theme</code> and <code>site-paint-scheme</code>. It does not create an
          account, profile, or advertising identifier. Clearing site data removes those
          preferences.
        </p>

        <h2>Analytics: Cloudflare Zaraz and Google Analytics 4</h2>
        <p>
          The site uses Cloudflare Zaraz to load Google Analytics 4 (GA4). GA4 helps us understand
          aggregate traffic: which pages and docs are used, how visitors arrive, and whether the
          site is working. Zaraz is Cloudflare's tag manager; Cloudflare and Google process data
          under their own terms.
        </p>
        <p>
          GA4 may collect the page URL or path, referrer, approximate location derived from IP
          address, browser and device type, operating system, language, interaction events, and a
          pseudonymous client identifier. Google may receive that data and may process IP addresses
          for coarse location and security. Zaraz and GA4 may set first-party cookies such as{' '}
          <code>_ga</code> and <code>_ga_&lt;container&gt;</code>; their lifetimes depend on the
          GA4 property and are typically up to two years. Cloudflare may also set security cookies
          such as <code>__cf_bm</code> when it applies bot protection.
        </p>
        <p>
          The project does not sell personal information. The site's analytics is intended for
          aggregate usage and performance measurement, not advertising or remarketing. Blocking
          analytics does not affect the installed library, the docs, or the local database path.
        </p>

        <h2>Host logs and security</h2>
        <p>
          Cloudflare Pages serves this site. Cloudflare may process request metadata such as IP
          address, user agent, path, timing, and security events, and may retain it under its own
          terms. The content security policy permits same-origin, inline, and Cloudflare insights
          scripts; Cloudflare Zaraz injects its tag at the edge so the host can report aggregate
          performance and security data.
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

        <h2>Cookies and your choices</h2>
        <p>
          You can block or delete cookies and <code>localStorage</code> in your browser, use a
          private window, or install Google's{' '}
          <a href="https://tools.google.com/dlpage/gaoptout">Analytics opt-out browser add-on</a>.
          These controls may reset theme preferences. The site does not currently present a separate
          cookie-consent banner; if you are in a region that requires opt-in consent, block analytics
          with your browser until a consent control is available. We do not promise that third-party
          services honor every Do Not Track or Global Privacy Control signal.
        </p>

        <h2>Retention</h2>
        <ul>
          <li>Theme preferences stay in <code>localStorage</code> until you clear them.</li>
          <li>Public lane receipts expire after 30 days.</li>
          <li>Cloudflare retains request and security logs under its own terms.</li>
          <li>GA4 retention is set in the GA4 property. Google allows up to 14 months for
            user-level data; aggregate reports may be kept longer.</li>
        </ul>

        <h2>Sharing and processors</h2>
        <p>
          Cloudflare provides hosting, security, Zaraz, and insights. Google provides GA4. Those
          providers process data under their own terms and may act as processors or independent
          controllers for their own purposes. The project does not sell personal information. We may
          disclose data if required by law or to protect the site, its users, or the project.
        </p>

        <h2>External services</h2>
        <p>
          npm, PyPI, crates.io, GitHub, Cloudflare, Google, and the docs host are separate services
          with their own privacy policies. This page does not control what they collect.
        </p>

        <h2>International transfers</h2>
        <p>
          Cloudflare and Google operate globally, so data may be processed outside your country.
          Those providers describe their transfer safeguards in their privacy terms.
        </p>

        <h2>Your rights</h2>
        <p>
          Depending on where you live, you may have the right to access, correct, delete, restrict,
          object to, or port personal data, or to withdraw consent. Contact us through the GitHub
          issue link above; we may need to verify a request. If you are in the EEA, UK, or
          Switzerland, you may also complain to your local supervisory authority.
        </p>
        <p>
          California residents may request to know, delete, or correct personal information, and may
          opt out of sale or sharing. The project does not sell personal information. We do not
          knowingly collect sensitive personal information through this site. We will not
          discriminate against you for exercising a privacy right. An authorized agent may submit a
          request with proof of authority.
        </p>

        <h2>Children</h2>
        <p>
          This site is not directed to children under 13, or under the minimum age in your
          jurisdiction. If you believe a child submitted personal data, open an issue so we can
          remove it.
        </p>

        <h2>Security</h2>
        <p>
          The site uses HTTPS and limits access to its stores and deployment settings. No method is
          perfectly secure. Do not submit secrets, private vectors, credentials, or personal data to
          a public receipt endpoint or a public issue.
        </p>

        <h2>Changes</h2>
        <p>
          We may update this page when the site or its providers change. The date at the top is the
          current version; material changes will also appear in the repository history.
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
