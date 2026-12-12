import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { pythonCommand } from './python-command.mjs';

const require = createRequire(import.meta.url);
const { RemoteMycs4, HttpRangeSource } = require('../integrations/vant/lib/mycelium-range');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PYTHON = `
import json
import sys
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB
from mycelium.portable_reader import load_portable

db_path, output, summary = map(Path, sys.argv[1:4])
db = MyceliumDB.open(db_path, dim=8, compact=True, auto_flush=False)
rng = np.random.default_rng(71)
for index in range(12):
    db.put(
        f"remote-{index:03d}",
        rng.normal(size=8),
        {"index": index, "label": f"row {index}"},
    )
db.close()
with MyceliumDB.open(db_path, readonly=True) as reader:
    reader.export_portable(output, format="mycs4")
snapshot = load_portable(output)
summary.write_text(json.dumps({
    "keys": snapshot.keys(),
    "payloads": snapshot.payloads,
    "codes_hex": [code.hex() for code in snapshot.codes],
}))
`;

function buildFixture() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycs4-range-'));
  const dbPath = path.join(directory, 'db.myc');
  const output = path.join(directory, 'snap.mycs4');
  const summaryPath = path.join(directory, 'summary.json');
  const result = spawnSync(
    pythonCommand(),
    ['-c', PYTHON, dbPath, output, summaryPath],
    { cwd: ROOT, encoding: 'utf8' }
  );
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return {
    data: fs.readFileSync(output),
    expected: JSON.parse(fs.readFileSync(summaryPath, 'utf8'))
  };
}

function startServer(data) {
  const state = { etag: '"v1"', ignoreRange: false, requests: [] };
  const server = http.createServer((request, response) => {
    if (request.method === 'OPTIONS') {
      response.writeHead(204, {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': 'Range, If-Match',
        'Access-Control-Expose-Headers': 'Content-Range, ETag'
      });
      response.end();
      return;
    }
    response.setHeader('Access-Control-Allow-Origin', '*');
    response.setHeader('Access-Control-Expose-Headers', 'Content-Range, ETag');
    response.setHeader('ETag', state.etag);
    if (request.method === 'HEAD') {
      response.setHeader('Content-Length', data.length);
      response.end();
      return;
    }
    const range = request.headers.range;
    state.requests.push({
      range,
      ifMatch: request.headers['if-match'],
      authorization: request.headers.authorization
    });
    if (!range || state.ignoreRange) {
      response.writeHead(200, { 'Content-Length': data.length });
      response.end(data);
      return;
    }
    const match = /^bytes=(\d+)-(\d+)$/.exec(range);
    if (!match) {
      response.writeHead(416);
      response.end();
      return;
    }
    const start = Number(match[1]);
    const end = Number(match[2]);
    const body = data.subarray(start, end + 1);
    response.writeHead(206, {
      'Content-Length': body.length,
      'Content-Range': `bytes ${start}-${end}/${data.length}`
    });
    response.end(body);
  });
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      resolve({ server, state, url: `http://127.0.0.1:${server.address().port}/snap.mycs4` });
    });
  });
}

test('browser/Node range reader fetches one record with bounded requests', async () => {
  const { data, expected } = buildFixture();
  const { server, state, url } = await startServer(data);
  try {
    const snapshot = await RemoteMycs4.open(url);
    assert.equal(snapshot.count, expected.keys.length);
    assert.equal(snapshot.dim, 8);
    const record = await snapshot.record(3);
    assert.equal(record.key, expected.keys[3]);
    assert.deepEqual(record.payload, expected.payloads[3]);
    assert.equal(Buffer.from(record.code).toString('hex'), expected.codes_hex[3]);
    const stats = snapshot.stats();
    assert.ok(stats.bytesRead < data.length);
    assert.ok(stats.requests >= 5);
    assert.ok(stats.ranges.every((item) => item.length < data.length));
    assert.ok(state.requests.every((item) => item.range));
    assert.ok(state.requests.some((item) => item.ifMatch === '"v1"'));
  } finally {
    server.close();
  }
});

test('browser/Node range reader fails closed on ignored ranges and ETag changes', async () => {
  const { data } = buildFixture();
  const first = await startServer(data);
  try {
    first.state.ignoreRange = true;
    const source = new HttpRangeSource(first.url);
    await assert.rejects(() => source.read(0, 64), /ignored the Range/);
  } finally {
    first.server.close();
  }

  const second = await startServer(data);
  try {
    const source = new HttpRangeSource(second.url);
    await source.size();
    second.state.etag = '"v2"';
    await assert.rejects(() => source.read(0, 64), /ETag changed/);
  } finally {
    second.server.close();
  }
});

test('browser/Node range reader sends a bearer token and keeps explicit headers', async () => {
  const { data } = buildFixture();
  const first = await startServer(data);
  try {
    const snapshot = await RemoteMycs4.open(first.url, { token: 'secret' });
    await snapshot.record(0);
    assert.ok(first.state.requests.length > 0);
    assert.ok(
      first.state.requests.every((item) => item.authorization === 'Bearer secret')
    );
  } finally {
    first.server.close();
  }

  const second = await startServer(data);
  try {
    const snapshot = await RemoteMycs4.open(second.url, {
      token: 'secret',
      headers: { Authorization: 'Bearer explicit' }
    });
    await snapshot.record(0);
    assert.ok(
      second.state.requests.every((item) => item.authorization === 'Bearer explicit')
    );
  } finally {
    second.server.close();
  }
});

test('browser/Node range reader verifies every section on request', async () => {
  const { data, expected } = buildFixture();
  const { server, url } = await startServer(data);
  try {
    const snapshot = await RemoteMycs4.open(url);
    const record = await snapshot.record(0, { verify: true });
    assert.equal(record.key, expected.keys[0]);
    assert.deepEqual(record.payload, expected.payloads[0]);
  } finally {
    server.close();
  }
});
