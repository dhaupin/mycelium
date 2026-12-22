/*
 * Pure helpers for the community roster and ballot flow.
 *
 * The page has no backend. A real submission opens a prefilled GitHub issue
 * for review; a maintainer records accepted entries with lane_vote_collect.
 */

export const ROLE_ORDER = [
  'hobbyist',
  'edge-maintainer',
  'release-maintainer',
  'accuracy-reviewer',
]

export const KEEP = 'keep-e8.v1.d64.b8.q6.r5'
export const PROMOTE = 'promote-e8.v1.d64.b8.q7.r5'
export const ABSTAIN = 'abstain'
export const MAX_URL_LENGTH = 8000

export const STAGES = {
  loading: 'loading',
  error: 'error',
  inconsistent: 'inconsistent',
  roster: 'roster',
  rosterFull: 'roster-full',
  ballot: 'ballot',
  tally: 'tally',
  decided: 'decided',
  closed: 'closed',
}

export const HANDLE_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/
const CONFIDENCE_RE = /^(?:0(?:\.\d*)?|1(?:\.0*)?|\.\d+)$/

export function cleanHandle(value) {
  return String(value || '').trim().replace(/^@+/, '')
}

export function isPublicHandle(value) {
  return HANDLE_RE.test(cleanHandle(value))
}

export function snapshotStage({ store = {}, collection = {}, tally = {}, decision = {} } = {}) {
  const status = store.status
  const ballotsOpen = collection.ballots_open === true
  const rosterOpen = collection.roster_open === true
  const tallyPublished = tally.state === 'published'
  if (status === 'open' && !ballotsOpen) return STAGES.inconsistent
  if (ballotsOpen && status !== 'open') return STAGES.inconsistent
  if (ballotsOpen && rosterOpen) return STAGES.inconsistent
  if (tallyPublished && status !== 'closed' && status !== 'decided') return STAGES.inconsistent
  if (status === 'closed' && !tallyPublished) return STAGES.inconsistent
  if (status === 'decided' && tallyPublished) {
    return decision.community_vote === true ? STAGES.decided : STAGES.inconsistent
  }
  if (tallyPublished) return STAGES.tally
  if (ballotsOpen) return STAGES.ballot
  if (rosterOpen) {
    if (status !== 'decided' && status !== 'awaiting-votes') return STAGES.inconsistent
    return store.roster_status === 'filled' ? STAGES.rosterFull : STAGES.roster
  }
  if (status === 'decided' || decision.authority || decision.result) return STAGES.decided
  if (status === 'awaiting-votes' || status === 'cancelled' || status === 'closed') return STAGES.closed
  return STAGES.error
}

function decisionResultLabel(result) {
  if (result === KEEP || result === 'keep') return 'keep 6+5'
  if (result === PROMOTE || result === 'promote') return 'promote 7+5'
  return result || 'a decision'
}

function decisionSentence(decision) {
  if (!decision || (!decision.authority && !decision.result)) return ''
  if (decision.community_vote === true) {
    return `The recorded community vote decided to ${decisionResultLabel(decision.result)}.`
  }
  if (decision.authority === 'maintainer') {
    const when = decision.decided_at ? ` on ${decision.decided_at}` : ''
    return `The maintainer recorded a decision to ${decisionResultLabel(decision.result)}${when}; that decision is not a community vote.`
  }
  return `A recorded ${decision.authority || 'snapshot'} decision is ${decisionResultLabel(decision.result)}; it is not a community vote.`
}

export function heroStageText(stage, { roster = [], votes = [], tally = {}, decision = {} } = {}) {
  const decided = decisionSentence(decision)
  const earlier = decision.authority === 'maintainer' && decision.community_vote !== true
    ? ' The earlier maintainer decision stays as history.'
    : ''
  const ballots = `${votes.length} ballot${votes.length === 1 ? '' : 's'} recorded.`
  const quorum = tally.quorum_met ? ' with quorum met' : ', quorum not met'
  if (stage === STAGES.roster) {
    return [decided, 'Roster collection is open for a future four-seat community vote.'].filter(Boolean).join(' ')
  }
  if (stage === STAGES.rosterFull) {
    return [decided, 'All four seats are confirmed. The roster is fixed when the maintainer opens the ballot.'].filter(Boolean).join(' ')
  }
  if (stage === STAGES.ballot) {
    return `The roster is fixed with ${roster.length} confirmed seats. Ballots are open until the maintainer publishes the tally.${earlier}`
  }
  if (stage === STAGES.tally) {
    return `Ballots are closed. ${ballots} The tally is published: ${tally.result || 'recorded'}${quorum}.`
  }
  if (stage === STAGES.decided) {
    return [decided || 'A decision is recorded.', 'No community ballot is open.'].filter(Boolean).join(' ')
  }
  if (stage === STAGES.closed) {
    return 'Roster collection and ballots are closed for now.'
  }
  if (stage === STAGES.inconsistent) {
    return 'The snapshot stage is inconsistent, so no ballot or tally is treated as current.'
  }
  if (stage === STAGES.error) {
    return 'The snapshot failed closed, so the current stage is unknown.'
  }
  return 'The current snapshot stage is loading.'
}

export function snapshotBindingNote({ stage, store = {}, decision = {}, tally = {} } = {}) {
  const confirmed = 'The roster and ballots below come only from confirmed records.'
  if (stage === STAGES.inconsistent) {
    return `Binding is not treated as current because the snapshot stage is inconsistent. ${confirmed}`
  }
  if (store.binding === true) {
    if (decision.community_vote === true) {
      return `Binding is true for the recorded community vote: ${decisionResultLabel(decision.result)}. ${confirmed}`
    }
    if (decision.authority === 'maintainer') {
      return `Binding is true for the recorded maintainer decision; the community vote is false. ${confirmed}`
    }
    return `Binding is true for the recorded ${decision.authority || 'snapshot'} decision. ${confirmed}`
  }
  if (store.binding === false) {
    if (stage === STAGES.ballot) {
      return `Binding is false while ballots are open. The community tally stays advisory until both sign-offs and a release. ${confirmed}`
    }
    if (stage === STAGES.tally) {
      const result = tally.result ? ` (${tally.result})` : ''
      return `Binding is false for the published tally. A community tally is advisory until both sign-offs and a release${result}. ${confirmed}`
    }
    if (stage === STAGES.roster || stage === STAGES.rosterFull) {
      return `Binding is false for the open roster round; no community vote is binding yet. ${confirmed}`
    }
    return `Binding is false for this snapshot stage. ${confirmed}`
  }
  return `Binding is not recorded in this snapshot. ${confirmed}`
}

export function flowSteps({ stage, roster = [], votes = [], tally = {} } = {}) {
  const seats = roster.length
  const ballots = `${votes.length} ballot${votes.length === 1 ? '' : 's'} recorded.`
  if (stage === STAGES.inconsistent) {
    return [
      { title: '1. Nominate', state: 'next', detail: 'The snapshot stage is inconsistent.' },
      { title: '2. Fix roster', state: 'next', detail: 'The snapshot stage is inconsistent.' },
      { title: '3. Cast ballots', state: 'next', detail: 'The snapshot stage is inconsistent.' },
      { title: '4. Publish tally', state: 'next', detail: 'The snapshot stage is inconsistent.' },
    ]
  }
  const inRoster = stage === STAGES.roster
  const fullRoster = stage === STAGES.rosterFull
  const inBallot = stage === STAGES.ballot
  const inTally = stage === STAGES.tally
  const fixed = inBallot || inTally
  const nominated = seats > 0 || fullRoster || fixed
  const step1 = inRoster
    ? { state: 'current', detail: `${seats} of 4 seats confirmed. Nominations are open.` }
    : nominated
      ? { state: 'done', detail: `${seats} of 4 seats confirmed. Nominations are closed for this round.` }
      : { state: 'next', detail: 'No seats are confirmed. Nominations are closed for this round.' }
  const step2 = fixed
    ? { state: 'done', detail: `The roster is fixed with ${seats} seats.` }
    : fullRoster
      ? { state: 'current', detail: '4 of 4 seats filled. The maintainer opens the ballot to freeze the roster.' }
      : { state: 'next', detail: `${seats} of 4 seats filled. The roster freezes when ballots open.` }
  const step3 = inTally
    ? { state: 'done', detail: `${ballots} Ballots are closed.` }
    : inBallot
      ? { state: 'current', detail: `${ballots} Ballots are open.` }
      : { state: 'next', detail: `${ballots} Ballots are closed.` }
  const step4 = inTally
    ? { state: 'done', detail: `Result: ${tally.result || 'recorded'}.` }
    : inBallot
      ? { state: 'next', detail: 'The maintainer publishes the tally after ballots close.' }
      : { state: 'next', detail: 'No ballot is open, so no tally is pending.' }
  return [
    { title: '1. Nominate', ...step1 },
    { title: '2. Fix roster', ...step2 },
    { title: '3. Cast ballots', ...step3 },
    { title: '4. Publish tally', ...step4 },
  ]
}

export const NOMINATION_CONFIRMATIONS = [
  { key: 'real', label: 'I am a real person and this is my own account.' },
  { key: 'oneSeat', label: 'I hold, or will hold, at most one seat.' },
  { key: 'noAuthor', label: 'I did not author the candidate lane or the evidence being voted on.' },
  { key: 'fixed', label: 'I understand the roster is fixed when the packet opens.' },
  { key: 'notBallot', label: 'I understand a nomination is not a ballot.' },
]

export function validateNomination(form, repo) {
  const errors = []
  const handle = cleanHandle(form.handle)
  const role = String(form.role || '').trim()
  const experience = String(form.experience || '').trim()
  const why = String(form.why || '').trim()
  const coi = String(form.coi || '').trim()

  if (!isPublicHandle(handle)) errors.push('Enter a GitHub-style public handle.')
  if (!ROLE_ORDER.includes(role)) errors.push('Choose one voting role.')
  if (!experience) errors.push('Describe the relevant experience.')
  else if (experience.length > 2000) errors.push('Keep relevant experience to 2000 characters or fewer.')
  if (!why) errors.push('Say why this role fits.')
  else if (why.length > 1000) errors.push('Keep why this role fits to 1000 characters or fewer.')
  if (!coi) errors.push('Declare the conflict of interest, or write none.')
  else if (coi.length > 1000) errors.push('Keep the conflict-of-interest detail to 1000 characters or fewer.')
  const confirm = form.confirm || {}
  for (const item of NOMINATION_CONFIRMATIONS) {
    if (!confirm[item.key]) errors.push(`Confirm: ${item.label}`)
  }

  const ok = errors.length === 0
  const title = `Lane vote nomination: ${handle} / ${role}`
  const body = [
    '## Nominee',
    '',
    `- Public handle: @${handle}`,
    `- Role: \`${role}\``,
    `- Relevant experience: ${experience}`,
    `- Why this role: ${why}`,
    '',
    '## Conflict of interest',
    '',
    coi,
    '',
    '## Confirmation',
    '',
    ...NOMINATION_CONFIRMATIONS.map((item) => `- [x] ${item.label}`),
  ].join('\n')
  let url = ok
    ? `${repo}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}&labels=question`
    : ''
  if (ok && url.length > MAX_URL_LENGTH) {
    errors.push(`Shorten the text so the prefilled issue link stays under ${MAX_URL_LENGTH} characters.`)
  }
  const valid = errors.length === 0
  return { ok: valid, errors, title, body, url: valid ? url : '' }
}

export function validateBallot(form, roster, repo) {
  const errors = []
  const handle = cleanHandle(form.voterId)
  const entry = (roster || []).find((item) => item.voter_id === handle)
  const choice = String(form.choice || '').trim()
  const confidenceText = String(form.confidence ?? '').trim()
  const confidence = CONFIDENCE_RE.test(confidenceText) ? Number(confidenceText) : NaN
  const reason = String(form.reason || '').trim()
  const coiDetail = String(form.coiDetail || '').trim()
  const recusal = Boolean(form.recusal)
  const blocking = Boolean(form.blocking)
  const objection = String(form.objection || '').trim()
  const relationshipsText = String(form.relationships || '')
  const relationships = relationshipsText
    .split(/[,\n]/)
    .map((item) => item.trim())
    .filter(Boolean)

  if (!entry) errors.push('Choose a voter on the fixed roster.')
  if (![KEEP, PROMOTE, ABSTAIN].includes(choice)) errors.push('Choose keep, promote, or abstain.')
  if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
    errors.push('Confidence must be a number from 0 to 1.')
  }
  if (!reason) errors.push('Answer the role question in one or two sentences.')
  else if (reason.length > 2000) errors.push('Keep the reason to 2000 characters or fewer.')
  if (!form.coiDeclared) errors.push('Declare the conflict of interest before voting.')
  if (!coiDetail) errors.push('Record the conflict-of-interest detail, or write none.')
  else if (coiDetail.length > 1000) errors.push('Keep the conflict-of-interest detail to 1000 characters or fewer.')
  if (relationshipsText.length > 1000) errors.push('Keep relationships to 1000 characters or fewer.')
  if (recusal && choice !== ABSTAIN) errors.push('A recusal must use abstain.')
  if (entry?.coi?.recusal === true && (!recusal || choice !== ABSTAIN)) {
    errors.push('This seat is recorded as recused. The ballot must use abstain and declare recusal.')
  }
  if (blocking && !objection) errors.push('Describe the blocking objection.')
  if (blocking && objection.length > 2000) errors.push('Keep the blocking objection to 2000 characters or fewer.')

  const ok = errors.length === 0
  const ballot = {
    voter_id: entry ? entry.voter_id : handle,
    role: entry ? entry.role : '',
    choice,
    confidence,
    reason,
    coi: {
      declared: Boolean(form.coiDeclared),
      relationships,
      recusal,
      detail: coiDetail,
    },
    blocking_objection: blocking,
    objection: blocking ? objection : '',
  }
  const title = `Lane vote ballot: ${ballot.voter_id} / ${ballot.role}`
  const body = [
    '## Ballot',
    '',
    '```json',
    JSON.stringify(ballot, null, 2),
    '```',
    '',
    '## Confirmation',
    '',
    '- [x] I am a real person and this is my own account.',
    '- [x] This ballot is my own, and I read the conflict-of-interest rules.',
    '- [x] I understand a maintainer records this ballot after review.',
  ].join('\n')
  let url = ok
    ? `${repo}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}&labels=question`
    : ''
  if (ok && url.length > MAX_URL_LENGTH) {
    errors.push(`Shorten the text so the prefilled issue link stays under ${MAX_URL_LENGTH} characters.`)
  }
  const valid = errors.length === 0
  return { ok: valid, errors, ballot, text: JSON.stringify(ballot, null, 2), title, body, url: valid ? url : '' }
}
