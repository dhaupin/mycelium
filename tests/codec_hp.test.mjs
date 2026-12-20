import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const codecCore = require('../shared/codec-core');
const {
  MyceliumSnapshot,
  canonicalJson,
  decodeInto,
  encodeVector,
  validateCodecDescriptor
} = require('../integrations/vant/lib/mycelium-snapshot');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURES = [
  {
    codec: 'packed-residual-e8-hp',
    mode: 'scalar',
    parser: codecCore.e8HPCodecFromManifest,
    data: JSON.parse(
      fs.readFileSync(
        path.join(ROOT, 'labs/data/codec_golden/packed_residual_e8_hp.json'),
        'utf8'
      )
    )
  },
  {
    codec: 'packed-residual-e8-e8',
    mode: 'e8',
    parser: codecCore.e8E8CodecFromManifest,
    data: JSON.parse(
      fs.readFileSync(
        path.join(ROOT, 'labs/data/codec_golden/packed_residual_e8_e8.json'),
        'utf8'
      )
    )
  }
];

function scratch(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-codec-hp-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

function decodedHex(code, manifest) {
  const dim = Number(manifest.dim);
  const out = new Float32Array(dim);
  decodeInto(code, out, 0, manifest);
  return Buffer.from(out.buffer, out.byteOffset, out.byteLength).toString('hex');
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

for (const fixture of FIXTURES) {
  test(`${fixture.codec}: fixture declares expected schema and codec`, () => {
    assert.equal(fixture.data.schema, 'mycelium-codec-golden@1');
    assert.ok(fixture.data.cases.length >= 6);
    for (const golden of fixture.data.cases) {
      assert.equal(golden.manifest.codec, fixture.codec);
      assert.equal(golden.manifest.residual_mode, fixture.mode);
      const parsed = fixture.parser(golden.manifest);
      assert.equal(parsed.codec, fixture.codec);
      assert.equal(parsed.nbytes, golden.manifest.code_nbytes);
    }
  });

  for (const golden of fixture.data.cases) {
    test(`${golden.name}: Node encodes and decodes the same bytes as Python`, () => {
      golden.vectors.forEach((vector, index) => {
        const code = Buffer.from(encodeVector(Float64Array.from(vector), golden.manifest));
        assert.equal(code.length, golden.manifest.code_nbytes);
        assert.equal(code.toString('hex'), golden.codes_hex[index]);
        const codeBytes = Buffer.from(golden.codes_hex[index], 'hex');
        assert.equal(decodedHex(codeBytes, golden.manifest), golden.decoded_hex[index]);
      });
    });
  }
}

test('high-precision manifests fail closed on invalid fields', () => {
  const base = clone(FIXTURES[0].data.cases[0].manifest);
  const cases = [
    [{ residual_mode: 'e8' }, /invalid residual_mode/],
    [{ residual_bits: 17 }, /invalid bits/],
    [{ residual_bits: 1 }, /invalid bits/],
    [{ base_bits: 9 }, /invalid bits/],
    [{ base_nbytes: base.base_nbytes + 1 }, /invalid code width/],
    [{ residual_nbytes: base.residual_nbytes + 1 }, /invalid code width/],
    [{ code_nbytes: base.code_nbytes + 1 }, /declares code_nbytes/],
    [{ n_blocks: base.n_blocks + 1 }, /n_blocks does not match/],
    [{ base_offset: 1 }, /invalid offsets/],
    [{ residual_offset: 1 }, /invalid offsets/],
    [{ base_mask: 1 }, /invalid masks/],
    [{ residual_mask: 1 }, /invalid masks/],
    [{ base_center: base.base_center.slice(1) }, /invalid decode parameters/],
    [{ base_scale: base.base_scale.slice(1) }, /invalid decode parameters/],
    [{ base_center: base.base_center.map((value, index) => (index === 0 ? null : value)) }, /base_center must be finite/],
    [{ base_scale: base.base_scale.map(() => 0) }, /base_scale is invalid/],
    [{ dim: 12 }, /invalid dim/],
    [{ residual_mode: undefined }, /invalid residual_mode/]
  ];
  for (const [patch, pattern] of cases) {
    const manifest = { ...clone(base), ...patch };
    assert.throws(() => codecCore.e8HPCodecFromManifest(manifest), pattern);
  }
  const withoutCenter = clone(base);
  delete withoutCenter.base_center;
  assert.throws(() => codecCore.e8HPCodecFromManifest(withoutCenter), /missing decode parameters/);
  const e8Manifest = clone(FIXTURES[1].data.cases[0].manifest);
  assert.throws(() => codecCore.e8E8CodecFromManifest({ ...e8Manifest, residual_mode: 'scalar' }), /invalid residual_mode/);
});

test('high-precision encoders reject non-finite input and decoders reject wrong widths', () => {
  for (const fixture of FIXTURES) {
    const golden = fixture.data.cases[0];
    const manifest = golden.manifest;
    const vector = Float64Array.from(golden.vectors[0]);
    vector[0] = Number.NaN;
    assert.throws(() => encodeVector(vector, manifest), /non-finite/);
    const short = Buffer.from(golden.codes_hex[0], 'hex').subarray(1);
    assert.throws(() => decodedHex(short, manifest), /code must be/);
    const long = Buffer.concat([Buffer.from(golden.codes_hex[0], 'hex'), Buffer.from([0])]);
    assert.throws(() => decodedHex(long, manifest), /code must be/);
    assert.throws(
      () => encodeVector(Float64Array.from(golden.vectors[0].slice(1)), manifest),
      /vector must be|expects a/
    );
  }
});

test('MYCS4-style codec descriptors validate for high-precision codecs', () => {
  for (const fixture of FIXTURES) {
    const golden = fixture.data.cases[0];
    const manifest = golden.manifest;
    const params = {
      base_bits: manifest.base_bits,
      residual_bits: manifest.residual_bits,
      residual_mode: manifest.residual_mode,
      n_blocks: manifest.n_blocks,
      base_nbytes: manifest.base_nbytes,
      residual_nbytes: manifest.residual_nbytes,
      code_nbytes: manifest.code_nbytes,
      base_offset: manifest.base_offset,
      residual_offset: manifest.residual_offset,
      base_mask: manifest.base_mask,
      residual_mask: manifest.residual_mask,
      dim: manifest.dim
    };
    const descriptor = {
      id: fixture.codec,
      version: 1,
      params,
      digest: crypto.createHash('sha256').update(canonicalJson(params), 'utf8').digest('hex')
    };
    validateCodecDescriptor({ ...manifest, codec_descriptor: descriptor });
    const mismatched = {
      ...manifest,
      residual_mode: manifest.residual_mode === 'scalar' ? 'e8' : 'scalar',
      codec_descriptor: clone(descriptor)
    };
    assert.throws(() => validateCodecDescriptor(mismatched), /residual_mode disagrees/);
  }
});

test('Node creates, saves, loads, and searches high-precision snapshots', async (t) => {
  const directory = scratch(t);
  for (const fixture of FIXTURES) {
    const records = Array.from({ length: 5 }, (_, index) => ({
      key: `k${index}`,
      vector: Array.from({ length: 24 }, (_, coord) =>
        Math.sin((index + 1) * (coord + 3)) + (coord === 0 ? index * 3 : 0)
      ),
      payload: { index }
    }));
    const snapshot = MyceliumSnapshot.create(24, records, {
      codec: fixture.codec,
      base_bits: 6,
      residual_bits: 12
    });
    assert.equal(snapshot.codec, fixture.codec);
    assert.equal(snapshot.manifest.residual_mode, fixture.mode);
    assert.equal(snapshot.manifest.base_bits, 6);
    assert.equal(snapshot.manifest.residual_bits, 12);
    assert.equal(snapshot.codeNbytes, snapshot.manifest.code_nbytes);
    const file = path.join(directory, `${fixture.codec}.mycs`);
    snapshot.save(file, { fsync: false });
    const loaded = await MyceliumSnapshot.load(file);
    assert.equal(loaded.codec, fixture.codec);
    assert.equal(loaded.count, records.length);
    assert.deepEqual(loaded.keys, records.map((record) => record.key));
    assert.deepEqual(loaded.payloads, records.map((record) => record.payload));
    assert.deepEqual(Buffer.from(loaded.codes), Buffer.from(snapshot.codes));
    assert.deepEqual(Array.from(loaded.matrix), Array.from(snapshot.matrix));
    const hits = loaded.search(Float64Array.from(records[0].vector), 1);
    assert.equal(hits[0].id, 'k0');
  }
});

test('Node rejects unsupported high-precision dimensions and bit depths', () => {
  const records = [{ key: 'a', vector: [0, 1, 2, 3, 4, 5, 6, 7] }];
  assert.throws(
    () => MyceliumSnapshot.create(12, records, { codec: 'packed-residual-e8-hp' }),
    /multiple of 8/
  );
  assert.throws(
    () =>
      MyceliumSnapshot.create(8, records, {
        codec: 'packed-residual-e8-hp',
        residual_bits: 17
      }),
    /residual_bits must be between 2 and 16/
  );
  assert.throws(
    () =>
      MyceliumSnapshot.create(8, records, {
        codec: 'packed-residual-e8-e8',
        base_bits: 9
      }),
    /base_bits must be between 2 and 8/
  );
});

test('Node CLI init, put, search, and compact support high-precision codecs', async (t) => {
  const directory = scratch(t);
  const bin = path.join(ROOT, 'integrations/vant/bin/mycelium-db.js');
  const run = (args) => {
    const result = spawnSync(process.execPath, [bin, ...args], {
      cwd: ROOT,
      encoding: 'utf8'
    });
    return { status: result.status, stdout: result.stdout, stderr: result.stderr };
  };
  for (const [codec, mode] of [
    ['packed-residual-e8-hp', 'scalar'],
    ['packed-residual-e8-e8', 'e8']
  ]) {
    const file = path.join(directory, `${codec}.mycs`);
    const created = run(['init', file, '--dim', '24', '--codec', codec, '--json']);
    assert.equal(created.status, 0, created.stderr);
    const createdJson = JSON.parse(created.stdout);
    assert.equal(createdJson.codec, codec);
    const vector = JSON.stringify(Array.from({ length: 24 }, (_, index) => index / 10));
    const put = run([
      'put', file, '--key', 'a', '--vector', vector, '--payload', '{"g":1}', '--json'
    ]);
    assert.equal(put.status, 0, put.stderr);
    const inspect = run(['inspect', file, '--json']);
    assert.equal(inspect.status, 0, inspect.stderr);
    const inspected = JSON.parse(inspect.stdout);
    assert.equal(inspected.codec, codec);
    assert.equal(inspected.base_bits, 6);
    assert.equal(inspected.residual_bits, 10);
    const search = run([
      'search', file, '--vector', vector, '--k', '1', '--where', '{"g":1}', '--json'
    ]);
    assert.equal(search.status, 0, search.stderr);
    assert.equal(JSON.parse(search.stdout).results[0].key, 'a');
    const compact = run(['compact', file, '--json']);
    assert.equal(compact.status, 0, compact.stderr);
    const loaded = await MyceliumSnapshot.load(file);
    assert.equal(loaded.codec, codec);
    assert.equal(loaded.manifest.residual_mode, mode);
  }
});
