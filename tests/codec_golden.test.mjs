import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const shared = require('../shared/codec-core');
const {
  MyceliumSnapshot,
  decodeE8Into,
  decodeInto,
  encodeE8BaseVector,
  encodeVector
} = require('../integrations/vant/lib/mycelium-snapshot');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const fixture = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'labs/data/codec_golden/packed_e8.json'), 'utf8')
);
const baseFixture = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'labs/data/codec_golden/packed_e8_base.json'), 'utf8')
);
const scalarFixture = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'labs/data/codec_golden/scalar_int8.json'), 'utf8')
);

test('golden fixture declares its schema', () => {
  assert.equal(fixture.schema, 'mycelium-codec-golden@1');
  assert.ok(fixture.cases.length > 0);
});

for (const golden of fixture.cases) {
  test(`${golden.name}: Node encodes the same bytes as Python`, () => {
    golden.vectors.forEach((vector, index) => {
      const code = encodeVector(Float32Array.from(vector), golden.manifest);
      assert.equal(code.toString('hex'), golden.codes_hex[index]);
    });
  });

  test(`${golden.name}: Node decodes the golden bytes exactly like Python`, () => {
    const { dim } = golden.manifest;
    golden.codes_hex.forEach((codeHex, index) => {
      const decoded = new Float32Array(dim);
      decodeE8Into(Buffer.from(codeHex, 'hex'), decoded, 0, golden.manifest);
      const hex = Buffer.from(
        decoded.buffer,
        decoded.byteOffset,
        decoded.byteLength
      ).toString('hex');
      assert.equal(hex, golden.decoded_hex[index]);
    });
  });
}

for (const golden of baseFixture.cases) {
  test(`${golden.name}: Node encodes the same base bytes as Python`, () => {
    golden.vectors.forEach((vector, index) => {
      const code = encodeE8BaseVector(Float32Array.from(vector), golden.manifest);
      assert.equal(code.toString('hex'), golden.codes_hex[index]);
    });
  });

  test(`${golden.name}: Node decodes the base golden bytes exactly like Python`, () => {
    const { dim } = golden.manifest;
    golden.codes_hex.forEach((codeHex, index) => {
      const decoded = new Float32Array(dim);
      decodeInto(Buffer.from(codeHex, 'hex'), decoded, 0, golden.manifest);
      const hex = Buffer.from(
        decoded.buffer,
        decoded.byteOffset,
        decoded.byteLength
      ).toString('hex');
      assert.equal(hex, golden.decoded_hex[index]);
    });
  });
}

for (const golden of scalarFixture.cases) {
  test(`${golden.name}: Node encodes the same scalar-int8 bytes as Python`, () => {
    const codec = shared.scalarInt8CodecFromManifest(golden.manifest);
    golden.vectors.forEach((vector, index) => {
      const code = Buffer.from(
        shared.encodeScalarInt8(codec, Float32Array.from(vector))
      ).toString('hex');
      assert.equal(code, golden.codes_hex[index]);
    });
  });

  test(`${golden.name}: Node decodes the scalar-int8 golden bytes exactly like Python`, () => {
    const codec = shared.scalarInt8CodecFromManifest(golden.manifest);
    golden.codes_hex.forEach((codeHex, index) => {
      const decoded = new Float32Array(codec.dim);
      shared.decodeScalarInt8Into(codec, Buffer.from(codeHex, 'hex'), decoded, 0);
      const hex = Buffer.from(
        decoded.buffer,
        decoded.byteOffset,
        decoded.byteLength
      ).toString('hex');
      assert.equal(hex, golden.decoded_hex[index]);
    });
  });
}

test('Node reads a packed-e8 portable snapshot', async () => {
  const snapshot = await MyceliumSnapshot.load(
    path.join(ROOT, 'labs/data/codec_golden/packed_e8_base.mycs')
  );
  assert.equal(snapshot.codec, 'packed-e8');
  assert.equal(snapshot.count, 6);
  const query = snapshot.matrix.slice(0, snapshot.dim);
  const hits = snapshot.search(query, 1);
  assert.equal(hits[0].id, 'base-0');
});

test('packed-e8 parity ties use coordinate order', () => {
  const manifest = {
    bits: 6,
    center: [
      -0.17127228, -0.18821374, -0.23607624, -0.34384781, 0.37987384,
      -0.01531301, 0.05366575, 0.20061696, 0.18205953, 0.34039187,
      0.0298589, -0.07850637, -0.23283164, 0.71761608, 0.17877959,
      0.30998117
    ],
    code_nbytes: 13,
    codec: 'packed-e8',
    count: 1,
    dim: 16,
    mask: 63,
    n_blocks: 2,
    offset: 32,
    scale: [0.09322962, 0.08459445]
  };
  const vector = Float32Array.from([
    0.70195073, -0.67346776, -0.9913941, 1.54633248, -0.01616583,
    0.07297734, 1.19423461, -0.98733407, 0.47246313, -0.65752804,
    0.5324204, 1.72874677, 0.63090682, -2.45550036, -0.88825029,
    -3.12282348
  ]);
  assert.equal(
    encodeE8BaseVector(vector, manifest).toString('hex'),
    'e986d15cc84e46caac55610a02'
  );
});
