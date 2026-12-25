import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import {
  FIXED_PROFILES,
  FIXED_PROFILE_NAMES,
  buildFixedCorpus,
  buildLaneSpec,
  buildLaneSubmission,
  canonicalLaneId,
  canonicalSpecJson,
  corpusHashHex,
  evaluateFixedLane,
  laneSpecHash,
  sha256Hex,
} from '../web/public/js/lane-corpus.mjs';

const EXPECTED_HASHES = {
  'fixed-64': 'b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1',
  'fixed-128': 'c8b8ff35ec0178218c555d1cdac79a4fbf5b6acf589ff092a4ba1692d0595cb6',
  'fixed-128-lg': '74acfcd3d9f76f0fa9e250b99260686a2ebcec70b91777c536033ad125ffa462',
  'fixed-384': '768ec92be6d2ed506946718e6e4a22f9bab6086cfd271c0a5532f03e77cc87d4',
  'fixed-768': '6767a7f2cc708485b6ee02892e4568261f6658ac953d7db9ff4ca43e269df8c1',
};

test('synchronous SHA-256 matches Node crypto on small inputs', () => {
  for (const text of ['', 'abc', 'mycelium lane hash', 'x'.repeat(1000)]) {
    const bytes = new TextEncoder().encode(text);
    assert.equal(sha256Hex(bytes), createHash('sha256').update(bytes).digest('hex'));
  }
});

test('fixed profiles use the shared generator and pinned corpus hashes', () => {
  assert.deepEqual(FIXED_PROFILE_NAMES, ['fixed-64', 'fixed-128', 'fixed-128-lg', 'fixed-384', 'fixed-768']);
  for (const name of FIXED_PROFILE_NAMES) {
    const profile = FIXED_PROFILES[name];
    const corpus = buildFixedCorpus(name);
    assert.equal(profile.hash, EXPECTED_HASHES[name]);
    assert.equal(corpus.hash, EXPECTED_HASHES[name]);
    assert.equal(corpusHashHex(corpus), EXPECTED_HASHES[name]);
    assert.equal(corpus.profile, name);
    assert.equal(corpus.dim, profile.dim);
    assert.equal(corpus.train.length, profile.train);
    assert.equal(corpus.queries.length, profile.queries);
    assert.equal(corpus.train[0].length, profile.dim);
    assert.ok(corpus.train.flatMap((vector) => Array.from(vector)).every(Number.isFinite));
  }
  const fixed64 = buildFixedCorpus('fixed-64');
  const first = Array.from(fixed64.train[0].slice(0, 4), (value) => Number(value.toFixed(6)));
  assert.deepEqual(first, [-0.288737, -0.169599, -0.675711, 1.267022]);
});

test('canonical spec JSON and hashes match the Python LaneSpec shape', () => {
  const d4 = buildLaneSpec({
    profile: 'fixed-64',
    kernel: 'd4',
    baseBits: 6,
    residualBits: 0,
  });
  assert.equal(
    canonicalSpecJson(d4),
    '{"base_bits":6,"block":4,"dim":64,"fit":"per-block-center-scale","kernel":"d4","packing":"little-endian-contiguous","residual_bits":0,"spec":1}',
  );
  assert.equal(canonicalLaneId(d4), 'd4.v1.d64.b4.q6');
  assert.equal(
    laneSpecHash(d4),
    '36fe72f121eed284bfe90c02e0a0b82de7855e4c47a92b923089dbb7abcaaec9',
  );

  const e8 = buildLaneSpec({
    profile: 'fixed-64',
    kernel: 'e8',
    baseBits: 6,
    residualBits: 5,
  });
  assert.equal(
    canonicalSpecJson(e8),
    '{"base_bits":6,"block":8,"dim":64,"fit":"per-block-center-scale","kernel":"e8","packing":"little-endian-contiguous","residual_bits":5,"spec":1}',
  );
  assert.equal(canonicalLaneId(e8), 'e8.v1.d64.b8.q6.r5');
  assert.equal(
    laneSpecHash(e8),
    'b39cb4f08f02e462f4c38455750e3bfb5323805eae2677e4fcc59a9814edb574',
  );

  const exact = buildLaneSpec({
    profile: 'fixed-64',
    kernel: 'e8',
    baseBits: 6,
    residualBits: 5,
    searchProfile: 'exact',
  });
  assert.equal(
    canonicalSpecJson(exact),
    '{"base_bits":6,"block":8,"dim":64,"fit":"per-block-center-scale","kernel":"e8","packing":"little-endian-contiguous","residual_bits":5,"search":{"candidate_budget":0,"nprobe":0,"policy":"exact","rerank":"exact","spec":1},"spec":1}',
  );
  assert.equal(canonicalLaneId(exact), 'e8.v1.d64.b8.q6.r5.search-v1-exact-c0-n0-rexact');
  assert.equal(
    laneSpecHash(exact),
    '751ba7aa332f9e3631fd7a6ffd67c0d548f89a5a8d0e2da50b51b710e1ca92b9',
  );

  const hadamard = buildLaneSpec({
    profile: 'fixed-64',
    kernel: 'e8',
    baseBits: 6,
    residualBits: 5,
    transform: 'hadamard',
    transformSeed: 123,
  });
  assert.equal(
    canonicalSpecJson(hadamard),
    '{"base_bits":6,"block":8,"dim":64,"fit":"per-block-center-scale","kernel":"e8","packing":"little-endian-contiguous","residual_bits":5,"spec":1,"transform":"hadamard","transform_seed":123,"transform_spec":1}',
  );
  assert.equal(canonicalLaneId(hadamard), 'e8.v1.d64.b8.q6.r5.t1-hadamard-s123');
  assert.equal(
    laneSpecHash(hadamard),
    '34d3c71c1656c2b58c3d6ea50b7e1503b8ebe7698425e4b6b78a2865529cc17b',
  );
});

test('identity ignores transform seed and invalid lane fields fail closed', () => {
  const identity = buildLaneSpec({
    profile: 'fixed-64',
    kernel: 'd4',
    baseBits: 4,
    transform: 'identity',
    transformSeed: 999,
  });
  assert.equal('transform' in identity, false);
  assert.equal('transform_seed' in identity, false);
  assert.throws(() => buildLaneSpec({ profile: 'fixed-64', kernel: 'd4', residualBits: 4 }), /residual_bits 0/);
  assert.throws(() => buildLaneSpec({ profile: 'fixed-64', kernel: 'e8', dim: 96 }), /does not match profile/);
  assert.throws(() => buildLaneSpec({ kernel: 'e8', dim: 64, baseBits: 1 }), /base_bits/);
  assert.throws(() => buildLaneSpec({ kernel: 'e8', dim: 64, residualBits: 1 }), /residual_bits/);
  assert.throws(() => buildLaneSpec({ kernel: 'e8-hp', dim: 64, residualBits: 17 }), /residual_bits/);
  assert.throws(() => buildLaneSpec({ profile: 'fixed-64', kernel: 'e8', transform: 'pca' }), /unsupported transform/);
  assert.throws(() => buildLaneSpec({ profile: 'fixed-64', kernel: 'e8', searchProfile: 'ivf' }), /unsupported search profile/);
  assert.throws(() => buildLaneSpec({ profile: 'fixed-64', kernel: 'e8', transform: 'hadamard', transformSeed: -1 }), /transform_seed/);
  assert.throws(() => buildLaneSpec({ profile: 'nope', kernel: 'e8' }), /unknown fixed profile/);
  assert.throws(() => evaluateFixedLane({ profile: 'fixed-64', kernel: 'e8', baseBits: 6, residualBits: 5, dim: 128 }), /does not match profile/);
});

test('evaluates all four kernels on fixed-64 with expected code widths', () => {
  const corpus = buildFixedCorpus('fixed-64');
  const expected = [
    ['d4', 0, 48],
    ['e8', 5, 93],
    ['e8-hp', 10, 133],
    ['e8-e8', 10, 134],
  ];
  for (const [kernel, residualBits, bytes] of expected) {
    const row = evaluateFixedLane(
      {
        profile: 'fixed-64',
        kernel,
        baseBits: 6,
        residualBits,
        transform: 'identity',
        searchProfile: 'flat',
      },
      'fixed-64',
      corpus,
    );
    assert.equal(row.metrics.bytes_per_code, bytes);
    assert.equal(row.metrics.compression_ratio, (64 * 4) / bytes);
    assert.equal(row.metrics.query_count, 32);
    assert.ok(row.metrics.mse >= 0 && Number.isFinite(row.metrics.mse));
    assert.ok(row.metrics.self_hit >= 0 && row.metrics.self_hit <= 1);
    assert.ok(row.metrics.recall_at_10 >= 0 && row.metrics.recall_at_10 <= 1);
    assert.equal(row.spec.kernel, kernel);
    assert.equal(row.spec.residual_bits, residualBits);
  }
});

test('flat and exact search profiles produce distinct metrics', () => {
  const corpus = buildFixedCorpus('fixed-64');
  const flat = evaluateFixedLane(
    { profile: 'fixed-64', kernel: 'e8', baseBits: 6, residualBits: 5, searchProfile: 'flat' },
    'fixed-64',
    corpus,
  );
  const exact = evaluateFixedLane(
    { profile: 'fixed-64', kernel: 'e8', baseBits: 6, residualBits: 5, searchProfile: 'exact' },
    'fixed-64',
    corpus,
  );
  assert.equal(flat.search_profile, 'flat');
  assert.equal(exact.search_profile, 'exact');
  assert.equal(flat.metrics.mse, exact.metrics.mse);
  assert.equal(flat.metrics.bytes_per_code, exact.metrics.bytes_per_code);
  assert.ok(flat.metrics.recall_at_10 <= exact.metrics.recall_at_10);
  assert.notDeepEqual(flat.metrics, exact.metrics);
  assert.notEqual(flat.lane_id, exact.lane_id);
  assert.notEqual(flat.spec_hash, exact.spec_hash);
});

test('Hadamard transform is reflected in the spec and stays finite', () => {
  const row = evaluateFixedLane({
    profile: 'fixed-64',
    kernel: 'e8',
    baseBits: 6,
    residualBits: 5,
    transform: 'hadamard',
    transformSeed: 123,
    searchProfile: 'flat',
  });
  assert.equal(row.spec.transform, 'hadamard');
  assert.equal(row.spec.transform_seed, 123);
  assert.equal(row.spec.transform_spec, 1);
  assert.equal(row.lane_id, 'e8.v1.d64.b8.q6.r5.t1-hadamard-s123');
  assert.ok(Number.isFinite(row.metrics.mse));
  assert.ok(row.metrics.recall_at_10 >= 0 && row.metrics.recall_at_10 <= 1);
});

test('submission export is data-only, finite, and carries the shared hashes', () => {
  const submission = buildLaneSubmission({
    profile: 'fixed-64',
    kernel: 'e8',
    baseBits: 6,
    residualBits: 5,
    transform: 'identity',
    searchProfile: 'flat',
    submitter: '  test-contributor  ',
    notes: 'check the local export path',
    codeVersion: 'test-version',
  });
  assert.equal(submission.schema, 'mycelium-lane-submission@1');
  assert.equal(submission.submitter, 'test-contributor');
  assert.equal(submission.corpus_profile, 'fixed-64');
  assert.equal(submission.corpus_hash, EXPECTED_HASHES['fixed-64']);
  assert.equal(submission.spec_hash, laneSpecHash(submission.spec));
  assert.equal(submission.code_version, 'test-version');
  assert.equal(submission.harness_version, '1');
  assert.equal(submission.command, 'browser lab export (offline)');
  assert.equal(submission.search_profile, 'flat');
  assert.equal(submission.notes, 'check the local export path');
  assert.deepEqual(Object.keys(submission).sort(), [
    'code_version', 'command', 'corpus_hash', 'corpus_profile', 'harness_version',
    'metrics', 'notes', 'schema', 'search_profile', 'spec', 'spec_hash', 'submitter',
  ]);
  for (const key of [
    'bytes_per_code',
    'compression_ratio',
    'mse',
    'self_hit',
    'fit_ms',
    'encode_ms',
    'decode_ms',
    'search_ms',
    'recall_at_10',
    'query_count',
  ]) {
    assert.ok(key in submission.metrics, key);
    assert.ok(Number.isFinite(submission.metrics[key]), key);
  }
  for (const forbidden of ['code', 'source', 'import', 'module', 'script', 'exec', 'eval', 'path', 'url', 'hook', 'callable']) {
    assert.equal(forbidden in submission, false, forbidden);
    assert.equal(forbidden in submission.spec, false, forbidden);
  }
  const parsed = JSON.parse(JSON.stringify(submission));
  assert.deepEqual(parsed, submission);

  const fallback = buildLaneSubmission({
    profile: 'fixed-128',
    kernel: 'd4',
    baseBits: 6,
    codeVersion: 'test-version',
  });
  assert.equal(fallback.submitter, 'browser-lab');
  assert.equal(fallback.corpus_hash, EXPECTED_HASHES['fixed-128']);
  assert.equal(fallback.spec.dim, 128);
  assert.equal('transform' in fallback.spec, false);
  assert.equal(fallback.spec.residual_bits, 0);
});
