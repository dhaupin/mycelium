import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const shared = require('../shared/codec-core');
const snapshot = require('../integrations/vant/lib/mycelium-snapshot');
const lane = await import('../web/public/js/lane-codec.mjs');

function trainSet(dim, count = 32) {
  const train = [];
  for (let row = 0; row < count; row += 1) {
    const vector = new Float64Array(dim);
    for (let index = 0; index < dim; index += 1) {
      vector[index] = Math.sin((row + 1) * (index + 3) * 0.17) + (row % 3) * 0.1;
    }
    train.push(vector);
  }
  return train;
}

function manifestFor(codec) {
  return {
    codec: 'packed-residual-e8',
    dim: codec.dim,
    base_bits: codec.baseBits,
    residual_bits: codec.residualBits,
    base_nbytes: codec.baseNbytes,
    residual_nbytes: codec.residualNbytes,
    code_nbytes: codec.nbytes,
    base_offset: codec.baseOffset,
    residual_offset: codec.residualOffset,
    base_center: Array.from(codec.baseCenter),
    base_scale: Array.from(codec.baseScale),
  };
}

test('both consumers expose the same shared codec functions', () => {
  assert.equal(snapshot.nearestE8, shared.nearestE8);
  assert.equal(snapshot.roundEven, shared.roundEven);
  assert.equal(snapshot.crc32, shared.crc32);
  assert.equal(typeof lane.fitE8, 'function');
  assert.equal(typeof lane.encodeE8, 'function');
  assert.equal(typeof lane.decodeE8, 'function');
  assert.equal(typeof shared.fitE8HP, 'function');
  assert.equal(typeof shared.fitE8E8, 'function');
  assert.equal(typeof lane.fitE8HP, 'function');
  assert.equal(typeof lane.fitE8E8, 'function');
  assert.equal(typeof lane.encodeE8HP, 'function');
  assert.equal(typeof lane.decodeE8HP, 'function');
  assert.equal(typeof lane.encodeE8E8, 'function');
  assert.equal(typeof lane.decodeE8E8, 'function');
  assert.equal(typeof lane.hadamardForward, 'function');
});

test('shared Hadamard signs and forward transform match the Python golden', () => {
  assert.deepEqual(
    Array.from(shared.hadamardSigns(16, 123)),
    [1, 1, 1, 1, 1, 1, -1, 1, -1, -1, 1, -1, 1, -1, 1, 1],
  );
  const vector = Float64Array.from({ length: 16 }, (_, index) => index / 10);
  const expected = [
    0.65, 0.75, -1.05, 0.45, -1.25, 0.25, 0.05, -1.45,
    0.15, -1.55, 1.25, 0.15, 1.05, 0.35, -0.65, 0.85,
  ];
  const forward = shared.hadamardForward(vector, 123);
  for (let index = 0; index < expected.length; index += 1) {
    assert.ok(Math.abs(forward[index] - expected[index]) < 1e-12);
  }
  const inverse = shared.hadamardInverse(forward, 123);
  for (let index = 0; index < vector.length; index += 1) {
    assert.ok(Math.abs(inverse[index] - vector[index]) < 1e-12);
  }
});

test('shared block Hadamard matches Python for non-power-of-two dimensions', () => {
  assert.equal(shared.hadamardBlockSize(72), 8);
  assert.equal(shared.hadamardBlockSize(384), 128);
  assert.deepEqual(
    Array.from(shared.hadamardSigns(64, 42)),
    [
      1, 1, -1, 1, 1, 1, 1, 1, -1, -1, 1, -1, 1, 1, -1, -1,
      1, 1, -1, 1, -1, -1, 1, 1, 1, -1, 1, -1, -1, -1, 1, 1,
      1, 1, -1, 1, -1, 1, -1, 1, 1, 1, 1, -1, 1, -1, -1, -1,
      -1, -1, 1, -1, 1, 1, -1, -1, -1, -1, 1, 1, 1, -1, 1, -1,
    ],
  );
  const vector = Float64Array.from({ length: 72 }, (_, index) => index / 72);
  const expected = [
    0.117851130198, -0.039283710066, -0.019641855033, 0.019641855033,
    -0.098209275165, -0.019641855033, 0.019641855033, 0.019641855033,
  ];
  const forward = shared.hadamardForward(vector, 42);
  for (let index = 0; index < expected.length; index += 1) {
    assert.ok(Math.abs(forward[index] - expected[index]) < 1e-12);
  }
  const inverse = shared.hadamardInverse(forward, 42);
  for (let index = 0; index < vector.length; index += 1) {
    assert.ok(Math.abs(inverse[index] - vector[index]) < 1e-12);
  }
});

for (const dim of [8, 16, 24, 32, 64, 72]) {
  for (const [baseBits, residualBits] of [[6, 5], [7, 3], [2, 2]]) {
    test(`Node and browser agree on d${dim} q${baseBits} r${residualBits}`, () => {
      const train = trainSet(dim);
      const codec = lane.fitE8(train, dim, baseBits, residualBits);
      const manifest = manifestFor(codec);
      for (const vector of train.slice(0, 4)) {
        const nodeCode = snapshot.encodeVector(vector, manifest);
        const browserCode = Buffer.from(lane.encodeE8(codec, vector));
        assert.equal(nodeCode.toString('hex'), browserCode.toString('hex'));

        const nodeDecoded = new Float64Array(dim);
        snapshot.decodeE8Into(nodeCode, nodeDecoded, 0, manifest);
        const browserDecoded = lane.decodeE8(codec, nodeCode);
        assert.deepEqual(Array.from(nodeDecoded), Array.from(browserDecoded));
      }
    });
  }
}

test('manifest code width must match the codec', () => {
  const base = {
    codec: 'packed-e8',
    dim: 64,
    bits: 6,
    n_blocks: 8,
    center: new Array(64).fill(0),
    scale: new Array(8).fill(1),
  };
  assert.equal(shared.e8BaseCodecFromManifest(base).nbytes, 49);
  assert.throws(
    () => shared.e8BaseCodecFromManifest({ ...base, code_nbytes: 1 }),
    /code_nbytes=1 but encodes 49/
  );
  assert.throws(
    () => shared.e8BaseCodecFromManifest({ ...base, n_blocks: 4, code_nbytes: 49 }),
    /n_blocks does not match dim/
  );

  const d4 = {
    codec: 'packed-d4',
    dim: 64,
    bits: 6,
    n_blocks: 16,
    center: new Array(64).fill(0),
    scale: new Array(16).fill(1),
  };
  assert.equal(shared.d4CodecFromManifest(d4).nbytes, 48);
  assert.throws(
    () => shared.d4CodecFromManifest({ ...d4, code_nbytes: 1 }),
    /code_nbytes=1 but encodes 48/
  );

  const residual = {
    codec: 'packed-residual-e8',
    dim: 64,
    base_bits: 6,
    residual_bits: 5,
    base_nbytes: 49,
    residual_nbytes: 40,
    code_nbytes: 93,
    base_offset: 32,
    residual_offset: 16,
    base_center: new Array(64).fill(0),
    base_scale: new Array(8).fill(1),
  };
  assert.equal(shared.e8CodecFromManifest(residual).nbytes, 93);
  assert.throws(
    () => shared.e8CodecFromManifest({ ...residual, code_nbytes: 1 }),
    /code_nbytes=1 but encodes 93/
  );
  assert.throws(
    () => shared.e8CodecFromManifest({ ...residual, residual_nbytes: 1 }),
    /invalid code width/
  );
});

test('a residual code with a non-finite scale is rejected in every consumer', () => {
  const train = trainSet(64);
  const codecs = [
    ['packed-residual-e8', lane.fitE8(train, 64, 6, 5), lane.encodeE8, lane.decodeE8],
    ['packed-residual-e8-hp', lane.fitE8HP(train, 64, 6, 12), lane.encodeE8HP, lane.decodeE8HP],
    ['packed-residual-e8-e8', lane.fitE8E8(train, 64, 6, 5), lane.encodeE8E8, lane.decodeE8E8],
  ];
  for (const [name, codec, encode, decode] of codecs) {
    const good = decode(codec, encode(codec, train[0]));
    assert.ok(good.every(Number.isFinite), `${name} valid code is finite`);
    const corrupt = new Uint8Array(codec.nbytes).fill(0xff);
    assert.throws(() => decode(codec, corrupt), /finite/, `${name} all-ones`);
  }
});
