/**
 * pages/How.jsx - the path from an empty repo to a green check
 *
 * The prose lives once, in `web/src/shared/how.md`: this page renders it and
 * `coreforge sync` projects the same file into the docs lane. The headline is
 * the route's own meta from site.config.js, so neither half carries a second
 * copy of the words.
 */
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import Markdown from '../components/Markdown.jsx'
import source from '../shared/how.md?raw'

export default function How() {
  const meta = routeMeta('/how')
  usePageMeta({ siteUrl: site.url, path: '/how', title: meta.title, description: meta.description })
  return (
    <>
      <section className="section">
        <div className="wrap">
          <p className="eyebrow">how</p>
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
