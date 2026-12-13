import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

export default function Terms() {
  const meta = routeMeta('/terms')
  usePageMeta({ siteUrl: site.url, path: '/terms', title: meta.title, description: meta.description })
  return (
    <section className="section" style={{ paddingTop: 56 }}>
      <div className="wrap legal">
        <h1>Terms</h1>
        <p className="sub">Last updated 2026-12-13. These terms cover this public site.</p>

        <h2>Independent project and names</h2>
        <p>
          <code>mycelium-db</code> is an independent open-source project maintained by dhaupin and
          Creadev.org contributors. It is not affiliated with, endorsed by, or sponsored by any other
          product, company, dataset, or project called Mycelium, including Mycelium Network /
          mycelium.global, NOAA's MYCS3 geodetic product, or any other MyceliumDB, Mycelium DB, or
          similarly named database. "Mycelium" is used as a descriptive technical name. The package
          name <code>mycelium-db</code> identifies this project only. See{' '}
          <a href={`${site.repo}/blob/main/LEGAL.md`}>LEGAL.md</a> for the naming record.
        </p>

        <h2>Software license</h2>
        <p>
          The software is released under the MIT license in the{' '}
          <a href={`${site.repo}/blob/main/LICENSE`}>LICENSE</a>. The license controls your rights
          to use, copy, modify, and distribute the software. If this page and the license disagree
          about the software, the license controls.
        </p>

        <h2>Informational content</h2>
        <p>
          Benchmark tables, roadmap notes, diagrams, and performance statements are local receipts
          and research notes. They are not an offer, a service commitment, an SLA, a warranty, or a
          promise that a result transfers to your corpus or hardware. Measure your own workload
          before relying on a number. Nothing on this site is professional, legal, security, or
          investment advice.
        </p>

        <h2>Acceptable use</h2>
        <p>
          Do not use this site or its API to attack or overload systems you do not own, bypass
          access controls, or violate applicable law. Do not submit private vectors, keys, payloads,
          credentials, or personal data to the public lane receipt endpoint.
        </p>

        <h2>Public receipts and submissions</h2>
        <p>
          Lane receipts are public data. If you submit one, you confirm that it contains no
          confidential or personal information and you permit the project to store and publish it.
          The receipt endpoint validates data only; it does not execute submitted commands or run
          submitted compute.
        </p>

        <h2>No service warranty</h2>
        <p>
          The site and its content are provided as is. To the maximum extent permitted by law, the
          authors and contributors are not liable for damages arising from use of the site or
          inability to use it. The fuller disclaimers are in{' '}
          <a href={`${site.repo}/blob/main/LEGAL.md`}>LEGAL.md</a>. Some jurisdictions do not allow
          certain exclusions, so those limits apply only to the extent the law allows.
        </p>

        <h2>Third-party services</h2>
        <p>
          Links to npm, PyPI, crates.io, GitHub, Cloudflare, Google, and other services are provided
          for convenience. Those services have their own terms and privacy policies; this project
          does not control them.
        </p>

        <h2>Changes and availability</h2>
        <p>
          Content, routes, and the public edge API may change or be removed. There is no
          availability guarantee for the site. The release policy for the software is in{' '}
          <a href={`${site.repo}/blob/main/CHANGELOG.md`}>CHANGELOG.md</a> and{' '}
          <a href={`${site.docs.url}/publishing`}>docs/PUBLISHING.md</a>.
        </p>

        <h2>General</h2>
        <p>
          If a provision of these terms is unenforceable, the rest remains in effect. A failure to
          enforce a provision is not a waiver. These terms are the entire agreement about the public
          site; the MIT license governs the software. Nothing here limits a right that applicable
          law does not allow us to limit.
        </p>

        <h2>Contact and security reports</h2>
        <p>
          For general questions, open an issue at{' '}
          <a href={`${site.repo}/issues`}>{site.repo}/issues</a>. Do not open a public issue for a
          suspected vulnerability. Use the private channel in{' '}
          <a href={`${site.repo}/blob/main/SECURITY.md`}>SECURITY.md</a>.
        </p>
        <p><Link to="/" className="btn btn-ghost">Back home</Link></p>
      </div>
    </section>
  )
}
