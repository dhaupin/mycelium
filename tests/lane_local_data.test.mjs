import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

import {
  LOCAL_LIMITS,
  LOCAL_SCHEMA,
  buildLocalLaneResult,
  estimateLocalMemory,
  localVectorsHash,
  parseLocalVectors,
  splitLocalCorpus,
} from '../web/public/js/lane-local-data.mjs';
import {
  buildFixedCorpus,
  corpusHashHex,
  evaluateFixedLane,
  evaluateLocalLane,
} from '../web/public/js/lane-corpus.mjs';

const FIXED_64_HASH = 'b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1';

function sampleRows(rows = 24, dim = 8) {
  return Array.from({ length: rows }, (_, r) =>
    Array.from({ length: dim }, (_, c) => (r % 4 === c ? 2 : 0) + 0.1 * r + 0.01 * c),
  );
}

test('local limits are bounded and memory estimate is explicit', () => {
  assert.equal(LOCAL_LIMITS.maxFileBytes, 8 * 1024 * 1024);
  assert.equal(LOCAL_LIMITS.maxVectors, 5000);
  assert.equal(LOCAL_LIMITS.maxDim, 768);
  assert.equal(LOCAL_LIMITS.maxMemoryBytes, 128 * 1024 * 1024);
  assert.equal(estimateLocalMemory(24, 8), 24 * 8 * 8 * 4);
});

test('parser accepts JSON arrays, JSON vectors objects, JSONL, and CSV', () => {
  const rows = sampleRows(12, 8);
  const json = parseLocalVectors(JSON.stringify(rows));
  assert.equal(json.format, 'json');
  assert.equal(json.rowCount, 12);
  assert.equal(json.dim, 8);
  assert.equal(json.vectors[0].length, 8);
  assert.equal(json.dataHash.length, 64);

  const objectJson = parseLocalVectors(JSON.stringify({ vectors: rows }));
  assert.equal(objectJson.format, 'json');
  assert.deepEqual(
    Array.from(objectJson.vectors[3]),
    Array.from(json.vectors[3]),
  );
  assert.equal(objectJson.dataHash, json.dataHash);

  const jsonlLines = rows.map((row, index) =>
    index % 2 === 0 ? JSON.stringify(row) : JSON.stringify({ vector: row }),
  );
  const jsonl = parseLocalVectors(jsonlLines.join('\n'));
  assert.equal(jsonl.format, 'jsonl');
  assert.equal(jsonl.rowCount, 12);
  assert.equal(jsonl.dataHash, json.dataHash);

  const csv = parseLocalVectors(rows.map((row) => row.join(',')).join('\n'));
  assert.equal(csv.format, 'csv');
  assert.equal(csv.rowCount, 12);
  assert.equal(csv.dataHash, json.dataHash);

  const headedCsv = parseLocalVectors(
    `f1,f2,f3,f4,f5,f6,f7,f8\n${rows.map((row) => row.join(',')).join('\n')}\n`,
  );
  assert.equal(headedCsv.format, 'csv');
  assert.equal(headedCsv.rowCount, 12);
  assert.equal(headedCsv.dataHash, json.dataHash);

  const explicit = parseLocalVectors(JSON.stringify(rows), { format: 'json' });
  assert.equal(explicit.format, 'json');
  assert.throws(() => parseLocalVectors(JSON.stringify(rows), { format: 'xml' }), /unsupported local data format/);
});

test('parser rejects malformed, ragged, non-finite, and non-numeric rows', () => {
  assert.throws(() => parseLocalVectors(''), /empty/);
  assert.throws(() => parseLocalVectors('[]'), /no rows/);
  assert.throws(() => parseLocalVectors('{"vectors": []}'), /no rows/);
  assert.throws(() => parseLocalVectors('{"values": [[1, 2]]}'), /vectors array/);
  assert.throws(() => parseLocalVectors('[[1, 2], [3]]'), /ragged/);
  assert.throws(() => parseLocalVectors('[[1, "2"]]'), /finite number/);
  assert.throws(() => parseLocalVectors('[[1, null]]'), /finite number/);
  assert.throws(() => parseLocalVectors('[[1, 1e309]]'), /finite number/);
  assert.throws(() => parseLocalVectors('{"vec": [1, 2]}'), /vectors array/);
  const singleLineObject = parseLocalVectors('{"vector": [1, 2]}');
  assert.equal(singleLineObject.format, 'jsonl');
  assert.equal(singleLineObject.rowCount, 1);
  assert.equal(singleLineObject.dim, 2);
  assert.throws(() => parseLocalVectors('[[1, 2]]\nnot json'), /line 2/);
  assert.throws(() => parseLocalVectors('[1, 2, 3]'), /array of numbers|array of rows/);
  assert.throws(() => parseLocalVectors('1,2\n3'), /ragged|dim/);
  assert.throws(() => parseLocalVectors('a,b,c\n1,2'), /header has 3 columns/);
  assert.throws(() => parseLocalVectors('1,NaN'), /finite number/);
  assert.throws(() => parseLocalVectors('1,Infinity'), /finite number/);
  assert.throws(() => parseLocalVectors('1,2\n3,nope'), /not a finite number/);
  assert.throws(() => parseLocalVectors('f1,f2'), /header but no data rows/);
  assert.throws(() => parseLocalVectors('1,,2'), /empty values/);
  assert.throws(() => parseLocalVectors('[[1, 2],'), /JSONL|line/);
});

test('parser enforces file, row, dimension, and memory limits before work', () => {
  assert.throws(
    () => parseLocalVectors(JSON.stringify(sampleRows(12, 8)), { limits: { maxFileBytes: 20 } }),
    /byte limit|exceeds|bytes/,
  );
  assert.throws(
    () => parseLocalVectors(JSON.stringify(sampleRows(6, 8)), { limits: { maxVectors: 4 } }),
    /limit is 4|more than 4/,
  );
  assert.throws(
    () => parseLocalVectors(JSON.stringify(sampleRows(12, 9)), { limits: { maxDim: 8 } }),
    /allows at most 8/,
  );
  assert.throws(
    () =>
      parseLocalVectors(JSON.stringify(sampleRows(12, 8)), {
        limits: { maxMemoryBytes: 1000 },
      }),
    /working memory/,
  );
  assert.throws(
    () => parseLocalVectors('x'.repeat(40), { limits: { maxFileBytes: 16 } }),
    /byte limit|exceeds/,
  );
});

test('local data hash is SHA-256 over little-endian float32 bytes in input order', () => {
  const rows = sampleRows(12, 8);
  const expected = createHash('sha256');
  for (const row of rows) {
    const buffer = Buffer.alloc(row.length * 4);
    row.forEach((value, index) => buffer.writeFloatLE(value, index * 4));
    expected.update(buffer);
  }
  assert.equal(localVectorsHash(rows, 8), expected.digest('hex'));

  const reversed = [...rows].reverse();
  assert.notEqual(localVectorsHash(reversed, 8), localVectorsHash(rows, 8));
  assert.equal(localVectorsHash(rows, 8), localVectorsHash(rows, 8));
});

test('seeded local split is deterministic, disjoint, and validates sizes', () => {
  const rows = sampleRows(24, 8);
  const a = splitLocalCorpus(rows, { seed: 41, queryCount: 6 });
  const b = splitLocalCorpus(rows, { seed: 41, queryCount: 6 });
  const c = splitLocalCorpus(rows, { seed: 42, queryCount: 6 });
  assert.equal(a.seed, 41);
  assert.equal(a.train_count, 18);
  assert.equal(a.query_count, 6);
  assert.deepEqual(a.train_indices, b.train_indices);
  assert.deepEqual(a.query_indices, b.query_indices);
  assert.deepEqual(a.train.map((row) => Array.from(row)), b.train.map((row) => Array.from(row)));
  assert.notDeepEqual(a.train_indices, c.train_indices);

  const all = [...a.train_indices, ...a.query_indices].sort((x, y) => x - y);
  assert.deepEqual(all, Array.from({ length: 24 }, (_, index) => index));
  assert.equal(new Set(a.train_indices).size, 18);
  assert.equal(new Set(a.query_indices).size, 6);
  assert.equal(a.train_indices.filter((index) => a.query_indices.includes(index)).length, 0);

  const auto = splitLocalCorpus(rows, { seed: 7 });
  assert.equal(auto.query_count, 6);
  assert.equal(auto.train_count, 18);

  assert.throws(() => splitLocalCorpus(rows.slice(0, 8)), /at least 12 rows/);
  assert.throws(() => splitLocalCorpus(rows, { queryCount: 2 }), /queryCount must be at least 4/);
  assert.throws(() => splitLocalCorpus(rows, { queryCount: 21 }), /fit count must be at least 8/);
  assert.throws(() => splitLocalCorpus(rows, { seed: -1 }), /seed/);
  assert.throws(() => splitLocalCorpus(rows, { queryFraction: 1 }), /queryFraction/);
  assert.throws(() => splitLocalCorpus([], {}), /no rows/);
});

test('local lane evaluation returns finite metrics and work counters', () => {
  const rows = sampleRows(24, 8);
  const split = splitLocalCorpus(rows, { seed: 41, queryCount: 6 });
  const corpus = { dim: 8, train: split.train, queries: split.queries };
  const flat = evaluateLocalLane({ kernel: 'e8', baseBits: 6, residualBits: 5, searchProfile: 'flat' }, corpus);
  const exact = evaluateLocalLane(
    { kernel: 'e8', baseBits: 6, residualBits: 5, searchProfile: 'exact' },
    corpus,
  );
  assert.equal(flat.dim, 8);
  assert.equal(flat.spec.dim, 8);
  assert.notEqual(flat.spec_hash, exact.spec_hash);
  assert.equal(flat.metrics.query_count, 6);
  assert.equal(exact.metrics.recall_at_10, 1);
  assert.ok(flat.metrics.recall_at_10 <= exact.metrics.recall_at_10);
  for (const metrics of [flat.metrics, exact.metrics]) {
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
      'candidates_scanned',
      'bytes_read',
    ]) {
      assert.ok(key in metrics, key);
      assert.ok(Number.isFinite(metrics[key]), key);
    }
  }
  const rankQueries = 6;
  assert.equal(flat.metrics.candidates_scanned, rankQueries * 18);
  assert.equal(flat.metrics.bytes_read, rankQueries * 18 * flat.metrics.bytes_per_code);
  assert.equal(exact.metrics.bytes_read, rankQueries * 18 * 8 * 4);
  assert.throws(
    () => evaluateLocalLane({ kernel: 'd4', baseBits: 6 }, { dim: 6, train: [[0, 0, 0, 0, 0, 0]], queries: [[0, 0, 0, 0, 0, 0]] }),
    /multiple of 4/,
  );
  assert.throws(() => evaluateLocalLane({ kernel: 'e8', baseBits: 6 }, null), /local corpus object/);
});

test('local result is local-only evidence with hashes and no raw rows', () => {
  const rows = sampleRows(24, 8);
  const parsed = parseLocalVectors(JSON.stringify(rows));
  const result = buildLocalLaneResult(
    { kernel: 'd4', baseBits: 6, residualBits: 0, searchProfile: 'flat' },
    parsed,
    { seed: 41, queryCount: 6 },
  );
  assert.equal(result.schema, LOCAL_SCHEMA);
  assert.equal(result.schema, 'mycelium-local-lane-result@1');
  assert.equal(result.evidence, 'local');
  assert.equal(result.verification, 'local-only');
  assert.equal(result.data_hash, parsed.dataHash);
  assert.equal(result.split.seed, 41);
  assert.equal(result.split.train_count, 18);
  assert.equal(result.split.query_count, 6);
  assert.equal(result.split.row_count, 24);
  assert.equal(result.source.kind, 'local-file');
  assert.equal(result.source.dim, 8);
  assert.equal(result.source.format, 'json');
  assert.equal(result.metrics.query_count, 6);
  assert.match(result.note, /Local evidence only/);
  assert.match(result.note, /never uploaded/);
  assert.match(result.note, /not a fixed-profile submission/);
  assert.equal('vectors' in result, false);
  assert.equal('train' in result, false);
  assert.equal('queries' in result, false);
  assert.equal('rows' in result, false);
  const serialized = JSON.stringify(result);
  assert.equal(serialized.includes('"vectors"'), false);
  assert.equal(serialized.includes('"train"'), false);
  assert.equal(serialized.includes('"queries"'), false);
  const roundTrip = JSON.parse(serialized);
  assert.deepEqual(roundTrip, result);
  assert.equal(result.spec.kernel, 'd4');
  assert.equal(result.spec.dim, 8);
  const split = splitLocalCorpus(parsed.vectors, { seed: 41, queryCount: 6 });
  assert.equal(
    result.corpus_hash,
    corpusHashHex({ dim: 8, train: split.train, queries: split.queries }),
  );
});

test('fixed-profile evaluation and pinned hashes are unchanged', () => {
  const corpus = buildFixedCorpus('fixed-64');
  assert.equal(corpus.hash, FIXED_64_HASH);
  const row = evaluateFixedLane(
    { profile: 'fixed-64', kernel: 'e8', baseBits: 6, residualBits: 5, searchProfile: 'flat' },
    'fixed-64',
    corpus,
  );
  assert.equal(row.metrics.query_count, 32);
  assert.equal(row.metrics.bytes_per_code, 93);
  assert.equal(corpusHashHex(corpus), FIXED_64_HASH);
});

test('Lab page exposes local file mode without upload or persistence calls', () => {
  const lab = readFileSync(new URL('../web/src/pages/Lab.jsx', import.meta.url), 'utf8');
  assert.match(lab, /type="file"/);
  assert.match(lab, /accept="\.json,\.jsonl,\.csv,\.txt"/);
  assert.match(lab, /file\.text\(\)/);
  assert.match(lab, /local evidence only/i);
  assert.match(lab, /never uploaded/i);
  assert.match(lab, /mycelium-local-lane-result@1/);
  assert.match(lab, /mycelium-local-lane-\$\{localResult\.lane_id\}\.json/);
  assert.match(lab, /lab-local-download/);
  assert.doesNotMatch(lab, /fetch\s*\(/);
  assert.doesNotMatch(lab, /XMLHttpRequest/);
  assert.doesNotMatch(lab, /localStorage|sessionStorage/);
  assert.doesNotMatch(lab, /sendBeacon/);
});
