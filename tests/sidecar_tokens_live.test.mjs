import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdtempSync, rmSync } from 'node:fs';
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
      // still starting
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`sidecar did not become healthy\n${stderr}`);
}

test('scoped tokens gate writes, reads, and admin routes over the wire', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'mycelium-tokens-live-'));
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
      '--port',
      String(port),
      '--tokens',
      JSON.stringify([
        { token: 'read-token', role: 'read' },
        { token: 'write-token', role: 'write' },
        { token: 'admin-token', role: 'admin' }
      ])
    ],
    { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] }
  );
  let stderr = '';
  child.stderr.on('data', (chunk) => {
    stderr += chunk;
  });
  try {
    await waitForHealth(url, child, stderr);
    const reader = new MyceliumConnector({
      url,
      token: 'read-token',
      embed: async () => [1, 0, 0, 0]
    });
    const health = await reader.connect();
    assert.equal(health.connected, true);
    assert.equal(health.role, 'read');

    await assert.rejects(
      () => reader.addAsync('a', 'alpha'),
      (error) => error.code === 'MYCELIUM_FORBIDDEN'
    );
    await assert.rejects(
      () => reader.deleteAsync('a'),
      (error) => error.code === 'MYCELIUM_FORBIDDEN'
    );

    const writer = new MyceliumConnector({
      url,
      token: 'write-token',
      embed: async () => [1, 0, 0, 0]
    });
    const writerHealth = await writer.connect();
    assert.equal(
      writerHealth.role,
      'write',
      JSON.stringify(writerHealth) + '\n' + stderr
    );
    await writer.addAsync('a', 'alpha');
    assert.equal((await writer.searchAsync('alpha', { topK: 1 }))[0].id, 'a');
    const readerBatch = await reader.searchBatchAsync(['alpha'], { topK: 1 });
    assert.equal(Array.isArray(readerBatch), true);
    assert.equal(readerBatch[0][0].id, 'a');
    await assert.rejects(
      () => writer.flushAsync(),
      (error) => error.code === 'MYCELIUM_FORBIDDEN'
    );

    const admin = new MyceliumConnector({ url, token: 'admin-token' });
    assert.equal((await admin.connect()).role, 'admin');
    assert.equal((await admin.flushAsync()).ok, true);
  } finally {
    child.kill('SIGTERM');
    await new Promise((resolve) => {
      if (child.exitCode !== null) return resolve();
      child.once('exit', resolve);
      setTimeout(resolve, 2000);
    });
    rmSync(dir, { recursive: true, force: true });
  }
});
