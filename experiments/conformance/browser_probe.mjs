/**
 * Browser side of the Phase 0 conformance harness.
 *
 * Runs the same corpus through `web/public/js/lane-codec.mjs` (the module the browser
 * lane lab loads) and prints a canonical receipt. The MYCS3 framing is parsed
 * here only to recover the frozen manifest; the codec under test is the browser
 * module itself.
 *
 * Usage:
 *   node experiments/conformance/browser_probe.mjs <corpus.json>
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

import {
  encodeE8,
  decodeE8,
  encodeD4,
  decodeD4,
  encodeE8HP,
  decodeE8HP,
  encodeE8E8,
  decodeE8E8,
  e8HPCodecFromManifest,
  e8E8CodecFromManifest,
  laneId,
  exactTopK,
} from '../../web/public/js/lane-codec.mjs';

const SNAPSHOT_MAGIC = Buffer.from('MYCS3\n');

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

function manifestOf(file) {
  const raw = fs.readFileSync(file);
  if (!raw.subarray(0, SNAPSHOT_MAGIC.length).equals(SNAPSHOT_MAGIC)) {
    throw new Error(`not a MYCS3 snapshot: ${file}`);
  }
  const start = SNAPSHOT_MAGIC.length + 4;
  const length = raw.readUInt32LE(SNAPSHOT_MAGIC.length);
  return JSON.parse(zlib.inflateSync(raw.subarray(start, start + length)).toString('utf8'));
}

function e8Codec(manifest) {
  const dim = manifest.dim;
  return {
    codec: 'packed-residual-e8',
    dim,
    baseBits: manifest.base_bits,
    residualBits: manifest.residual_bits,
    blocks: dim / 8,
    baseCenter: Float64Array.from(manifest.base_center),
    baseScale: Float64Array.from(manifest.base_scale),
    limit: (1 << (manifest.base_bits - 1)) - 1,
    baseOffset: 1 << (manifest.base_bits - 1),
    residualOffset: 1 << (manifest.residual_bits - 1),
    residualLimit: (1 << (manifest.residual_bits - 1)) - 1,
    baseMask: (1 << manifest.base_bits) - 1,
    residualMask: (1 << manifest.residual_bits) - 1,
    baseNbytes: manifest.base_nbytes,
    residualNbytes: manifest.residual_nbytes,
    nbytes: manifest.code_nbytes,
  };
}

function d4Codec(manifest) {
  return {
    codec: 'packed-d4',
    dim: manifest.dim,
    bits: manifest.bits,
    blocks: manifest.n_blocks,
    center: Float64Array.from(manifest.center),
    scale: Float64Array.from(manifest.scale),
    limit: (1 << (manifest.bits - 1)) - 1,
    mask: (1 << manifest.bits) - 1,
    offset: 1 << (manifest.bits - 1),
    nbytes: manifest.code_nbytes,
  };
}

function decodedDigest(decoded, dim) {
  const bytes = Buffer.alloc(dim * 8);
  const hash = crypto.createHash('sha256');
  for (const vector of decoded) {
    for (let index = 0; index < dim; index += 1) {
      bytes.writeDoubleLE(vector[index], index * 8);
    }
    hash.update(bytes);
  }
  return hash.digest('hex');
}

function laneReceipt(corpus, name) {
  const meta = corpus.lanes[name];
  const manifest = manifestOf(path.join(corpus.goldenDir, meta.snapshot));
  let kernel;
  let codec;
  let encode;
  let decode;
  if (manifest.codec === 'packed-d4') {
    kernel = 'd4';
    codec = d4Codec(manifest);
    encode = (vector) => encodeD4(codec, vector);
    decode = (code) => decodeD4(codec, code);
  } else if (manifest.codec === 'packed-residual-e8') {
    kernel = 'e8';
    codec = e8Codec(manifest);
    encode = (vector) => encodeE8(codec, vector);
    decode = (code) => decodeE8(codec, code);
  } else if (manifest.codec === 'packed-residual-e8-hp') {
    kernel = 'e8-hp';
    codec = e8HPCodecFromManifest(manifest);
    encode = (vector) => encodeE8HP(codec, vector);
    decode = (code) => decodeE8HP(codec, code);
  } else if (manifest.codec === 'packed-residual-e8-e8') {
    kernel = 'e8-e8';
    codec = e8E8CodecFromManifest(manifest);
    encode = (vector) => encodeE8E8(codec, vector);
    decode = (code) => decodeE8E8(codec, code);
  } else {
    throw new Error(`unsupported conformance codec: ${manifest.codec}`);
  }
  const codes = corpus.vectors.map((vector) => Buffer.from(encode(vector)));
  const decoded = codes.map((code) => decode(new Uint8Array(code)));
  const spec = kernel === 'd4'
    ? { kernel, dim: manifest.dim, baseBits: manifest.bits, residualBits: 0 }
    : {
        kernel,
        dim: manifest.dim,
        baseBits: manifest.base_bits,
        residualBits: manifest.residual_bits,
      };
  return {
    count: corpus.vectors.length,
    dim: manifest.dim,
    codec: manifest.codec,
    code_nbytes: codec.nbytes,
    lane_id: laneId(spec),
    codes_sha256: sha256(Buffer.concat(codes)),
    decoded_sha256: decodedDigest(decoded, manifest.dim),
    top_k: exactTopK(decoded, corpus.queries, corpus.topK).map((indices) =>
      indices.map((index) => corpus.keys[index])
    ),
  };
}

const corpusPath = process.argv[2];
const corpus = JSON.parse(fs.readFileSync(corpusPath, 'utf8'));
corpus.goldenDir = path.dirname(corpusPath);
corpus.topK = Number(process.argv[3] || 3);
const lanes = {};
for (const name of Object.keys(corpus.lanes)) lanes[name] = laneReceipt(corpus, name);
process.stdout.write(JSON.stringify({ lanes }));
