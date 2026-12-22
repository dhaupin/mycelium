import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import {
  ABSTAIN,
  KEEP,
  NOMINATION_CONFIRMATIONS,
  PROMOTE,
  ROLE_ORDER,
  STAGES,
  cleanHandle,
  flowSteps,
  heroStageText,
  snapshotBindingNote,
  snapshotStage,
  validateBallot,
  validateNomination,
} from '../web/src/pages/communityFlow.js';

const REPO = 'https://github.com/dhaupin/mycelium';
const ROSTER = [
  { voter_id: 'hobby-one', role: 'hobbyist' },
  { voter_id: 'edge-one', role: 'edge-maintainer' },
];
const PACKET = JSON.parse(
  readFileSync(new URL('../labs/data/lane_vote_packet.json', import.meta.url), 'utf8'),
);

function confirmed() {
  return Object.fromEntries(NOMINATION_CONFIRMATIONS.map((item) => [item.key, true]));
}

function decideFixture() {
  return {
    store: {
      status: 'decided',
      binding: true,
      roster_status: 'collecting',
      decision: {},
    },
    collection: { roster_open: true, ballots_open: false },
    decision: {
      authority: 'maintainer',
      decided_at: '2026-12-16',
      result: KEEP,
      community_vote: false,
    },
    tally: { state: 'not-tallied', result: null, quorum_met: false },
  };
}

test('form role and ballot option IDs match the vote packet', () => {
  assert.deepEqual(
    ROLE_ORDER,
    PACKET.roles.map((role) => role.id),
  );
  assert.deepEqual(
    [KEEP, PROMOTE, ABSTAIN],
    PACKET.ballot.options.map((option) => option.id),
  );
});

test('the snapshot stage follows collection, ballots, and tally state', () => {
  const collecting = decideFixture();
  assert.equal(
    snapshotStage({ store: collecting.store, collection: collecting.collection, tally: collecting.tally, decision: collecting.decision }),
    STAGES.roster,
  );

  const full = decideFixture();
  full.store.roster_status = 'filled';
  assert.equal(
    snapshotStage({ store: full.store, collection: full.collection, tally: full.tally, decision: full.decision }),
    STAGES.rosterFull,
  );

  const ballot = decideFixture();
  ballot.store.status = 'open';
  ballot.store.binding = false;
  ballot.collection = { roster_open: false, ballots_open: true };
  assert.equal(
    snapshotStage({ store: ballot.store, collection: ballot.collection, tally: ballot.tally, decision: ballot.decision }),
    STAGES.ballot,
  );

  const tally = decideFixture();
  tally.store.status = 'closed';
  tally.store.binding = false;
  tally.collection = { roster_open: false, ballots_open: false };
  tally.tally = { state: 'published', result: 'promote', quorum_met: true };
  assert.equal(
    snapshotStage({ store: tally.store, collection: tally.collection, tally: tally.tally, decision: tally.decision }),
    STAGES.tally,
  );
});

test('hero and binding copy follow the open roster snapshot', () => {
  const fixture = decideFixture();
  const stage = snapshotStage({
    store: fixture.store,
    collection: fixture.collection,
    tally: fixture.tally,
    decision: fixture.decision,
  });
  const hero = heroStageText(stage, { roster: [], votes: [], tally: fixture.tally, decision: fixture.decision });
  assert.match(hero, /recorded a decision to keep 6\+5 on 2026-12-16/);
  assert.match(hero, /not a community vote/);
  assert.match(hero, /Roster collection is open for a future four-seat community vote/);
  assert.doesNotMatch(hero, /Ballots are open/);

  const note = snapshotBindingNote({ stage, store: fixture.store, decision: fixture.decision, tally: fixture.tally });
  assert.match(note, /^Binding is true for the recorded maintainer decision; the community vote is false\./);
});

test('hero and binding copy follow an open ballot snapshot', () => {
  const fixture = decideFixture();
  fixture.store.status = 'open';
  fixture.store.binding = false;
  fixture.collection = { roster_open: false, ballots_open: true };
  const stage = snapshotStage({
    store: fixture.store,
    collection: fixture.collection,
    tally: fixture.tally,
    decision: fixture.decision,
  });
  const roster = [{ voter_id: 'one' }, { voter_id: 'two' }, { voter_id: 'three' }, { voter_id: 'four' }];
  const hero = heroStageText(stage, { roster, votes: [], tally: fixture.tally, decision: fixture.decision });
  assert.match(hero, /roster is fixed with 4 confirmed seats/);
  assert.match(hero, /Ballots are open until the maintainer publishes the tally/);
  assert.match(hero, /earlier maintainer decision stays as history/);
  assert.doesNotMatch(hero, /Roster collection is open/);

  const note = snapshotBindingNote({ stage, store: fixture.store, decision: fixture.decision, tally: fixture.tally });
  assert.match(note, /^Binding is false while ballots are open\./);
  assert.doesNotMatch(note, /Binding is true/);
});

test('hero and binding copy follow a published tally snapshot', () => {
  const fixture = decideFixture();
  fixture.store.status = 'closed';
  fixture.store.binding = false;
  fixture.collection = { roster_open: false, ballots_open: false };
  fixture.tally = { state: 'published', result: 'promote', quorum_met: true };
  const stage = snapshotStage({
    store: fixture.store,
    collection: fixture.collection,
    tally: fixture.tally,
    decision: fixture.decision,
  });
  const votes = [{}, {}, {}, {}];
  const hero = heroStageText(stage, { roster: [], votes, tally: fixture.tally, decision: fixture.decision });
  assert.match(hero, /Ballots are closed\. 4 ballots recorded\./);
  assert.match(hero, /tally is published: promote with quorum met/);
  assert.doesNotMatch(hero, /Roster collection is open/);
  assert.doesNotMatch(hero, /Ballots are open/);

  const note = snapshotBindingNote({ stage, store: fixture.store, decision: fixture.decision, tally: fixture.tally });
  assert.match(note, /^Binding is false for the published tally\./);
  assert.match(note, /\(promote\)/);
  assert.doesNotMatch(note, /Binding is true/);
});

test('hero copy is honest while loading and after a fail-closed error', () => {
  assert.match(heroStageText(STAGES.loading), /loading/);
  assert.match(heroStageText(STAGES.error), /failed closed/);
  assert.equal(snapshotBindingNote({ stage: STAGES.loading, store: {} }), 'Binding is not recorded in this snapshot. The roster and ballots below come only from confirmed records.');
});

test('flow steps follow the committed roster stage', () => {
  const fixture = decideFixture();
  const stage = snapshotStage(fixture);
  const steps = flowSteps({ stage, roster: [], votes: [], tally: fixture.tally });
  assert.equal(steps[0].state, 'current');
  assert.equal(steps[0].detail, '0 of 4 seats confirmed. Nominations are open.');
  assert.equal(steps[1].state, 'next');
  assert.equal(steps[2].state, 'next');
  assert.equal(steps[2].detail, '0 ballots recorded. Ballots are closed.');
  assert.equal(steps[3].state, 'next');
  assert.equal(steps[3].detail, 'No ballot is open, so no tally is pending.');
});

test('flow steps follow open ballots and a published tally', () => {
  const roster = [{ voter_id: 'a' }, { voter_id: 'b' }, { voter_id: 'c' }, { voter_id: 'd' }];
  const ballot = flowSteps({ stage: STAGES.ballot, roster, votes: [{}], tally: { state: 'not-tallied' } });
  assert.equal(ballot[0].state, 'done');
  assert.equal(ballot[1].state, 'done');
  assert.equal(ballot[2].state, 'current');
  assert.equal(ballot[2].detail, '1 ballot recorded. Ballots are open.');
  assert.equal(ballot[3].state, 'next');
  assert.equal(ballot[3].detail, 'The maintainer publishes the tally after ballots close.');
  const tally = flowSteps({
    stage: STAGES.tally,
    roster,
    votes: [{}, {}],
    tally: { state: 'published', result: 'promote' },
  });
  assert.equal(tally[3].state, 'done');
  assert.equal(tally[3].detail, 'Result: promote.');
  assert.equal(tally[2].detail, '2 ballots recorded. Ballots are closed.');
});

test('contradictory snapshot fields fail to an inconsistent stage', () => {
  const fixture = decideFixture();
  fixture.store.status = 'open';
  assert.equal(snapshotStage(fixture), STAGES.inconsistent);

  const published = decideFixture();
  published.store.status = 'open';
  published.collection = { roster_open: false, ballots_open: true };
  published.tally = { state: 'published', result: 'promote', quorum_met: true };
  assert.equal(snapshotStage(published), STAGES.inconsistent);

  const bareDecision = decideFixture();
  bareDecision.store.status = 'closed';
  assert.equal(snapshotStage(bareDecision), STAGES.inconsistent);

  assert.match(heroStageText(STAGES.inconsistent), /inconsistent/);
  assert.match(
    snapshotBindingNote({ stage: STAGES.inconsistent, store: { binding: true } }),
    /not treated as current/,
  );
  assert.ok(flowSteps({ stage: STAGES.inconsistent }).every((step) => step.state === 'next'));
});

test('hero and binding copy follow a recorded community decision', () => {
  const fixture = decideFixture();
  fixture.store.status = 'decided';
  fixture.store.binding = true;
  fixture.collection = { roster_open: false, ballots_open: false };
  fixture.tally = { state: 'published', result: 'promote', quorum_met: true };
  fixture.decision = {
    authority: 'community',
    community_vote: true,
    result: 'promote',
    decided_at: '2026-12-23',
  };
  const stage = snapshotStage(fixture);
  assert.equal(stage, STAGES.decided);
  const hero = heroStageText(stage, {
    roster: [],
    votes: [{}, {}, {}, {}],
    tally: fixture.tally,
    decision: fixture.decision,
  });
  assert.match(hero, /community vote decided to promote 7\+5/);
  assert.match(hero, /No community ballot is open/);
  const note = snapshotBindingNote({
    stage,
    store: fixture.store,
    decision: fixture.decision,
    tally: fixture.tally,
  });
  assert.match(note, /^Binding is true for the recorded community vote: promote 7\+5\./);
});

test('a complete nomination builds a prefilled GitHub issue', () => {
  const result = validateNomination(
    {
      handle: '@hobby-one',
      role: 'hobbyist',
      experience: 'I use Mycelium on a laptop archive.',
      why: 'I can judge the byte cost for small collections.',
      coi: 'none',
      confirm: confirmed(),
    },
    REPO,
  );
  assert.equal(result.ok, true);
  assert.equal(result.title, 'Lane vote nomination: hobby-one / hobbyist');
  assert.match(result.body, /Public handle: @hobby-one/);
  assert.match(result.body, /- \[x\] I understand a nomination is not a ballot\./);
  assert.match(result.url, /^https:\/\/github\.com\/dhaupin\/mycelium\/issues\/new\?/);
  assert.match(result.url, /labels=question/);
  assert.doesNotMatch(result.url, /@hobby-one/);
});

test('a nomination needs a public handle, seat, details, and confirmations', () => {
  const result = validateNomination(
    { handle: 'bad handle', role: '', experience: '', why: '', coi: '', confirm: {} },
    REPO,
  );
  assert.equal(result.ok, false);
  assert.equal(result.url, '');
  assert.ok(result.errors.some((error) => error.includes('public handle')));
  assert.ok(result.errors.some((error) => error.includes('voting role')));
  assert.ok(result.errors.some((error) => error.includes('conflict of interest')));
  assert.equal(
    result.errors.filter((error) => error.startsWith('Confirm:')).length,
    NOMINATION_CONFIRMATIONS.length,
  );
});

test('a complete ballot builds the exact packet ballot object', () => {
  const result = validateBallot(
    {
      voterId: 'hobby-one',
      choice: PROMOTE,
      confidence: '0.8',
      reason: 'The recall gain is worth eight bytes for my archive.',
      coiDeclared: true,
      coiDetail: 'none',
      relationships: 'none, independent',
      recusal: false,
      blocking: false,
      objection: '',
    },
    ROSTER,
    REPO,
  );
  assert.equal(result.ok, true);
  assert.deepEqual(result.ballot, {
    voter_id: 'hobby-one',
    role: 'hobbyist',
    choice: PROMOTE,
    confidence: 0.8,
    reason: 'The recall gain is worth eight bytes for my archive.',
    coi: {
      declared: true,
      relationships: ['none', 'independent'],
      recusal: false,
      detail: 'none',
    },
    blocking_objection: false,
    objection: '',
  });
  assert.match(result.url, /^https:\/\/github\.com\/dhaupin\/mycelium\/issues\/new\?/);
  assert.match(result.body, /"choice": "promote-e8\.v1\.d64\.b8\.q7\.r5"/);
});

test('a ballot must be from the fixed roster and declare conflict of interest', () => {
  const result = validateBallot(
    {
      voterId: 'stranger',
      choice: KEEP,
      confidence: '1.5',
      reason: '',
      coiDeclared: false,
      coiDetail: '',
      relationships: '',
      recusal: false,
      blocking: false,
      objection: '',
    },
    ROSTER,
    REPO,
  );
  assert.equal(result.ok, false);
  assert.equal(result.url, '');
  assert.ok(result.errors.some((error) => error.includes('fixed roster')));
  assert.ok(result.errors.some((error) => error.includes('Confidence')));
  assert.ok(result.errors.some((error) => error.includes('role question')));
  assert.ok(result.errors.some((error) => error.includes('Declare the conflict')));
  assert.ok(result.errors.some((error) => error.includes('detail')));
});

test('handles strip all leading @ and confidence rejects non-decimal strings', () => {
  assert.equal(cleanHandle('@@octocat'), 'octocat');
  const nomination = validateNomination(
    {
      handle: '@@octocat',
      role: 'hobbyist',
      experience: 'I use Mycelium on a laptop archive.',
      why: 'I can judge the byte cost for small collections.',
      coi: 'none',
      confirm: confirmed(),
    },
    REPO,
  );
  assert.equal(nomination.ok, true);
  assert.equal(nomination.title, 'Lane vote nomination: octocat / hobbyist');
  const ballot = validateBallot(
    {
      voterId: 'hobby-one',
      choice: KEEP,
      confidence: '0x1',
      reason: 'The extra bytes are not worth a default change.',
      coiDeclared: true,
      coiDetail: 'none',
      relationships: '',
      recusal: false,
      blocking: false,
      objection: '',
    },
    ROSTER,
    REPO,
  );
  assert.equal(ballot.ok, false);
  assert.ok(ballot.errors.some((error) => error.includes('Confidence')));
});

test('overlong form text is refused before it builds an unusable issue link', () => {
  const nomination = validateNomination(
    {
      handle: 'octocat',
      role: 'hobbyist',
      experience: 'x'.repeat(2001),
      why: 'I can judge the byte cost for small collections.',
      coi: 'none',
      confirm: confirmed(),
    },
    REPO,
  );
  assert.equal(nomination.ok, false);
  assert.equal(nomination.url, '');
  assert.ok(nomination.errors.some((error) => error.includes('2000 characters')));
  const ballot = validateBallot(
    {
      voterId: 'hobby-one',
      choice: KEEP,
      confidence: '0.8',
      reason: 'x'.repeat(2001),
      coiDeclared: true,
      coiDetail: 'none',
      relationships: '',
      recusal: false,
      blocking: false,
      objection: '',
    },
    ROSTER,
    REPO,
  );
  assert.equal(ballot.ok, false);
  assert.equal(ballot.url, '');
  assert.ok(ballot.errors.some((error) => error.includes('2000 characters')));
});

test('a roster-recused seat must abstain and declare recusal', () => {
  const roster = [
    {
      voter_id: 'hobby-one',
      role: 'hobbyist',
      coi: { declared: true, recusal: true, detail: 'authored the candidate lane' },
    },
  ];
  const base = {
    voterId: 'hobby-one',
    confidence: '1',
    reason: 'I authored the candidate lane.',
    coiDeclared: true,
    coiDetail: 'authored the candidate lane',
    relationships: '',
    blocking: false,
    objection: '',
  };
  const promote = validateBallot({ ...base, choice: PROMOTE, recusal: false }, roster, REPO);
  assert.equal(promote.ok, false);
  assert.ok(promote.errors.some((error) => error.includes('recorded as recused')));
  const abstain = validateBallot({ ...base, choice: ABSTAIN, recusal: true }, roster, REPO);
  assert.equal(abstain.ok, true);
  assert.equal(abstain.ballot.coi.recusal, true);
});

test('recusal must abstain and a blocking objection needs text', () => {
  const recusal = validateBallot(
    {
      voterId: 'edge-one',
      choice: PROMOTE,
      confidence: '0.6',
      reason: 'I authored the evidence.',
      coiDeclared: true,
      coiDetail: 'authored the evidence',
      relationships: '',
      recusal: true,
      blocking: true,
      objection: '',
    },
    ROSTER,
    REPO,
  );
  assert.equal(recusal.ok, false);
  assert.ok(recusal.errors.some((error) => error.includes('recusal must use abstain')));
  assert.ok(recusal.errors.some((error) => error.includes('blocking objection')));

  const abstain = validateBallot(
    {
      voterId: 'edge-one',
      choice: ABSTAIN,
      confidence: '0.6',
      reason: 'I authored the evidence.',
      coiDeclared: true,
      coiDetail: 'authored the evidence',
      relationships: '',
      recusal: true,
      blocking: false,
      objection: '',
    },
    ROSTER,
    REPO,
  );
  assert.equal(abstain.ok, true);
  assert.equal(abstain.ballot.coi.recusal, true);
});
