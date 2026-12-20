import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdtempSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { pythonCommand } from './python-command.mjs';

const require = createRequire(import.meta.url);
const { MyceliumConnector } = require(
  '../integrations/vant/lib/connectors/mycelium.js'
);
const ROOT = fileURLToPath(new URL('..', import.meta.url));

function freePort() {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

async function waitForHealth(url, child, stderr) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (child.exitCode !== null) break;
    try {
      const response = await fetch(`${url}/health`);
      if (response.ok) return await response.json();
    } catch {
      // sidecar is still starting
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`sidecar did not become healthy\n${stderr}`);
}

test('the connector drives the real sidecar through collections and maintenance', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'mycelium-sidecar-live-'));
  const port = await freePort();
  const url = `http://127.0.0.1:${port}`;
  const child = spawn(
    pythonCommand(),
    [
      'integrations/vant/srv/mycelium-sidecar/main.py',
      '--path',
      join(dir, 'index.npz'),
      '--dim',
      '4',
      '--index',
      'flat',
      '--port',
      String(port)
    ],
    { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] }
  );
  let stderr = '';
  child.stderr.on('data', (chunk) => {
    stderr += chunk;
  });

  try {
    const health = await waitForHealth(url, child, stderr);
    assert.equal(health.contract, 2);

    const notes = new MyceliumConnector({
      url,
      collection: 'notes',
      embed: async (text) => (text === 'alpha' ? [1, 0, 0, 0] : [0, 1, 0, 0])
    });
    assert.equal((await notes.connect()).connected, true);
    const bulk = await notes.addBulk([
      { id: 'a', text: 'alpha', metadata: { kind: 'note' } },
      { id: 'b', text: 'beta', metadata: { kind: 'note' } }
    ]);
    assert.equal(bulk.indexed, 2);

    const hits = await notes.searchAsync('alpha', { topK: 2 });
    assert.equal(hits[0].id, 'a');
    const filtered = await notes.searchAsync('alpha', {
      topK: 2,
      where: { metadata: { kind: 'note' } }
    });
    assert.deepEqual(
      filtered.map((hit) => hit.id).sort(),
      ['a', 'b']
    );
    const explained = await notes.searchAsync('alpha', {
      topK: 1,
      explain: true
    });
    assert.equal(explained.results[0].id, 'a');
    assert.equal(typeof explained.candidates, 'number');
    assert.equal(typeof explained.plan.candidate_count, 'number');
    const batch = await notes.searchBatchAsync(
      ['alpha', [0, 1, 0, 0]],
      { topK: 2 }
    );
    assert.equal(batch.length, 2);
    assert.equal(batch[0][0].id, 'a');
    assert.equal(batch[1][0].id, 'b');
    const batchExplained = await notes.searchBatchAsync(['alpha'], {
      topK: 2,
      where: { metadata: { kind: 'note' } },
      explain: true
    });
    assert.equal(batchExplained.results.length, 1);
    assert.equal(batchExplained.plans.length, 1);
    assert.equal((await notes.getAsync('b')).payload.text, 'beta');
    assert.equal((await notes.countAsync({})), 2);
    const page = await notes.scanAsync({ prefix: 'a', limit: 1 });
    assert.equal(page.items[0].key, 'a');
    assert.equal(page.has_more, false);

    const applied = await notes.compareAndSetAsync({
      id: 'c',
      expected: '<absent>',
      vector: [0, 0, 1, 0],
      text: 'gamma'
    });
    assert.equal(applied.applied, true);
    const updated = await notes.updateAsync({
      id: 'c',
      merge_payload: { text: 'gamma-2' }
    });
    assert.equal(updated.ok, true);
    assert.equal((await notes.getAsync('c')).payload.text, 'gamma-2');

    const wide = new MyceliumConnector({
      url,
      collection: 'wide',
      embed: async () => [1, 1, 0, 0, 0, 0, 0, 0]
    });
    await wide.addAsync('w', 'wide', { kind: 'wide' });
    assert.equal((await wide.countAsync({})), 1);
    assert.equal((await notes.countAsync({})), 3);
    const localHits = await notes.searchAsync('wide', { topK: 5 });
    assert.deepEqual(
      localHits.map((hit) => hit.id).sort(),
      ['a', 'b', 'c']
    );
    assert.ok(!localHits.some((hit) => hit.id === 'w'));

    const admin = new MyceliumConnector({ url });
    await admin.flushAsync();
    const report = await admin.verifyAsync();
    assert.equal(report.ok, true);
    assert.deepEqual(
      report.collections.map((item) => item.name).sort(),
      ['default', 'notes', 'wide']
    );

    const doctor = spawnSync(
      process.execPath,
      [
        'integrations/vant/bin/mycelium-db.js',
        'doctor',
        '--url',
        url,
        '--collection',
        'notes',
        '--json'
      ],
      { cwd: ROOT, encoding: 'utf8' }
    );
    assert.equal(doctor.status, 0, doctor.stderr);
    const doctorBody = JSON.parse(doctor.stdout);
    assert.equal(doctorBody.dim, 4);
    assert.equal(doctorBody.collection, 'notes');
    assert.ok(doctorBody.collections.some((item) => item.name === 'wide'));

    const missing = spawnSync(
      process.execPath,
      [
        'integrations/vant/bin/mycelium-db.js',
        'doctor',
        '--url',
        url,
        '--collection',
        'nope',
        '--json'
      ],
      { cwd: ROOT, encoding: 'utf8' }
    );
    assert.equal(missing.status, 3);
    assert.match(missing.stderr, /no collection 'nope'/);

    const target = join(dir, 'backup.zip');
    await admin.backupAsync(target);
    assert.ok(statSync(target).size > 0);

    assert.equal(await notes.deleteAsync('a'), true);
    assert.equal((await notes.deletePrefixAsync('b')).deleted, 1);
    assert.equal((await notes.countAsync({})), 1);
    await notes.flushAsync();
  } finally {
    child.kill('SIGTERM');
    await new Promise((resolve) => {
      if (child.exitCode !== null) return resolve();
      child.once('exit', resolve);
      setTimeout(resolve, 2000);
    });
    rmSync(dir, { recursive: true, force: true });
    if (stderr && child.exitCode && child.exitCode !== 0) {
      process.stderr.write(stderr);
    }
  }
});
