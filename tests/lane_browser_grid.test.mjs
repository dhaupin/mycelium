import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { pythonCommand } from './python-command.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SCRIPT = path.join(ROOT, 'experiments', 'lane_browser_conformance.mjs');

const PYTHON_GENERATOR = String.raw`
import json
import sys
from pathlib import Path

import numpy as np
from mycelium.lane_lab import generate_specs

dims = (64, 128, 384, 768)
fit_count = 16
probe_count = 2
rng = np.random.default_rng(20261215)
corpora = {}
cases = []
for dim in dims:
    data = rng.normal(0.0, 1.0, (fit_count + probe_count, dim)).astype(np.float32)
    fit = data[:fit_count]
    probes = data[fit_count:]
    corpora[str(dim)] = {"fit": fit.tolist(), "probes": probes.tolist()}
    for lane in generate_specs(dim):
        codec = lane.make_codec()
        codec.fit(fit.astype(float))
        codes = [
            codec.encode(np.asarray(vector, dtype=np.float32).astype(float))
            for vector in probes
        ]
        cases.append({
            "name": lane.lane_id(),
            "lane_id": lane.lane_id(),
            "dim": dim,
            "kernel": lane.kernel,
            "base_bits": lane.base_bits,
            "residual_bits": lane.residual_bits,
            "codes_hex": [code.hex() for code in codes],
            "decoded_hex": [
                codec.decode(code).astype("<f4").tobytes().hex()
                for code in codes
            ],
        })
payload = {
    "schema": "mycelium-browser-grid@1",
    "dims": list(dims),
    "fit_count": fit_count,
    "probe_count": probe_count,
    "corpora": corpora,
    "cases": cases,
}
Path(sys.argv[1]).write_text(json.dumps(payload), encoding="utf-8")
`;

function fixtureFixture(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'lane-browser-grid-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const fixturePath = path.join(directory, 'fixture.json');
  const generated = spawnSync(pythonCommand(), ['-c', PYTHON_GENERATOR, fixturePath], {
    cwd: ROOT,
    encoding: 'utf8',
    timeout: 120000,
  });
  assert.equal(generated.status, 0, generated.stderr || generated.stdout);
  return { directory, fixturePath };
}

function runConformance(fixturePath) {
  const result = spawnSync(
    process.execPath,
    [SCRIPT, '--fixture', fixturePath, '--json'],
    { cwd: ROOT, encoding: 'utf8', timeout: 120000 },
  );
  return {
    status: result.status,
    stdout: result.stdout,
    stderr: result.stderr,
    summary: result.stdout.trim() ? JSON.parse(result.stdout) : {},
  };
}

test('browser lane path matches Python across the full LaneSpec grid', (t) => {
  const { fixturePath } = fixtureFixture(t);
  const { status, summary, stderr } = runConformance(fixturePath);
  assert.equal(status, 0, stderr || JSON.stringify(summary));
  assert.equal(summary.schema, 'mycelium-browser-grid-conformance@1');
  assert.equal(summary.runtime, 'browser-lane-codec');
  assert.equal(summary.cases, 224);
  assert.equal(summary.probes, 448);
  assert.equal(summary.checks, 224 * (1 + 3 * 2));
  assert.equal(summary.passed, summary.checks);
  assert.equal(summary.failed, 0);
  assert.deepEqual(summary.errors, []);
  assert.deepEqual(summary.by_kernel, { d4: 28, e8: 196 });
  assert.deepEqual(summary.dims, [64, 128, 384, 768]);
});

test('browser lane conformance catches tampered expected bytes', (t) => {
  const { fixturePath, directory } = fixtureFixture(t);
  const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
  const original = fixture.cases[0].codes_hex[0];
  fixture.cases[0].codes_hex[0] = (original[0] !== '0' ? '0' : '1') + original.slice(1);
  const tamperedPath = path.join(directory, 'tampered.json');
  fs.writeFileSync(tamperedPath, JSON.stringify(fixture), 'utf8');
  const { status, summary } = runConformance(tamperedPath);
  assert.equal(status, 1);
  assert.ok(summary.failed >= 1);
  assert.equal(summary.passed + summary.failed, summary.checks);
  assert.ok(summary.errors.some((error) => error.includes('encode')));
});
