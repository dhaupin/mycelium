import assert from 'node:assert/strict';
import test from 'node:test';

import { BenchError, runBench } from '../web/public/js/bench-core.mjs';

test('fixed seed produces the same fixed workload shape', async () => {
  const options = { workload: 'build', tier: 1_000, seed: 20261212, dim: 32, queries: 16, k: 10 };
  const first = await runBench(options);
  const second = await runBench(options);
  assert.equal(first.label, 'field');
  assert.equal(first.engine_path, 'browser-codec-index');
  assert.equal(first.network, false);
  assert.equal(first.verification, false);
  assert.equal(first.workload, second.workload);
  assert.equal(first.tier, second.tier);
  assert.equal(first.count, second.count);
  assert.equal(first.latency.count, second.latency.count);
  assert.equal(first.bytes_per_code, second.bytes_per_code);
  assert.equal(first.errors, 0);
});

test('1M rows fail closed with a typed memory error under a small budget', async () => {
  await assert.rejects(
    runBench({ workload: 'build', tier: 1_000_000, dim: 32, memoryBudgetMb: 64 }),
    (error) => error instanceof BenchError && error.code === 'memory_budget_exceeded',
  );
});

test('reports contain aggregate fields only', async () => {
  const report = await runBench({
    workload: 'search',
    tier: 1_000,
    seed: 7,
    dim: 32,
    queries: 4,
    k: 10,
    codeVersion: 'test-version',
  });
  assert.equal(report.code_version, 'test-version');
  const keys = Object.keys(report).join(' ');
  for (const forbidden of ['vectors', 'payloads', 'keys', 'user_agent', 'userAgent', 'ip_address']) {
    assert.equal(keys.includes(forbidden), false, forbidden);
  }
  assert.ok(report.latency.p50_ms != null);
  assert.ok(report.bytes_per_code > 0);
});
