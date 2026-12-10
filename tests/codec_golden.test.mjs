import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { decodeE8Into, encodeVector } = require('../integrations/vant/lib/mycelium-snapshot');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const fixture = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'labs/data/codec_golden/packed_e8.json'), 'utf8')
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
