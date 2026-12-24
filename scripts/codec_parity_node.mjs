// Node/browser side of the codec parity gate.
// Usage: node scripts/codec_parity_node.mjs --fixture PATH [--fixture PATH...]
// It emits one JSON object on stdout and never runs a fixture command or URL.

import fs from 'node:fs';
import nodePath from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const shared = require('../shared/codec-core.js');

const TOLERANCE = 1e-5;

const DISPATCH = {
  'packed-d4': {
    parse: shared.d4CodecFromManifest,
    encode: shared.encodeD4,
    decodeInto: shared.decodeD4Into,
  },
  'packed-e8': {
    parse: shared.e8BaseCodecFromManifest,
    encode: shared.encodeE8Base,
    decodeInto: shared.decodeE8BaseInto,
  },
  'packed-residual-e8': {
    parse: shared.e8CodecFromManifest,
    encode: shared.encodeE8,
    decodeInto: shared.decodeE8Into,
  },
  'packed-residual-e8-hp': {
    parse: shared.e8HPCodecFromManifest,
    encode: shared.encodeE8HP,
    decodeInto: shared.decodeE8HPInto,
  },
  'packed-residual-e8-e8': {
    parse: shared.e8E8CodecFromManifest,
    encode: shared.encodeE8E8,
    decodeInto: shared.decodeE8E8Into,
  },
  'scalar-int8': {
    parse: shared.scalarInt8CodecFromManifest,
    encode: shared.encodeScalarInt8,
    decodeInto: shared.decodeScalarInt8Into,
  },
};

function parseArgs(argv) {
  const fixtures = [];
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--fixture') {
      if (index + 1 >= argv.length) throw new Error('--fixture requires a path');
      fixtures.push(argv[++index]);
    } else if (arg.startsWith('--fixture=')) {
      fixtures.push(arg.slice('--fixture='.length));
    } else if (arg === '--help' || arg === '-h') {
      return { help: true, fixtures };
    } else {
      throw new Error(`unknown argument: ${arg}`);
    }
  }
  return { help: false, fixtures };
}

function readJson(path) {
  // JSON.parse already rejects NaN, Infinity, and other non-JSON constants.
  return JSON.parse(fs.readFileSync(path, 'utf8'));
}

function checkFixture(path) {
  const result = {
    path,
    cases: 0,
    passed: 0,
    failed: 0,
    errors: [],
    results: [],
  };
  let fixture;
  try {
    fixture = readJson(path);
  } catch (error) {
    result.failed += 1;
    result.errors.push(`cannot read fixture: ${error.message}`);
    return result;
  }
  if (!fixture || typeof fixture !== 'object' || Array.isArray(fixture)) {
    result.failed += 1;
    result.errors.push('fixture must be a JSON object');
    return result;
  }
  if (fixture.schema !== 'mycelium-codec-golden@1') {
    result.failed += 1;
    result.errors.push('fixture schema must be mycelium-codec-golden@1');
    return result;
  }
  if (!Array.isArray(fixture.cases) || fixture.cases.length === 0) {
    result.failed += 1;
    result.errors.push('fixture must contain at least one case');
    return result;
  }
  result.cases = fixture.cases.length;

  fixture.cases.forEach((entry, caseIndex) => {
    const caseName = entry && typeof entry.name === 'string'
      ? entry.name
      : `case-${caseIndex}`;
    const record = {
      case: caseName,
      codec: entry && entry.manifest ? entry.manifest.codec : undefined,
      checks: [],
    };
    result.results.push(record);
    const fail = (kind, detail, extra = {}) => {
      result.failed += 1;
      record.checks.push({ kind, ok: false, detail, ...extra });
      result.errors.push(`${caseName}: ${kind}: ${detail}`);
    };
    const pass = (kind, extra = {}) => {
      result.passed += 1;
      record.checks.push({ kind, ok: true, ...extra });
    };

    if (!entry || typeof entry !== 'object') {
      fail('case', 'case must be an object');
      return;
    }
    const manifest = entry.manifest;
    if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
      fail('manifest', 'case manifest must be an object');
      return;
    }
    const codecId = manifest.codec;
    record.codec = codecId;
    const adapter = DISPATCH[codecId];
    if (!adapter) {
      fail(
        'codec',
        `no Node adapter registered for codec ${JSON.stringify(codecId)}; ` +
          'wire it in shared/codec-core.js and scripts/codec_parity_node.mjs'
      );
      return;
    }
    if (!Array.isArray(entry.vectors) || entry.vectors.length === 0) {
      fail('vectors', 'case vectors must be a non-empty array');
      return;
    }
    if (!Array.isArray(entry.codes_hex) || !Array.isArray(entry.decoded_hex)) {
      fail('shape', 'case codes_hex and decoded_hex must be arrays');
      return;
    }
    if (
      entry.codes_hex.length !== entry.vectors.length ||
      entry.decoded_hex.length !== entry.vectors.length
    ) {
      fail('shape', 'vectors, codes_hex, and decoded_hex must have equal length');
      return;
    }
    let codec;
    try {
      codec = adapter.parse(manifest);
    } catch (error) {
      fail('manifest', error.message);
      return;
    }
    const dim = Number(manifest.dim);
    if (!Number.isInteger(dim) || dim <= 0) {
      fail('manifest', 'manifest dim must be a positive integer');
      return;
    }
    if (manifest.code_nbytes != null) {
      const expectedWidth = codec.nbytes ?? codec.code_nbytes;
      if (Number(manifest.code_nbytes) !== Number(expectedWidth)) {
        fail(
          'width',
          `manifest code_nbytes=${manifest.code_nbytes} but codec encodes ${expectedWidth}`
        );
      }
    }
    const nbytes = Number(codec.nbytes ?? manifest.code_nbytes);
    if (!Number.isInteger(nbytes) || nbytes <= 0) {
      fail('width', 'codec did not declare a positive nbytes');
      return;
    }

    entry.vectors.forEach((vector, index) => {
      const codeHex = entry.codes_hex[index];
      const decodedHex = entry.decoded_hex[index];
      if (!Array.isArray(vector) || vector.length !== dim) {
        fail('vector', `vector ${index} must have ${dim} coordinates`, { index });
        return;
      }
      if (typeof codeHex !== 'string' || !/^[0-9a-f]+$/.test(codeHex)) {
        fail('code', `codes_hex[${index}] must be lowercase hex`, { index });
        return;
      }
      if (codeHex.length !== nbytes * 2) {
        fail(
          'width',
          `codes_hex[${index}] has ${codeHex.length / 2} bytes but codec width is ${nbytes}`,
          { index }
        );
        return;
      }
      try {
        const input = Float32Array.from(vector);
        const first = Buffer.from(adapter.encode(codec, input)).toString('hex');
        const second = Buffer.from(adapter.encode(codec, input)).toString('hex');
        if (first !== second) {
          fail('deterministic', `encode ${index} was not deterministic`, { index });
        } else if (first !== codeHex) {
          fail(
            'encode',
            `encode ${index} bytes differ: got ${first.slice(0, 32)} expected ${codeHex.slice(0, 32)}`,
            { index }
          );
        } else {
          pass('encode', { index });
        }
      } catch (error) {
        fail('encode', `encode ${index} failed: ${error.message}`, { index });
      }

      if (typeof decodedHex !== 'string' || !/^[0-9a-f]+$/.test(decodedHex)) {
        fail('decoded', `decoded_hex[${index}] must be lowercase hex`, { index });
        return;
      }
      if (decodedHex.length !== dim * 8) {
        fail(
          'decoded',
          `decoded_hex[${index}] must hold ${dim} little-endian float32 values`,
          { index }
        );
        return;
      }
      try {
        const out = new Float32Array(dim);
        adapter.decodeInto(codec, Buffer.from(codeHex, 'hex'), out, 0);
        const raw = Buffer.from(decodedHex, 'hex');
        let mismatch = null;
        for (let coordinate = 0; coordinate < dim; coordinate += 1) {
          const expected = raw.readFloatLE(coordinate * 4);
          const got = out[coordinate];
          if (!Number.isFinite(got)) {
            mismatch = `coordinate ${coordinate} is non-finite`;
            break;
          }
          const tolerance = TOLERANCE * Math.max(1, Math.abs(expected));
          if (Math.abs(got - expected) > tolerance) {
            mismatch =
              `coordinate ${coordinate}: got ${got} expected ${expected} ` +
              `(tolerance ${tolerance})`;
            break;
          }
        }
        if (mismatch) {
          fail('decode', `decode ${index} mismatch: ${mismatch}`, { index });
        } else {
          pass('decode', { index });
        }
      } catch (error) {
        fail('decode', `decode ${index} failed: ${error.message}`, { index });
      }
    });
  });
  return result;
}

let options;
try {
  options = parseArgs(process.argv.slice(2));
} catch (error) {
  console.error(error.message);
  process.exit(2);
}
if (options.help) {
  console.log('usage: node scripts/codec_parity_node.mjs --fixture PATH [--fixture PATH...]');
  process.exit(0);
}
if (options.fixtures.length === 0) {
  console.error('at least one --fixture is required');
  process.exit(2);
}

const fixtureResults = options.fixtures.map((fixturePath) => {
  const absolute = nodePath.resolve(fixturePath);
  return checkFixture(absolute);
});
const summary = {
  schema: 'mycelium-codec-parity@1',
  runtime: 'node',
  fixtures: fixtureResults.map((item) => ({
    path: item.path,
    cases: item.cases,
    passed: item.passed,
    failed: item.failed,
  })),
  cases: fixtureResults.reduce((sum, item) => sum + item.cases, 0),
  passed: fixtureResults.reduce((sum, item) => sum + item.passed, 0),
  failed: fixtureResults.reduce((sum, item) => sum + item.failed, 0),
  results: fixtureResults,
};
console.log(JSON.stringify(summary));
process.exit(summary.failed === 0 ? 0 : 1);
