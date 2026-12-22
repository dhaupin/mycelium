/**
 * pages/Why.jsx - why the shell exists
 *
 * The prose lives once, in `web/src/shared/why.md`: this page renders it and
 * `coreforge sync` projects the same file into the docs lane. The headline is
 * the route's own meta from site.config.js, so neither half carries a second
 * copy of the words.
 */
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import Markdown from '../components/Markdown.jsx'
import source from '../shared/why.md?raw'

export default function Why() {
  const meta = routeMeta('/why')
  usePageMeta({ siteUrl: site.url, path: '/why', title: meta.title, description: meta.description })
  return (
    <>
      <section className="section">
        <div className="wrap">
          <p className="eyebrow">why</p>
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
