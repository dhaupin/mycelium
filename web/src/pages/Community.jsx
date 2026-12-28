import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import {
  ABSTAIN,
  KEEP,
  NOMINATION_CONFIRMATIONS,
  PROMOTE,
  ROLE_ORDER,
  STAGES,
  flowSteps,
  heroStageText,
  snapshotBindingNote,
  snapshotStage,
  validateBallot,
  validateNomination,
} from './communityFlow.js'

const POINTER = '/data/community/community.manifest.json'
const READER = '/js/community-reader.mjs'
const NOMINATION_TEMPLATE = `${site.repo}/blob/main/.github/ISSUE_TEMPLATE/lane_vote_nomination.md`
const CODEC_PROPOSAL_LINK = `${site.repo}/issues/new?template=codec_proposal.md`

const DEFAULT_OPTIONS = [
  { id: KEEP, label: 'keep', effect: 'Keep 6+5 as the default.' },
  {
    id: PROMOTE,
    label: 'promote',
    effect: 'Promote 7+5 for new collections; existing collections are not rewritten.',
  },
  { id: ABSTAIN, label: 'abstain', effect: 'Recorded, but not counted toward quorum or the majority.' },
]

function recordList(records, type) {
  return records.filter((record) => record.type === type).map((record) => record.data || {})
}

function detailFor(record) {
  const data = record.data || {}
  if (record.type === 'evidence') return data.path || ''
  if (record.type === 'role') return data.mandate || ''
  if (record.type === 'submission') return data.spec_hash ? `spec ${String(data.spec_hash).slice(0, 12)}...` : ''
  if (record.type === 'signoff') return data.state || ''
  if (record.type === 'roster') return `${data.role || ''} · ${data.coi?.detail || 'COI not recorded'}`
  if (record.type === 'vote') return `${data.choice || ''} · ${data.confidence ?? ''}`
  return record.synthetic ? 'synthetic; no authority' : ''
}

function ConfirmBoxes({ confirm, onChange }) {
  return (
    <fieldset className="field">
      <legend>Confirmation</legend>
      <div className="community-checks">
        {NOMINATION_CONFIRMATIONS.map((item) => (
          <label className="field__check" key={item.key}>
            <input
              className="field__check-input"
              type="checkbox"
              checked={Boolean(confirm[item.key])}
              onChange={(event) => onChange(item.key, event.target.checked)}
            />
            {item.label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export default function Community() {
  const meta = routeMeta('/community')
  usePageMeta({ siteUrl: site.url, path: '/community', title: meta.title, description: meta.description })
  const [state, setState] = useState({ phase: 'loading' })
  const [nomination, setNomination] = useState({
    handle: '',
    role: '',
    experience: '',
    why: '',
    coi: '',
    confirm: {},
  })
  const [ballot, setBallot] = useState({
    voterId: '',
    choice: '',
    confidence: '0.8',
    reason: '',
    coiDeclared: false,
    coiDetail: '',
    relationships: '',
    recusal: false,
    blocking: false,
    objection: '',
  })
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    let cancelled = false
    const readerUrl = new URL(READER, window.location.origin).href
    import(/* @vite-ignore */ readerUrl)
      .then(({ loadCommunitySnapshot }) => loadCommunitySnapshot(POINTER))
      .then((result) => {
        if (cancelled) return
        setState({
          phase: 'ready',
          records: result.records.map((record) => record.payload),
          sha256: result.sha256,
          bytes: result.bytes,
          visibility: result.lane_visibility,
        })
      })
      .catch((error) => {
        if (!cancelled) setState({ phase: 'error', code: error.code || 'error', message: error.message || String(error) })
      })
    return () => { cancelled = true }
  }, [])

  const ready = state.phase === 'ready'
  const records = ready ? state.records : []
  const store = (records.find((record) => record.type === 'store') || { data: {} }).data || {}
  const roles = recordList(records, 'role')
  const roster = recordList(records, 'roster')
  const votes = recordList(records, 'vote')
  const proposal = (records.find((record) => record.type === 'proposal') || {}).data || {}
  const ballotDef = (records.find((record) => record.type === 'ballot') || {}).data || {}
  const tally = (records.find((record) => record.type === 'tally') || {}).data || {}
  const quorum = (records.find((record) => record.type === 'quorum') || {}).data || {}
  const decision = store.decision || {}
  const collection = store.collection || {}
  const rosterOpen = collection.roster_open === true
  const ballotsOpen = collection.ballots_open === true
  const tallyPublished = tally.state === 'published'
  const rolesById = Object.fromEntries(roles.map((role) => [role.id, role]))
  const rosterByRole = Object.fromEntries(roster.map((entry) => [entry.role, entry]))
  const openRoles = ROLE_ORDER.filter((roleId) => !rosterByRole[roleId])
  const options = Array.isArray(ballotDef.options) && ballotDef.options.length ? ballotDef.options : DEFAULT_OPTIONS
  const optionLabels = Object.fromEntries(options.map((option) => [option.id, option.label]))
  const votesByRole = tally.by_role || {}
  const tallyCounts = tally.counts || { keep: 0, promote: 0, abstain: 0 }
  const stage = ready
    ? snapshotStage({ store, collection, tally, decision })
    : state.phase === 'error' ? STAGES.error : STAGES.loading
  const stageText = heroStageText(stage, { store, roster, votes, tally, decision })
  const bindingText = snapshotBindingNote({ stage, store, decision, tally })
  const nominating = stage === STAGES.roster
  const nominationResult = validateNomination(nomination, site.repo)
  const ballotResult = validateBallot(ballot, roster, site.repo)

  const setNom = (field, value) => setNomination((previous) => ({ ...previous, [field]: value }))
  const setConfirm = (key, value) => setNomination((previous) => ({
    ...previous,
    confirm: { ...previous.confirm, [key]: value },
  }))
  const setBallotField = (field, value) => setBallot((previous) => ({ ...previous, [field]: value }))
  const copyBallot = async () => {
    if (!ballotResult.ok) return
    try {
      await navigator.clipboard.writeText(ballotResult.text)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  const steps = ready ? flowSteps({ stage, roster, votes, tally }) : []

  const rosterStatusText = {
    [STAGES.roster]: 'Roster collection is open. Nominations are public, and a maintainer confirms each seat before adding it.',
    [STAGES.rosterFull]: 'All four seats are confirmed. The roster is fixed when the maintainer opens the ballot.',
    [STAGES.ballot]: 'Roster is fixed. Ballots are open until the maintainer publishes the tally.',
    [STAGES.tally]: 'Ballots are closed. The tally is published below.',
    [STAGES.decided]: 'Roster collection is closed for now.',
    [STAGES.closed]: 'Roster collection is closed for now.',
    [STAGES.inconsistent]: 'The snapshot stage is inconsistent. No ballot or tally is treated as current.',
  }[stage] || 'Roster collection is closed for now.'

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Community, on MyceliumDB</p>
          <h1>The store is the source of truth.</h1>
          <p className="lede">
            This page reads a read-only MYCS3 snapshot generated from a local MyceliumDB store.{' '}
            {stageText}{' '}
            No voters, aliases, or votes are invented here.
          </p>
          <div className="chips">
            <span className="chip"><a href={`${site.repo}/issues/new?template=lane_vote_nomination.md`}>{rosterOpen ? 'seat nominations' : 'future seat nominations'}</a></span>
            <span className="chip"><a href={NOMINATION_TEMPLATE}>nomination template</a></span>
            <span className="chip"><a href={POINTER}>community.mycs pointer</a></span>
            <span className="chip"><a href="/data/community/community_receipt.json">receipt</a></span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Snapshot state</h2>
          {state.phase === 'loading' && <p className="sub">Loading snapshot...</p>}
          {state.phase === 'error' && (
            <div className="card">
              <h3>Failed closed: {state.code}</h3>
              <p>{state.message}</p>
              <p className="sub">
                A stale pointer, tampered byte, or unknown schema fails closed. The generator
                rejects a non-public lane before publishing. The page shows no records rather than guessing.
              </p>
            </div>
          )}
          {ready && (
            <>
              <p className="sub">
                Verified {state.sha256.slice(0, 16)}... · {state.visibility}
              </p>
              <div className="grid">
                <article className="card"><h3>{state.records.length}</h3><p>records</p></article>
                <article className="card"><h3>{store.status || 'unknown'}</h3><p>status</p></article>
                <article className="card"><h3>{roster.length} / 4</h3><p>seats confirmed</p></article>
                <article className="card"><h3>{ballotsOpen ? 'open' : 'closed'}</h3><p>ballots</p></article>
                <article className="card"><h3>{rosterOpen ? 'open' : 'closed'}</h3><p>roster collection</p></article>
                <article className="card"><h3>{store.binding === true ? 'true' : store.binding === false ? 'false' : 'unknown'}</h3><p>binding</p></article>
                <article className="card"><h3>{decision.authority || 'none'}</h3><p>authority</p></article>
                <article className="card"><h3>{decision.result || 'none'}</h3><p>decision</p></article>
                <article className="card"><h3>{state.bytes}</h3><p>snapshot bytes</p></article>
              </div>
              <p className="sub">{bindingText}</p>
              <div className="community-steps" aria-label="Community flow steps">
                {steps.map((step) => (
                  <article className={`community-step is-${step.state}`} key={step.title}>
                    <h3>{step.title}</h3>
                    <p>{step.detail}</p>
                  </article>
                ))}
              </div>
            </>
          )}
        </div>
      </section>

      {ready && (
        <>
          <section className="section" id="roster">
            <div className="wrap">
              <h2 className="section-title">Roster</h2>
              <p className="sub">
                {rosterStatusText} One real person holds one seat; one person holds at most one seat.
                An empty seat or an empty roster cannot meet quorum.
              </p>
              <div className="grid">
                {ROLE_ORDER.map((roleId) => {
                  const role = rolesById[roleId] || { id: roleId, label: roleId.replace(/-/g, ' ') }
                  const entry = rosterByRole[roleId]
                  return (
                    <article className={`card seat-card${entry ? ' is-filled' : ''}`} key={roleId}>
                      <p className="eyebrow">{entry ? 'seat confirmed' : rosterOpen ? 'seat open' : 'seat empty'}</p>
                      <h3>{role.label || roleId}</h3>
                      <p>{role.question || role.mandate || 'Role details come from the packet.'}</p>
                      <p className="sub">{role.mandate || ''}</p>
                      {entry ? (
                        <div className="seat-entry">
                          <p>
                            <a href={`https://github.com/${entry.voter_id}`} rel="noreferrer">@{entry.voter_id}</a>
                          </p>
                          <p className="sub">
                            COI: {entry.coi?.detail || 'none'}
                            {entry.coi?.recusal ? ' · recused' : ''}
                          </p>
                        </div>
                      ) : (
                        <p className="sub">No confirmed nominee yet.</p>
                      )}
                    </article>
                  )
                })}
              </div>

              {rosterOpen && openRoles.length > 0 && (
                <div className="card community-form-card">
                  <h3>Nominate a real person</h3>
                  <p className="sub">
                    Fill this in to open a public GitHub nomination issue. A maintainer checks that
                    the handle is a real person, the role is declared, and the seat is free, then
                    records the seat with <code>python -m experiments.lane_vote_collect roster-add</code>.
                    A nomination is not a ballot.
                  </p>
                  <div className="form-grid form-grid--two">
                    <div className="field">
                      <label className="field__label" htmlFor="nominee-handle">Public GitHub handle</label>
                      <input
                        className="field__control"
                        id="nominee-handle"
                        value={nomination.handle}
                        placeholder="octocat"
                        autoComplete="off"
                        maxLength={39}
                        onChange={(event) => setNom('handle', event.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field__label" htmlFor="nominee-role">Seat</label>
                      <select
                        className="field__control"
                        id="nominee-role"
                        value={nomination.role}
                        onChange={(event) => setNom('role', event.target.value)}
                      >
                        <option value="">Choose an open seat</option>
                        {openRoles.map((roleId) => (
                          <option value={roleId} key={roleId}>
                            {rolesById[roleId]?.label || roleId.replace(/-/g, ' ')}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="nominee-experience">Relevant experience</label>
                    <textarea
                      className="field__control"
                      id="nominee-experience"
                      rows={3}
                      maxLength={2000}
                      value={nomination.experience}
                      placeholder="How you use or review this lane."
                      onChange={(event) => setNom('experience', event.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="nominee-why">Why this seat</label>
                    <textarea
                      className="field__control"
                      id="nominee-why"
                      rows={2}
                      maxLength={1000}
                      value={nomination.why}
                      placeholder="Why your role fits this seat."
                      onChange={(event) => setNom('why', event.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="nominee-coi">Conflict of interest</label>
                    <textarea
                      className="field__control"
                      id="nominee-coi"
                      rows={2}
                      maxLength={1000}
                      value={nomination.coi}
                      placeholder="Write none, or list employment, grant, authorship, financial, or close relationships."
                      onChange={(event) => setNom('coi', event.target.value)}
                    />
                  </div>
                  <ConfirmBoxes confirm={nomination.confirm} onChange={setConfirm} />
                  {!nominationResult.ok && (
                    <ul className="community-errors" aria-live="polite">
                      {nominationResult.errors.slice(0, 3).map((error) => <li key={error}>{error}</li>)}
                    </ul>
                  )}
                  <div className="community-actions">
                    {nominationResult.ok ? (
                      <a
                        className="btn btn-primary"
                        href={nominationResult.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open nomination issue on GitHub
                      </a>
                    ) : (
                      <button className="btn btn-primary" type="button" disabled>
                        Open nomination issue on GitHub
                      </button>
                    )}
                    <a className="btn btn-ghost" href={`${site.repo}/issues/new?template=lane_vote_nomination.md`} target="_blank" rel="noreferrer">
                      Open a nomination
                    </a>
                  </div>
                  {nominationResult.ok && (
                    <details>
                      <summary>Issue preview</summary>
                      <pre className="code">{nominationResult.body}</pre>
                    </details>
                  )}
                </div>
              )}

              {rosterOpen && openRoles.length === 0 && (
                <div className="card">
                  <h3>All four seats are filled</h3>
                  <p className="sub">
                    The maintainer can now fix the roster and open the ballot with{' '}
                    <code>python -m experiments.lane_vote_collect open</code>. Late nominations do not
                    count once ballots open.
                  </p>
                </div>
              )}
            </div>
          </section>

          <section className="section" id="ballot">
            <div className="wrap">
              <h2 className="section-title">Ballot</h2>
              <p className="sub">
                Proposal: <code>{proposal.from || '?'}</code> → <code>{proposal.to || '?'}</code>.{' '}
                {proposal.scope || ''}
              </p>
              <p className="sub">
                Each seat answers its role question. A simple majority of non-abstaining ballots
                decides; a tie keeps the status quo. Quorum needs 75% of the fixed roster casting a
                non-abstaining ballot, with at least one non-abstaining ballot in every role.
              </p>
              <div className="grid">
                {options.map((option) => (
                  <article className="card" key={option.id}>
                    <h3>{option.label || option.id}</h3>
                    <p>{option.effect || ''}</p>
                    <p className="sub"><code>{option.id}</code></p>
                  </article>
                ))}
              </div>

              {ballotsOpen && roster.length > 0 && (
                <div className="card community-form-card">
                  <h3>Cast a ballot</h3>
                  <p className="sub">
                    Fill this in to open a public GitHub ballot issue with the exact ballot object.
                    A maintainer checks the handle, role, declaration, and that the ballot is your
                    own, then records it with{' '}
                    <code>python -m experiments.lane_vote_collect ballot-add</code>. Do not edit the
                    snapshot directly.
                  </p>
                  <div className="form-grid form-grid--two">
                    <div className="field">
                      <label className="field__label" htmlFor="ballot-voter">Voter on the fixed roster</label>
                      <select
                        className="field__control"
                        id="ballot-voter"
                        value={ballot.voterId}
                        onChange={(event) => {
                          const voterId = event.target.value
                          const entry = roster.find((item) => item.voter_id === voterId)
                          const recused = entry?.coi?.recusal === true
                          setBallot((previous) => ({
                            ...previous,
                            voterId,
                            ...(recused ? { recusal: true, choice: ABSTAIN } : {}),
                          }))
                        }}
                      >
                        <option value="">Choose a confirmed voter</option>
                        {roster.map((entry) => (
                          <option value={entry.voter_id} key={entry.voter_id}>
                            @{entry.voter_id} · {rolesById[entry.role]?.label || entry.role}
                            {entry.coi?.recusal ? ' · recused' : ''}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label className="field__label" htmlFor="ballot-confidence">Confidence (0 to 1)</label>
                      <input
                        className="field__control"
                        id="ballot-confidence"
                        type="number"
                        min="0"
                        max="1"
                        step="0.05"
                        value={ballot.confidence}
                        onChange={(event) => setBallotField('confidence', event.target.value)}
                      />
                    </div>
                  </div>

                  <fieldset className="field">
                    <legend>Choice</legend>
                    <div className="community-checks">
                      {options.map((option) => {
                        const locked = ballot.recusal && option.id !== ABSTAIN
                        return (
                          <label className="field__check" key={option.id}>
                            <input
                              className="field__check-input"
                              type="radio"
                              name="community-ballot-choice"
                              value={option.id}
                              checked={ballot.choice === option.id}
                              disabled={locked}
                              onChange={() => setBallotField('choice', option.id)}
                            />
                            {option.label || option.id}
                          </label>
                        )
                      })}
                    </div>
                  </fieldset>

                  <div className="field">
                    <label className="field__label" htmlFor="ballot-reason">Reason</label>
                    <textarea
                      className="field__control"
                      id="ballot-reason"
                      rows={3}
                      maxLength={2000}
                      value={ballot.reason}
                      placeholder="Answer the role question in one or two sentences."
                      onChange={(event) => setBallotField('reason', event.target.value)}
                    />
                  </div>

                  <label className="field__check">
                    <input
                      className="field__check-input"
                      type="checkbox"
                      checked={ballot.coiDeclared}
                      onChange={(event) => setBallotField('coiDeclared', event.target.checked)}
                    />
                    I declare my conflict of interest before voting.
                  </label>
                  <div className="form-grid form-grid--two">
                    <div className="field">
                      <label className="field__label" htmlFor="ballot-coi">Conflict-of-interest detail</label>
                      <input
                        className="field__control"
                        id="ballot-coi"
                        maxLength={1000}
                        value={ballot.coiDetail}
                        placeholder="none or the specific relationship"
                        onChange={(event) => setBallotField('coiDetail', event.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field__label" htmlFor="ballot-relationships">Relationships (optional)</label>
                      <input
                        className="field__control"
                        id="ballot-relationships"
                        maxLength={1000}
                        value={ballot.relationships}
                        placeholder="comma separated"
                        onChange={(event) => setBallotField('relationships', event.target.value)}
                      />
                    </div>
                  </div>
                  <label className="field__check">
                    <input
                      className="field__check-input"
                      type="checkbox"
                      checked={ballot.recusal}
                      onChange={(event) => {
                        const checked = event.target.checked
                        setBallot((previous) => ({
                          ...previous,
                          recusal: checked,
                          choice: checked ? ABSTAIN : previous.choice,
                        }))
                      }}
                    />
                    I authored the candidate lane or evidence, so I recuse (forces abstain).
                  </label>
                  <label className="field__check">
                    <input
                      className="field__check-input"
                      type="checkbox"
                      checked={ballot.blocking}
                      onChange={(event) => setBallotField('blocking', event.target.checked)}
                    />
                    I file a blocking objection.
                  </label>
                  {ballot.blocking && (
                    <div className="field">
                      <label className="field__label" htmlFor="ballot-objection">Blocking objection</label>
                      <textarea
                        className="field__control"
                        id="ballot-objection"
                        rows={2}
                        maxLength={2000}
                        value={ballot.objection}
                        onChange={(event) => setBallotField('objection', event.target.value)}
                      />
                    </div>
                  )}

                  {!ballotResult.ok && (
                    <ul className="community-errors" aria-live="polite">
                      {ballotResult.errors.slice(0, 3).map((error) => <li key={error}>{error}</li>)}
                    </ul>
                  )}
                  <div className="community-actions">
                    {ballotResult.ok ? (
                      <a
                        className="btn btn-primary"
                        href={ballotResult.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open ballot issue on GitHub
                      </a>
                    ) : (
                      <button className="btn btn-primary" type="button" disabled>
                        Open ballot issue on GitHub
                      </button>
                    )}
                    <button className="btn btn-ghost" type="button" onClick={copyBallot} disabled={!ballotResult.ok}>
                      {copied ? 'Copied ballot JSON' : 'Copy ballot JSON'}
                    </button>
                  </div>
                  {ballotResult.ok && (
                    <details>
                      <summary>Ballot preview</summary>
                      <pre className="code">{ballotResult.text}</pre>
                    </details>
                  )}
                </div>
              )}

              {!ballotsOpen && !tallyPublished && (
                <div className="card community-locked">
                  <h3>Ballot is locked</h3>
                  <p className="sub">
                    {roster.length < 4
                      ? `${roster.length} of 4 seats are confirmed. Ballots open only after four real people fill the four seats.`
                      : 'All four seats are filled. The maintainer must fix the roster and open the ballot.'}{' '}
                    No ballots are accepted before the roster is fixed.
                  </p>
                </div>
              )}
            </div>
          </section>

          <section className="section" id="votes">
            <div className="wrap">
              <h2 className="section-title">Votes and tally</h2>
              <p className="sub">
                {votes.length
                  ? `${votes.length} ballot${votes.length === 1 ? '' : 's'} recorded in the snapshot.`
                  : 'No ballots are recorded yet.'}{' '}
                {tallyPublished
                  ? `Tally published: ${tally.result || 'recorded'}${tally.quorum_met ? ', quorum met' : ', quorum not met'}.`
                  : 'The tally is not published yet.'}
              </p>

              {votes.length > 0 && (
                <div className="table-wrap">
                  <table className="attacks">
                    <thead>
                      <tr><th>voter</th><th>role</th><th>choice</th><th>confidence</th><th>reason</th><th>COI</th><th>objection</th></tr>
                    </thead>
                    <tbody>
                      {votes.map((vote) => (
                        <tr key={vote.voter_id}>
                          <td className="mod">@{vote.voter_id}</td>
                          <td>{vote.role}</td>
                          <td>{optionLabels[vote.choice] || vote.choice}</td>
                          <td>{vote.confidence}</td>
                          <td>{vote.reason}</td>
                          <td>{vote.coi?.recusal ? 'recused' : 'declared'}: {vote.coi?.detail || 'none'}</td>
                          <td>{vote.blocking_objection ? vote.objection : 'none'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="grid">
                <article className="card"><h3>{tallyCounts.keep ?? 0}</h3><p>keep</p></article>
                <article className="card"><h3>{tallyCounts.promote ?? 0}</h3><p>promote</p></article>
                <article className="card"><h3>{tallyCounts.abstain ?? 0}</h3><p>abstain</p></article>
                <article className="card"><h3>{tallyPublished ? (tally.quorum_met ? 'met' : 'not met') : 'pending'}</h3><p>quorum</p></article>
                <article className="card"><h3>{tallyPublished ? (tally.result || 'recorded') : 'not published'}</h3><p>tally result</p></article>
              </div>

              {tallyPublished && (
                <div className="table-wrap">
                  <table className="attacks">
                    <thead>
                      <tr><th>role</th><th>keep</th><th>promote</th><th>abstain</th></tr>
                    </thead>
                    <tbody>
                      {ROLE_ORDER.map((roleId) => (
                        <tr key={roleId}>
                          <td className="mod">{roleId}</td>
                          <td>{votesByRole[roleId]?.keep ?? 0}</td>
                          <td>{votesByRole[roleId]?.promote ?? 0}</td>
                          <td>{votesByRole[roleId]?.abstain ?? 0}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {!tallyPublished && quorum.rule && (
                <p className="sub">Quorum rule: {quorum.rule}</p>
              )}
              {tallyPublished && (
                <p className="sub">
                  A published tally is not a release. The default stays 6+5 until the required
                  sign-offs and a release update the default artifacts.
                </p>
              )}
            </div>
          </section>

          <section className="section">
            <div className="wrap">
              <h2 className="section-title">Records</h2>
              <div className="table-wrap">
                <table className="attacks">
                  <thead><tr><th>type</th><th>id</th><th>status</th><th>source</th><th>note</th></tr></thead>
                  <tbody>
                    {state.records.map((record) => (
                      <tr key={`${record.type}/${record.id}`}>
                        <td className="mod">{record.type}</td>
                        <td>{record.id}</td>
                        <td>{record.status}</td>
                        <td>{record.source}</td>
                        <td>{detailFor(record)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <details>
                <summary>Raw snapshot records</summary>
                <pre className="code">{JSON.stringify(state.records, null, 2)}</pre>
              </details>
            </div>
          </section>
        </>
      )}

          <section className="section" id="submit">
            <div className="wrap">
              <h2 className="section-title">Submit a codec or a lane</h2>
              <p className="sub">
                Ideas arrive as data, not code. A result for a registered codec goes through the
                fixed-corpus lane worker and <code>lane_submit</code>. A new codec or kernel
                starts as a data-only proposal issue. A maintainer reviews it, adds in-process
                code with tests and Python/Node parity, and registers it as an opt-in pilot. Only
                the evidence and recorded decision path on this page can change the default.
              </p>
              <div className="grid">
                <article className="card">
                  <h3>Measure a lane</h3>
                  <p>Run the lane worker on the fixed corpus, validate the result JSON, and open a lane result issue or compare it on the leaderboard.</p>
                  <Link className="btn btn-ghost" to="/lanes">Open the lane leaderboard</Link>
                </article>
                <article className="card">
                  <h3>Propose a codec</h3>
                  <p>Describe the family, parameters, byte formula, and failure modes in the proposal issue.</p>
                  <a className="btn btn-ghost" href={CODEC_PROPOSAL_LINK} target="_blank" rel="noreferrer">Open a codec proposal issue</a>
                </article>
              </div>
              <p className="sub">
                Start here: <a href={`${site.docs.url}/codec-proposals`}>find and submit a codec or lane</a>.{' '}
                Rules: <a href={`${site.docs.url}/algorithms`}>docs/ALGORITHMS.md</a> and{' '}
                <a href={`${site.docs.url}/codecs#submit-a-codec`}>docs/CODECS.md</a>. Issues:{' '}
                <a href={`${site.repo}/issues/new?template=lane_result.md`}>lane result</a> and{' '}
                <a href={CODEC_PROPOSAL_LINK}>codec proposal</a>. A proposal is
                not a lane, and an issue is not a recorded decision.
              </p>
            </div>
          </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>Reproduce</h2>
          <pre className="code">{`python -m experiments.community_store
python -m experiments.lane_vote_collect status
npm run build
python -m pytest -q tests/test_community_store.py tests/test_community_web.py`}</pre>
          <p className="sub">
            The snapshot is built from the lane vote packet, the lane submission, the evidence gate,
            and the Node conformance receipt. It is public and read-only. The edge stays a
            bounded validation surface, not a database runtime.
          </p>
        </div>
      </section>
    </>
  )
}
