#!/usr/bin/env node
/* Trusted local recomputation for a browser lab receipt.
 *
 * The browser lab is opt-in and local-only. This job is the other half of the
 * contract: it reads a submitted receipt, rebuilds the same synthetic corpus,
 * reruns every claimed lane with the same codec, and compares the claimed
 * metrics. It never fetches, posts, or executes a submitted command.
 */

import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  buildCorpus,
  exactTopK,
  evaluateLane,
  laneId,
  pareto,
  sweepSpecs,
  transformVectors,
} from '../web/public/js/lane-codec.mjs';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
export const SCHEMA = 'mycelium-browser-verification@1';
export const MAX_VERIFY_RUNS = 10;
const MSE_REL_TOLERANCE = 1e-3;
const RECALL_TOLERANCE = 2e-3;

function finite(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

function close(actual, expected, absolute, relative = 0) {
  return Math.abs(actual - expected) <= Math.max(absolute, Math.abs(expected) * relative);
}

function compareRow(row, expected, errors) {
  const id = row?.lane_id || '<unknown>';
  if (!row || typeof row !== 'object') {
    errors.push(`${id}: row must be an object`);
    return;
  }
  if (row.bytes !== expected.bytes) {
    errors.push(`${id}: bytes ${row.bytes} != recomputed ${expected.bytes}`);
  }
  if (!finite(row.mse) || !close(row.mse, expected.mse, 1e-9, MSE_REL_TOLERANCE)) {
    errors.push(`${id}: mse ${row.mse} != recomputed ${expected.mse.toFixed(9)}`);
  }
  if (
    !finite(row.recall_at_10) ||
    !close(row.recall_at_10, expected.recall_at_10, RECALL_TOLERANCE)
  ) {
    errors.push(
      `${id}: recall_at_10 ${row.recall_at_10} != recomputed ${expected.recall_at_10.toFixed(6)}`,
    );
  }
  if (row.runs !== expected.runs) {
    errors.push(`${id}: runs ${row.runs} != recomputed ${expected.runs}`);
  }
  if (row.pareto_runs !== expected.pareto_runs) {
    errors.push(`${id}: pareto_runs ${row.pareto_runs} != recomputed ${expected.pareto_runs}`);
  }
}

export function verifyReceipt(receipt, options = {}) {
  const errors = [];
  const warnings = [];
  const maxRuns = options.maxRuns ?? MAX_VERIFY_RUNS;

  if (!receipt || typeof receipt !== 'object') {
    return { schema: SCHEMA, verified: false, errors: ['receipt must be an object'], warnings };
  }
  if (receipt.schema !== 'mycelium-browser-job@1') {
    errors.push('schema must be mycelium-browser-job@1');
  }
  if (receipt.network !== false) errors.push('browser receipt must declare network=false');
  if (!Array.isArray(receipt.rows) || receipt.rows.length === 0) {
    errors.push('receipt has no rows');
  }

  const corpus = receipt.corpus || {};
  const dim = Number(corpus.dim);
  const train = Number(corpus.train);
  const queries = Number(corpus.queries);
  const seed = Number(corpus.seed);
  const runs = Number(receipt.runs ?? corpus.runs);
  const transform = corpus.transform ?? 'identity';
  const transformSeed = Number(corpus.transform_seed ?? 0);
  const outlierDims = Number(corpus.outlier_dims ?? 0);
  const outlierScale = Number(corpus.outlier_scale ?? 1);
  if (!Number.isInteger(dim) || dim <= 0 || dim % 8 !== 0) {
    errors.push('corpus.dim must be a positive multiple of 8');
  }
  if (!Number.isInteger(train) || train <= 0) errors.push('corpus.train must be a positive integer');
  if (!Number.isInteger(queries) || queries <= 0) {
    errors.push('corpus.queries must be a positive integer');
  }
  if (!Number.isInteger(seed)) errors.push('corpus.seed must be an integer');
  if (!Number.isInteger(runs) || runs < 1 || runs > maxRuns) {
    errors.push(`runs must be 1..${maxRuns} for trusted recomputation`);
  }
  if (corpus.runs !== undefined && Number(corpus.runs) !== runs) {
    errors.push('corpus.runs must match runs');
  }
  if (transform !== 'identity' && transform !== 'hadamard') {
    errors.push(`unsupported transform: ${transform}`);
  }
  if (!Number.isInteger(transformSeed) || transformSeed < 0 || transformSeed > 0xffffffff) {
    errors.push('corpus.transform_seed must be an unsigned 32-bit integer');
  }
  if (!Number.isInteger(outlierDims) || outlierDims < 0 || outlierDims > dim) {
    errors.push('corpus.outlier_dims must be an integer in [0, dim]');
  }
  if (!finite(outlierScale) || outlierScale <= 0) {
    errors.push('corpus.outlier_scale must be a positive finite number');
  }
  if (corpus.high_recall !== undefined && typeof corpus.high_recall !== 'boolean') {
    errors.push('corpus.high_recall must be a boolean');
  }
  if (errors.length) return { schema: SCHEMA, verified: false, errors, warnings };

  const highRecall = corpus.high_recall === true;
  const specs = sweepSpecs(dim, transform, transformSeed, { highRecall });
  const byLane = new Map(specs.map((spec) => [laneId(spec), spec]));
  const submitted = new Map();
  for (const row of receipt.rows) {
    const id = row?.lane_id;
    if (typeof id !== 'string') {
      errors.push('row has no lane_id');
      continue;
    }
    if (!byLane.has(id)) {
      errors.push(`${id}: unknown lane for dim ${dim}`);
      continue;
    }
    if (submitted.has(id)) {
      errors.push(`${id}: duplicate lane`);
      continue;
    }
    submitted.set(id, row);
  }
  if (errors.length) return { schema: SCHEMA, verified: false, errors, warnings };

  const aggregate = new Map();
  for (let run = 0; run < runs; run += 1) {
    const data = buildCorpus({
      dim,
      train,
      queries,
      seed: seed + run,
      outlierDims,
      outlierScale,
    });
    const truth = exactTopK(
      transformVectors(specs[0], data.train),
      transformVectors(specs[0], data.queries),
      10,
    );
    const rows = specs.map((spec) => evaluateLane(spec, data.train, data.queries, truth));
    const frontier = new Set(pareto(rows).map((row) => row.lane_id));
    for (const row of rows) {
      const entry = aggregate.get(row.lane_id) || {
        lane_id: row.lane_id,
        bytes: row.bytes,
        runs: 0,
        pareto_runs: 0,
        mse: 0,
        recall_at_10: 0,
      };
      entry.runs += 1;
      entry.pareto_runs += frontier.has(row.lane_id) ? 1 : 0;
      entry.mse += row.mse;
      entry.recall_at_10 += row.recall_at_10;
      aggregate.set(row.lane_id, entry);
    }
  }

  for (const [id, entry] of aggregate) {
    entry.mse /= entry.runs;
    entry.recall_at_10 /= entry.runs;
  }
  for (const [id, row] of submitted) compareRow(row, aggregate.get(id), errors);

  const expectedPareto = new Set(
    [...aggregate.values()].filter((row) => row.pareto_runs > 0).map((row) => row.lane_id),
  );
  const declaredPareto = new Set(Array.isArray(receipt.pareto_ids) ? receipt.pareto_ids : []);
  if (declaredPareto.size !== (receipt.pareto_ids || []).length) {
    errors.push('pareto_ids contains duplicates');
  }
  for (const id of declaredPareto) {
    if (!expectedPareto.has(id)) errors.push(`pareto_ids includes non-frontier lane ${id}`);
  }
  if (declaredPareto.size < expectedPareto.size) {
    warnings.push(
      `receipt declares ${declaredPareto.size} of ${expectedPareto.size} recomputed frontier lanes`,
    );
  }

  const best = [...aggregate.values()].reduce((left, right) =>
    right.bytes < left.bytes ? right : left,
  );
  if (receipt.best_bytes) {
    if (typeof receipt.best_bytes !== 'object' || Array.isArray(receipt.best_bytes)) {
      errors.push('best_bytes must be an object');
    } else {
      if (receipt.best_bytes.lane_id !== best.lane_id) {
        errors.push(`best_bytes ${receipt.best_bytes.lane_id} != recomputed ${best.lane_id}`);
      }
      if (receipt.best_bytes.bytes !== best.bytes) {
        errors.push(`best_bytes.bytes ${receipt.best_bytes.bytes} != recomputed ${best.bytes}`);
      }
    }
  }

  return {
    schema: SCHEMA,
    verified: errors.length === 0,
    task_id: receipt.task_id ?? null,
    receipt_schema: receipt.schema,
    runs,
    lanes_checked: submitted.size,
    lanes_expected: specs.length,
    coverage: submitted.size / specs.length,
    pareto_expected: expectedPareto.size,
    errors,
    warnings,
  };
}

function main() {
  const input = process.argv[2] || resolve(ROOT, 'labs/data/browser_receipt_example.json');
  const output =
    process.argv[3] || resolve(ROOT, 'labs/data/browser_receipt_verification.json');
  const receipt = JSON.parse(readFileSync(input, 'utf8'));
  const report = verifyReceipt(receipt);
  writeFileSync(output, `${JSON.stringify(report, null, 2)}\n`);
  console.log(JSON.stringify(report, null, 2));
  process.exitCode = report.verified ? 0 : 1;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
