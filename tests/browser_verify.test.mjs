import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  buildCorpus,
  exactTopK,
  evaluateLane,
  laneId,
  laneSpecs,
  pareto,
  sweepSpecs,
} from '../web/public/js/lane-codec.mjs';
import { verifyReceipt } from '../experiments/browser_verify.mjs';

const example = JSON.parse(
  readFileSync(new URL('../labs/data/browser_receipt_example.json', import.meta.url)),
);

test('verifier accepts the committed browser receipt', () => {
  const report = verifyReceipt(example);
  assert.equal(report.verified, true);
  assert.equal(report.lanes_checked, 2);
  assert.equal(report.lanes_expected, 56);
  assert.equal(report.pareto_expected, 29);
  assert.equal(report.warnings.length, 1);
});

test('verifier rejects a tampered metric', () => {
  const tampered = structuredClone(example);
  tampered.rows[0].mse *= 1.1;
  const report = verifyReceipt(tampered);
  assert.equal(report.verified, false);
  assert.match(report.errors.join(' '), /mse/);
});

test('verifier rejects a tampered byte count', () => {
  const tampered = structuredClone(example);
  tampered.rows[0].bytes += 1;
  const report = verifyReceipt(tampered);
  assert.equal(report.verified, false);
  assert.match(report.errors.join(' '), /bytes/);
});

test('verifier rejects a tampered best_bytes value', () => {
  const tampered = structuredClone(example);
  tampered.best_bytes.bytes += 1;
  const report = verifyReceipt(tampered);
  assert.equal(report.verified, false);
  assert.match(report.errors.join(' '), /best_bytes\.bytes/);
});

test('verifier rejects a corpus.runs mismatch', () => {
  const tampered = structuredClone(example);
  tampered.corpus.runs = 1;
  const report = verifyReceipt(tampered);
  assert.equal(report.verified, false);
  assert.match(report.errors.join(' '), /corpus\.runs/);
});

test('verifier rejects network and unbounded runs', () => {
  const networked = structuredClone(example);
  networked.network = true;
  assert.equal(verifyReceipt(networked).verified, false);

  const unbounded = structuredClone(example);
  unbounded.runs = 1000;
  assert.equal(verifyReceipt(unbounded).verified, false);
});

test('verifier accepts a full 56-lane one-run receipt', () => {
  const corpus = buildCorpus({ dim: 64, train: 192, queries: 64, seed: 39 });
  const truth = exactTopK(corpus.train, corpus.queries, 10);
  const rows = laneSpecs(64).map((spec) => evaluateLane(spec, corpus.train, corpus.queries, truth));
  const frontier = pareto(rows);
  const full = {
    schema: 'mycelium-browser-job@1',
    task_id: 'local-synthetic-56',
    codec_version: 'test-version',
    network: false,
    verification: false,
    runs: 1,
    corpus: {
      source: 'synthetic-local-seed-39',
      dim: 64,
      train: 192,
      queries: 64,
      runs: 1,
      lanes: 56,
      seed: 39,
    },
    rows: rows.map((row) => ({
      lane_id: row.lane_id,
      bytes: row.bytes,
      runs: 1,
      pareto_runs: frontier.some((item) => item.lane_id === row.lane_id) ? 1 : 0,
      mse: row.mse,
      recall_at_10: row.recall_at_10,
    })),
    pareto_ids: frontier.map((row) => row.lane_id),
    best_bytes: rows.reduce((best, row) => (row.bytes < best.bytes ? row : best), rows[0]),
  };
  const report = verifyReceipt(full);
  assert.equal(report.verified, true);
  assert.equal(report.lanes_checked, 56);
  assert.equal(report.coverage, 1);
});

test('verifier recomputes a full 62-lane high-recall receipt', () => {
  const corpus = buildCorpus({ dim: 64, train: 192, queries: 64, seed: 39 });
  const truth = exactTopK(corpus.train, corpus.queries, 10);
  const specs = sweepSpecs(64, 'identity', 0, { highRecall: true });
  assert.equal(specs.length, 62);
  const rows = specs.map((spec) => evaluateLane(spec, corpus.train, corpus.queries, truth));
  const frontier = pareto(rows);
  const best = rows.reduce((current, row) => (row.bytes < current.bytes ? row : current), rows[0]);
  const receipt = {
    schema: 'mycelium-browser-job@1',
    task_id: 'local-synthetic-62',
    codec_version: 'test-version',
    network: false,
    verification: false,
    runs: 1,
    corpus: {
      source: 'synthetic-local-seed-39',
      dim: 64,
      train: 192,
      queries: 64,
      runs: 1,
      lanes: 62,
      seed: 39,
      high_recall: true,
    },
    rows: rows.map((row) => ({
      lane_id: row.lane_id,
      bytes: row.bytes,
      runs: 1,
      pareto_runs: frontier.some((item) => item.lane_id === row.lane_id) ? 1 : 0,
      mse: row.mse,
      recall_at_10: row.recall_at_10,
    })),
    pareto_ids: frontier.map((row) => row.lane_id),
    best_bytes: { lane_id: best.lane_id, bytes: best.bytes },
  };
  const byId = new Map(rows.map((row) => [row.lane_id, row]));
  for (const [id, bytes] of [
    ['e8-hp.v1.d64.b8.q6.r10', 133],
    ['e8-hp.v1.d64.b8.q6.r14', 165],
    ['e8-hp.v1.d64.b8.q6.r16', 181],
    ['e8-e8.v1.d64.b8.q6.r10', 134],
    ['e8-e8.v1.d64.b8.q6.r14', 166],
    ['e8-e8.v1.d64.b8.q6.r16', 182],
  ]) {
    assert.equal(byId.get(id)?.bytes, bytes, id);
  }
  const report = verifyReceipt(receipt);
  assert.deepEqual(report.errors, []);
  assert.equal(report.verified, true);
  assert.equal(report.lanes_checked, 62);
  assert.equal(report.lanes_expected, 62);
  assert.equal(report.coverage, 1);
  assert.equal(report.pareto_expected, frontier.length);
  assert.deepEqual(report.warnings, []);

  const tampered = structuredClone(receipt);
  tampered.rows.find((row) => row.lane_id === 'e8-e8.v1.d64.b8.q6.r16').bytes += 1;
  const rejected = verifyReceipt(tampered);
  assert.equal(rejected.verified, false);
  assert.match(rejected.errors.join(' '), /bytes/);
});

test('verifier rejects a non-boolean corpus.high_recall flag', () => {
  const tampered = structuredClone(example);
  tampered.corpus.high_recall = 'yes';
  const report = verifyReceipt(tampered);
  assert.equal(report.verified, false);
  assert.match(report.errors.join(' '), /corpus\.high_recall must be a boolean/);
});

test('verifier recomputes a Hadamard outlier receipt', () => {
  const dim = 64;
  const transform = 'hadamard';
  const transformSeed = 123;
  const corpus = buildCorpus({
    dim,
    train: 64,
    queries: 16,
    seed: 39,
    outlierDims: 8,
    outlierScale: 8,
  });
  const truth = exactTopK(corpus.train, corpus.queries, 10);
  const specs = laneSpecs(dim, transform, transformSeed).slice(0, 4);
  const rows = specs.map((spec) => {
    const row = evaluateLane(spec, corpus.train, corpus.queries, truth);
    return { ...row, lane_id: laneId(spec), runs: 1, pareto_runs: 1 };
  });
  const receipt = {
    schema: 'mycelium-browser-job@1',
    task_id: 'local-synthetic-56',
    network: false,
    verification: false,
    runs: 1,
    corpus: {
      source: 'synthetic-outlier-local-seed-39',
      dim,
      train: 64,
      queries: 16,
      runs: 1,
      lanes: rows.length,
      seed: 39,
      transform,
      transform_seed: transformSeed,
      outlier_dims: 8,
      outlier_scale: 8,
    },
    rows,
    pareto_ids: rows.map((row) => row.lane_id),
    best_bytes: { lane_id: rows[0].lane_id, bytes: rows[0].bytes },
  };
  const report = verifyReceipt(receipt, { maxRuns: 1 });
  assert.equal(report.verified, true);
  assert.equal(report.lanes_checked, 4);
});
