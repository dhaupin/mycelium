import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { pythonCommand } from './python-command.mjs';

const require = createRequire(import.meta.url);
const { PayloadIndex } = require('../integrations/vant/lib/payload-index');
const {
  MyceliumSnapshot,
  canonicalJson,
  normalizeCodecId,
  parseMycs4,
  readMycs4Record,
  validateCodecDescriptor
} = require('../integrations/vant/lib/mycelium-snapshot');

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
rng = np.random.default_rng(46)
for index in range(16):
    db.put(
        f"key-{index:03d}",
        rng.normal(size=8),
        {"index": index, "label": f"row {index}"},
    )
db.build_payload_index()
db.close()
with MyceliumDB.open(db_path, readonly=True) as reader:
    reader.export_portable(output, format="mycs4")
snapshot = load_portable(output)
summary.write_text(json.dumps({
    "keys": snapshot.keys(),
    "payloads": snapshot.payloads,
    "codes_hex": [code.hex() for code in snapshot.codes],
    "vector0": snapshot.vectors[0].tolist(),
}))
`;

test('Node reads a Python MYCS4 snapshot and one record', async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycs4-node-'));
  const dbPath = path.join(directory, 'db.myc');
  const output = path.join(directory, 'snap.mycs4');
  const summaryPath = path.join(directory, 'summary.json');
  const result = spawnSync(
    pythonCommand(),
    ['-c', PYTHON, dbPath, output, summaryPath],
    { cwd: ROOT, encoding: 'utf8' }
  );
  assert.equal(result.status, 0, result.stderr || result.stdout);
  const expected = JSON.parse(fs.readFileSync(summaryPath, 'utf8'));

  const snapshot = await MyceliumSnapshot.load(output);
  assert.equal(snapshot.format, 'MYCS4');
  assert.equal(snapshot.checksum, 'crc32+sha256');
  assert.equal(snapshot.count, expected.keys.length);
  assert.deepEqual(snapshot.keys, expected.keys);
  assert.deepEqual(snapshot.payloads, expected.payloads);
  assert.equal(snapshot.codes.toString('hex'), expected.codes_hex.join(''));

  const hits = snapshot.search(expected.vector0, 1);
  assert.equal(hits[0].id, 'key-000');

  const record = readMycs4Record(fs.readFileSync(output), 3);
  assert.equal(record.key, expected.keys[3]);
  assert.deepEqual(record.payload, expected.payloads[3]);
  assert.equal(record.code.toString('hex'), expected.codes_hex[3]);

  const parsed = parseMycs4(fs.readFileSync(output));
  assert.equal(parsed.manifest.version, 4);
  assert.equal(parsed.manifest.content_hash.length, 64);
  assert.ok(parsed.payloadIndex);
  const index = PayloadIndex.fromBinary(snapshot.keys, parsed.payloadIndex);
  assert.deepEqual([...index.lookup('label', 'row 3')], ['key-003']);
  assert.deepEqual([...index.ordered('index', '$gte', 14)].sort(), [
    'key-014',
    'key-015'
  ]);
});

test('Node rejects a mutated MYCS4 section', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycs4-bad-'));
  const dbPath = path.join(directory, 'db.myc');
  const output = path.join(directory, 'snap.mycs4');
  const summaryPath = path.join(directory, 'summary.json');
  const result = spawnSync(
    pythonCommand(),
    ['-c', PYTHON, dbPath, output, summaryPath],
    { cwd: ROOT, encoding: 'utf8' }
  );
  assert.equal(result.status, 0, result.stderr || result.stdout);
  const raw = fs.readFileSync(output);
  const parsed = parseMycs4(raw);
  const codes = parsed.sections.get(5);
  const changed = Buffer.from(raw);
  changed[codes.offset] ^= 0x01;
  assert.throws(() => parseMycs4(changed), /section 5 checksum/);

  const reserved = Buffer.from(raw);
  reserved[62] ^= 0x01;
  assert.throws(() => parseMycs4(reserved), /reserved/);
});

test('Node validates and rejects codec descriptors', () => {
  const params = {
    dim: 8,
    code_nbytes: 93,
    base_bits: 6,
    residual_bits: 5,
    n_blocks: 1
  };
  const digest = crypto
    .createHash('sha256')
    .update(canonicalJson(params), 'utf8')
    .digest('hex');
  const manifest = {
    codec: 'packed-residual-e8',
    dim: 8,
    code_nbytes: 93,
    codec_descriptor: {
      id: 'packed-residual-e8',
      version: 1,
      params,
      digest
    }
  };
  assert.equal(
    validateCodecDescriptor(manifest).id,
    'packed-residual-e8'
  );
  assert.equal(normalizeCodecId('e8_residual'), 'packed-residual-e8');
  assert.throws(() => normalizeCodecId('nope'), /unknown mycelium codec/);
  assert.throws(
    () =>
      validateCodecDescriptor({
        ...manifest,
        codec_descriptor: { ...manifest.codec_descriptor, id: 'nope' }
      }),
    /unknown mycelium codec/
  );
  assert.throws(
    () =>
      validateCodecDescriptor({
        ...manifest,
        codec_descriptor: {
          ...manifest.codec_descriptor,
          digest: '0'.repeat(64)
        }
      }),
    /digest mismatch/
  );
  assert.throws(
    () => validateCodecDescriptor({ ...manifest, codec: 'scalar-int8' }),
    /disagrees/
  );
  assert.throws(
    () => validateCodecDescriptor({ ...manifest, dim: 9 }),
    /dim disagrees/
  );
});
