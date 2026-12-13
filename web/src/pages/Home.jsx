/**
 * pages/Home.jsx - the landing placeholder. Replace the copy, keep the
 * structure: usePageMeta lives in the component BODY (calling it inside
 * another effect was an invalid hook call), the .code pre carries the token
 * classes the docs Rouge output shares, and CTAs compose .btn + a modifier.
 */
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

export default function Home() {
  const meta = routeMeta('/')
  usePageMeta({ siteUrl: site.url, path: '/', title: meta.title, description: meta.description })
  return (
    <section className="hero">
      <div className="wrap">
        <p className="eyebrow">{site.name}</p>
        <h1>{site.tagline}</h1>
        <p className="lede">{site.description}</p>
        <div className="cta-row">
          <a className="btn btn-primary" href={site.repo}>See the repo</a>
          <a className="btn btn-ghost" href={`${site.docs.url}/`}>Read the docs</a>
        </div>
        <pre className="code"><span className="cm"># this landing is a placeholder</span>{'\n'}edit <span className="k">web/src/pages/Home.jsx</span>{'\n'}<span className="cm"># the identity lives in site.config.js</span></pre>
      </div>
    </section>
  )
}
