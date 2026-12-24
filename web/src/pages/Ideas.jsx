import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const IDEAS_URL = '/data/codec_ideas.json'
const NEGATIVES_URL = '/data/codec_negative_results.json'

const TRACK_LABELS = {
  'lane-result': 'Lane result',
  proposal: 'Proposal',
}

const VERDICT_LABELS = {
  'rejected-no-go': 'Rejected: no-go',
  'rejected-measured': 'Rejected: measured',
  inconclusive: 'Inconclusive',
  reverted: 'Reverted',
  deferred: 'Deferred',
}

function matches(query, values) {
  const needle = query.trim().toLowerCase()
  if (!needle) return true
  return values.some((value) => String(value || '').toLowerCase().includes(needle))
}

function tagList(item) {
  return Array.isArray(item.tags) ? item.tags : []
}

function SourceList({ sources }) {
  if (!Array.isArray(sources) || sources.length === 0) return null
  return (
    <p className="sub">
      Sources:{' '}
      {sources.map((source, index) => (
        <span key={source}>
          {index > 0 ? ' · ' : ''}
          <code>{source}</code>
        </span>
      ))}
    </p>
  )
}

export default function Ideas() {
  const meta = routeMeta('/ideas')
  usePageMeta({ siteUrl: site.url, path: '/ideas', title: meta.title, description: meta.description })
  const [ideaQuery, setIdeaQuery] = useState('')
  const [ideaTrack, setIdeaTrack] = useState('all')
  const [negativeQuery, setNegativeQuery] = useState('')
  const [negativeVerdict, setNegativeVerdict] = useState('all')
  const [negativeTag, setNegativeTag] = useState('all')
  const [ideasData, setIdeasData] = useState({ hypotheses: [] })
  const [negativeData, setNegativeData] = useState({ results: [] })
  const [archiveStatus, setArchiveStatus] = useState('Loading committed archive...')

  useEffect(() => {
    let active = true
    async function loadArchive() {
      try {
        const [ideasResponse, negativeResponse] = await Promise.all([
          fetch(IDEAS_URL),
          fetch(NEGATIVES_URL),
        ])
        if (!ideasResponse.ok || !negativeResponse.ok) {
          throw new Error('local archive request failed')
        }
        const [ideasJson, negativeJson] = await Promise.all([
          ideasResponse.json(),
          negativeResponse.json(),
        ])
        if (!active) return
        setIdeasData(ideasJson && typeof ideasJson === 'object' ? ideasJson : { hypotheses: [] })
        setNegativeData(negativeJson && typeof negativeJson === 'object' ? negativeJson : { results: [] })
        setArchiveStatus('')
      } catch (error) {
        if (!active) return
        setArchiveStatus('The local archive JSON could not be loaded. Reload the page to try again.')
      }
    }
    loadArchive()
    return () => { active = false }
  }, [])

  const hypotheses = Array.isArray(ideasData.hypotheses) ? ideasData.hypotheses : []
  const results = Array.isArray(negativeData.results) ? negativeData.results : []
  const tracks = Array.from(new Set(hypotheses.map((item) => item.track))).sort()
  const verdicts = Array.from(new Set(results.map((item) => item.verdict))).sort()
  const tags = Array.from(new Set(results.flatMap((item) => tagList(item)))).sort()

  const visibleHypotheses = useMemo(
    () => hypotheses.filter((item) => {
      if (ideaTrack !== 'all' && item.track !== ideaTrack) return false
      return matches(ideaQuery, [
        item.id,
        item.title,
        item.track,
        item.lane_id,
        item.proposal_type,
        item.kernel,
        item.profile,
        item.dim,
        item.hypothesis,
        item.why,
        item.expected_tradeoff,
        ...item.sources,
      ])
    }),
    [hypotheses, ideaQuery, ideaTrack],
  )

  const visibleResults = useMemo(
    () => results.filter((item) => {
      if (negativeVerdict !== 'all' && item.verdict !== negativeVerdict) return false
      if (negativeTag !== 'all' && !tagList(item).includes(negativeTag)) return false
      return matches(negativeQuery, [
        item.id,
        item.title,
        item.verdict,
        item.hypothesis,
        item.summary,
        item.reason,
        ...tagList(item),
        ...item.sources,
      ])
    }),
    [results, negativeQuery, negativeVerdict, negativeTag],
  )

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Codec discovery archive</p>
          <h1>Starter hypotheses and the negative results behind them.</h1>
          <p className="lede">
            A working list of lane ideas to test on fixed profiles, next to codec and search
            experiments that were rejected, reverted, or deferred. Every entry cites committed
            evidence; none of these entries is a promotion vote or a default change.
          </p>
          <div className="chips">
            <span className="chip"><Link to="/lab">browser lab</Link></span>
            <span className="chip"><a href={`${site.docs.url}/codec-proposals`}>codec proposal guide</a></span>
            <span className="chip"><a href={`${site.docs.url}/algorithms`}>algorithm arena</a></span>
            <span className="chip"><a href="/data/codec_ideas.json">starter ideas JSON</a></span>
            <span className="chip"><a href="/data/codec_negative_results.json">negative results JSON</a></span>
          </div>
        </div>
      </section>

      <section className="section" id="hypotheses">
        <div className="wrap">
          <h2 className="section-title">Starter hypotheses</h2>
          <p className="sub">
            Each starter names a lane on a registered codec, a fixed profile, and one safe local
            command. Run it, keep the result, and record whether the hypothesis held. A result is
            not a lane until a maintainer reviews it.
          </p>
          {archiveStatus && <p className="sub" role="status">{archiveStatus}</p>}
          <div className="field-row">
            <div className="field">
              <label className="field__label" htmlFor="ideas-search">Search hypotheses</label>
              <input
                className="field__control"
                id="ideas-search"
                type="search"
                value={ideaQuery}
                placeholder="lane, kernel, profile, or term"
                onChange={(event) => setIdeaQuery(event.target.value)}
              />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="ideas-track">Track</label>
              <select
                className="field__control"
                id="ideas-track"
                value={ideaTrack}
                onChange={(event) => setIdeaTrack(event.target.value)}
              >
                <option value="all">All tracks</option>
                {tracks.map((track) => (
                  <option key={track} value={track}>{TRACK_LABELS[track] || track}</option>
                ))}
              </select>
            </div>
          </div>
          <p className="sub" aria-live="polite">
            Showing {visibleHypotheses.length} of {hypotheses.length} starter hypotheses.
          </p>
          {visibleHypotheses.length === 0 ? (
            <div className="card">
              <h3>No hypotheses match these filters</h3>
              <p>Clear the search or choose another track to see the starter list.</p>
            </div>
          ) : (
            <div className="grid">
              {visibleHypotheses.map((item) => (
                <article className="card" key={item.id}>
                  <div className="chips">
                    <span className="chip">{TRACK_LABELS[item.track] || item.track}</span>
                    <span className="chip">{item.status}</span>
                    <span className="chip">{item.kernel}</span>
                  </div>
                  <h3>{item.title}</h3>
                  <p><strong>Hypothesis:</strong> {item.hypothesis}</p>
                  <p><strong>Why:</strong> {item.why}</p>
                  <p><strong>Expected tradeoff:</strong> {item.expected_tradeoff}</p>
                  <p>
                    <strong>Lane:</strong> <code>{item.lane_id}</code>
                    {' '}· profile <code>{item.profile}</code> · {item.dim}D
                  </p>
                  <pre className="code">{item.next_command}</pre>
                  <SourceList sources={item.sources} />
                </article>
              ))}
            </div>
          )}
        </div>
      </section>

      <section className="section" id="negative-results">
        <div className="wrap">
          <h2 className="section-title">Negative results archive</h2>
          <p className="sub">
            Search the experiments that did not become defaults. A negative result here is a
            measured outcome, a reverted change, a deferred transform, or a named no-go with a
            committed source. Keep the reason with the result so the next attempt starts from it.
          </p>
          <div className="field-row">
            <div className="field">
              <label className="field__label" htmlFor="negative-search">Search negative results</label>
              <input
                className="field__control"
                id="negative-search"
                type="search"
                value={negativeQuery}
                placeholder="transform, shard, fit, verdict, or term"
                onChange={(event) => setNegativeQuery(event.target.value)}
              />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="negative-verdict">Verdict</label>
              <select
                className="field__control"
                id="negative-verdict"
                value={negativeVerdict}
                onChange={(event) => setNegativeVerdict(event.target.value)}
              >
                <option value="all">All verdicts</option>
                {verdicts.map((verdict) => (
                  <option key={verdict} value={verdict}>{VERDICT_LABELS[verdict] || verdict}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="negative-tag">Tag</label>
              <select
                className="field__control"
                id="negative-tag"
                value={negativeTag}
                onChange={(event) => setNegativeTag(event.target.value)}
              >
                <option value="all">All tags</option>
                {tags.map((tag) => (
                  <option key={tag} value={tag}>{tag}</option>
                ))}
              </select>
            </div>
          </div>
          <p className="sub" aria-live="polite">
            Showing {visibleResults.length} of {results.length} archived results.
          </p>
          {visibleResults.length === 0 ? (
            <div className="card">
              <h3>No negative results match these filters</h3>
              <p>Clear the search or choose another verdict or tag to see the archive.</p>
            </div>
          ) : (
            <div className="grid">
              {visibleResults.map((item) => (
                <article className="card" key={item.id}>
                  <div className="chips">
                    <span className="chip">{VERDICT_LABELS[item.verdict] || item.verdict}</span>
                    {tagList(item).map((tag) => (
                      <span className="chip" key={tag}>{tag}</span>
                    ))}
                  </div>
                  <h3>{item.title}</h3>
                  <p><strong>Hypothesis:</strong> {item.hypothesis}</p>
                  <p><strong>What happened:</strong> {item.summary}</p>
                  <p><strong>Decision:</strong> {item.reason}</p>
                  {item.date && <p className="sub">Recorded {item.date}</p>}
                  <p className="sub">
                    Evidence:{' '}
                    {item.evidence.map((entry, index) => (
                      <span key={entry}>
                        {index > 0 ? ' · ' : ''}
                        <code>{entry}</code>
                      </span>
                    ))}
                  </p>
                  <SourceList sources={item.sources} />
                </article>
              ))}
            </div>
          )}
          <p className="sub">
            This page loads the committed JSON from this site and filters in this tab. It does
            not contact another site, upload data, or send an automatic report.
          </p>
        </div>
      </section>
    </>
  )
}
