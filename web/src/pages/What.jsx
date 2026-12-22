/**
 * pages/What.jsx - the parts list and what owns each one
 *
 * The prose lives once, in `web/src/shared/what.md`: this page renders it and
 * `coreforge sync` projects the same file into the docs lane. The headline is
 * the route's own meta from site.config.js, so neither half carries a second
 * copy of the words.
 */
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import Markdown from '../components/Markdown.jsx'
import source from '../shared/what.md?raw'

export default function What() {
  const meta = routeMeta('/what')
  usePageMeta({ siteUrl: site.url, path: '/what', title: meta.title, description: meta.description })
  return (
    <>
      <section className="section">
        <div className="wrap">
          <p className="eyebrow">what</p>
          <h1>{meta.title}</h1>
          <p className="lede">{meta.description}</p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <Markdown source={source} />
        </div>
      </section>
    </>
  )
}
