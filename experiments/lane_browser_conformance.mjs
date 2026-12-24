// Browser-path lane conformance runner.
// Usage: node experiments/lane_browser_conformance.mjs --fixture PATH [--json]
//
// The fixture is data only. This script imports the same module the /lab page
// uses (web/public/js/lane-codec.mjs), fits each lane on deterministic Python
// generated vectors, and checks encode, deterministic re-encode, and decode
// bytes against the Python expectations. It never runs fixture commands, URLs,
// or code.

import fs from 'node:fs';
import nodePath from 'node:path';

import {
  decodeD4,
  decodeE8,
  encodeD4,
  encodeE8,
  fitD4,
  fitE8,
} from '../web/public/js/lane-codec.mjs';

const SCHEMA = 'mycelium-browser-grid@1';
const RESULT_SCHEMA = 'mycelium-browser-grid-conformance@1';
const TOLERANCE = 1e-5;
const HEX = /^[0-9a-f]+$/;

function parseArgs(argv) {
  const options = { fixture: null, json: false, help: false };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--json') {
      options.json = true;
    } else if (arg === '--fixture') {
      if (index + 1 >= argv.length) throw new Error('--fixture requires a path');
      options.fixture = argv[++index];
    } else if (arg.startsWith('--fixture=')) {
      options.fixture = arg.slice('--fixture='.length);
    } else if (arg === '--help' || arg === '-h') {
      options.help = true;
    } else if (!arg.startsWith('-') && options.fixture === null) {
      options.fixture = arg;
    } else {
      throw new Error(`unknown argument: ${arg}`);
    }
  }
  return options;
}

function isInteger(value) {
  return Number.isInteger(value);
}

function isFiniteNumber(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

function expectedCodeBytes(kernel, dim, baseBits, residualBits) {
  if (kernel === 'd4') return Math.ceil((dim * baseBits) / 8);
  const blocks = dim / 8;
  const baseBytes = Math.ceil((blocks * (baseBits * 8 + 1)) / 8);
  const residualBytes = Math.ceil((dim * residualBits) / 8);
  return baseBytes + residualBytes + 4;
}

function validateVector(vector, dim, label, errors) {
  if (!Array.isArray(vector)) {
    errors.push(`${label} must be an array`);
    return false;
  }
  if (vector.length !== dim) {
    errors.push(`${label} must have ${dim} coordinates, got ${vector.length}`);
    return false;
  }
  for (let index = 0; index < vector.length; index += 1) {
    if (!isFiniteNumber(vector[index])) {
      errors.push(`${label}[${index}] must be a finite number`);
      return false;
    }
  }
  return true;
}

function parseFixture(raw) {
  const errors = [];
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { errors: ['fixture must be a JSON object'], fixture: null };
  }
  if (raw.schema !== SCHEMA) {
    errors.push(`fixture schema must be ${SCHEMA}`);
  }
  const dims = raw.dims;
  if (!Array.isArray(dims) || dims.length === 0) {
    errors.push('fixture dims must be a non-empty array');
  } else if (dims.some((dim) => !isInteger(dim) || dim <= 0)) {
    errors.push('fixture dims must contain positive integers');
  } else if (new Set(dims).size !== dims.length) {
    errors.push('fixture dims must be unique');
  }
  const dimList = Array.isArray(dims) ? dims.filter((dim) => isInteger(dim) && dim > 0) : [];
  if (raw.fit_count !== undefined && (!isInteger(raw.fit_count) || raw.fit_count <= 0)) {
    errors.push('fixture fit_count must be a positive integer when present');
  }
  if (raw.probe_count !== undefined && (!isInteger(raw.probe_count) || raw.probe_count <= 0)) {
    errors.push('fixture probe_count must be a positive integer when present');
  }

  const corpora = raw.corpora;
  if (!corpora || typeof corpora !== 'object' || Array.isArray(corpora)) {
    errors.push('fixture corpora must be an object');
  } else {
    for (const dim of dimList) {
      const entry = corpora[String(dim)];
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
        errors.push(`corpora.${dim} must be an object`);
        continue;
      }
      if (!Array.isArray(entry.fit) || entry.fit.length === 0) {
        errors.push(`corpora.${dim}.fit must be a non-empty array`);
      } else {
        if (raw.fit_count !== undefined && entry.fit.length !== raw.fit_count) {
          errors.push(`corpora.${dim}.fit must hold ${raw.fit_count} vectors`);
        }
        entry.fit.forEach((vector, index) => {
          validateVector(vector, dim, `corpora.${dim}.fit[${index}]`, errors);
        });
      }
      if (!Array.isArray(entry.probes) || entry.probes.length === 0) {
        errors.push(`corpora.${dim}.probes must be a non-empty array`);
      } else {
        if (raw.probe_count !== undefined && entry.probes.length !== raw.probe_count) {
          errors.push(`corpora.${dim}.probes must hold ${raw.probe_count} vectors`);
        }
        entry.probes.forEach((vector, index) => {
          validateVector(vector, dim, `corpora.${dim}.probes[${index}]`, errors);
        });
      }
    }
  }

  const cases = raw.cases;
  if (!Array.isArray(cases) || cases.length === 0) {
    errors.push('fixture cases must be a non-empty array');
  } else {
    const seen = new Set();
    cases.forEach((entry, caseIndex) => {
      const name = entry && typeof entry.name === 'string' && entry.name
        ? entry.name
        : `case-${caseIndex}`;
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
        errors.push(`${name}: case must be an object`);
        return;
      }
      if (typeof entry.name !== 'string' || !entry.name) {
        errors.push(`${name}: name must be a non-empty string`);
      }
      if (typeof entry.lane_id !== 'string' || !entry.lane_id) {
        errors.push(`${name}: lane_id must be a non-empty string`);
      } else if (entry.lane_id !== entry.name) {
        errors.push(`${name}: lane_id must equal name`);
      }
      const dim = entry.dim;
      if (!isInteger(dim) || !dimList.includes(dim)) {
        errors.push(`${name}: dim must be one of fixture dims`);
        return;
      }
      if (entry.kernel !== 'd4' && entry.kernel !== 'e8') {
        errors.push(`${name}: kernel must be d4 or e8`);
        return;
      }
      if (!isInteger(entry.base_bits) || entry.base_bits < 2 || entry.base_bits > 8) {
        errors.push(`${name}: base_bits must be 2..8`);
        return;
      }
      if (entry.kernel === 'd4') {
        if (entry.residual_bits !== 0) {
          errors.push(`${name}: d4 residual_bits must be 0`);
          return;
        }
      } else if (!isInteger(entry.residual_bits) || entry.residual_bits < 2 || entry.residual_bits > 8) {
        errors.push(`${name}: e8 residual_bits must be 2..8`);
        return;
      }
      const key = `${dim}:${entry.lane_id}`;
      if (seen.has(key)) {
        errors.push(`${name}: duplicate lane for dim ${dim}`);
      }
      seen.add(key);
      const corpus = corpora && typeof corpora === 'object' ? corpora[String(dim)] : null;
      if (!corpus || !Array.isArray(corpus.probes)) {
        errors.push(`${name}: missing corpora.${dim}.probes`);
        return;
      }
      const probeCount = corpus.probes.length;
      if (!Array.isArray(entry.codes_hex) || entry.codes_hex.length !== probeCount) {
        errors.push(`${name}: codes_hex must hold ${probeCount} entries`);
        return;
      }
      if (!Array.isArray(entry.decoded_hex) || entry.decoded_hex.length !== probeCount) {
        errors.push(`${name}: decoded_hex must hold ${probeCount} entries`);
        return;
      }
      const width = expectedCodeBytes(entry.kernel, dim, entry.base_bits, entry.residual_bits);
      entry.codes_hex.forEach((value, index) => {
        if (typeof value !== 'string' || !HEX.test(value) || value.length !== width * 2) {
          errors.push(`${name}: codes_hex[${index}] must be ${width} lowercase hex bytes`);
        }
      });
      entry.decoded_hex.forEach((value, index) => {
        if (typeof value !== 'string' || !HEX.test(value) || value.length !== dim * 8) {
          errors.push(`${name}: decoded_hex[${index}] must be ${dim} little-endian float32 values in lowercase hex`);
        }
      });
    });
  }
  return { errors, fixture: errors.length === 0 ? raw : null };
}

function runFixture(fixture, fixturePath) {
  const result = {
    schema: RESULT_SCHEMA,
    runtime: 'browser-lane-codec',
    fixture: fixturePath,
    dims: fixture.dims,
    cases: fixture.cases.length,
    probes: 0,
    checks: 0,
    passed: 0,
    failed: 0,
    by_kernel: { d4: 0, e8: 0 },
    errors: [],
  };

  const record = (ok, kind, detail, extra = {}) => {
    result.checks += 1;
    if (ok) {
      result.passed += 1;
      return;
    }
    result.failed += 1;
    if (result.errors.length < 60) {
      result.errors.push(`${extra.case || 'fixture'}: ${kind}: ${detail}`);
    }
  };

  for (const entry of fixture.cases) {
    const dim = entry.dim;
    const corpus = fixture.corpora[String(dim)];
    const fitVectors = corpus.fit.map((vector) => Float64Array.from(vector));
    const probeVectors = corpus.probes.map((vector) => Float64Array.from(vector));
    result.probes += probeVectors.length;
    result.by_kernel[entry.kernel] += 1;

    let codec = null;
    try {
      if (entry.kernel === 'd4') {
        codec = fitD4(fitVectors, dim, entry.base_bits);
      } else {
        codec = fitE8(fitVectors, dim, entry.base_bits, entry.residual_bits);
      }
      const width = expectedCodeBytes(entry.kernel, dim, entry.base_bits, entry.residual_bits);
      if (codec.nbytes !== width || codec.dim !== dim) {
        record(
          false,
          'fit',
          `browser codec width/dim ${codec.nbytes}/${codec.dim} != expected ${width}/${dim}`,
          { case: entry.name },
        );
        codec = null;
      } else {
        record(true, 'fit', 'fitted browser codec width and dim match', { case: entry.name });
      }
    } catch (error) {
      record(false, 'fit', `fit failed: ${error.message}`, { case: entry.name });
    }
    if (!codec) continue;

    for (let probeIndex = 0; probeIndex < probeVectors.length; probeIndex += 1) {
      const expectedCodeHex = entry.codes_hex[probeIndex];
      const expectedDecodedHex = entry.decoded_hex[probeIndex];
      let firstHex = null;
      try {
        const code = entry.kernel === 'd4'
          ? encodeD4(codec, probeVectors[probeIndex])
          : encodeE8(codec, probeVectors[probeIndex]);
        firstHex = Buffer.from(code).toString('hex');
        record(
          firstHex === expectedCodeHex,
          'encode',
          `probe ${probeIndex}: got ${firstHex.slice(0, 32)} expected ${expectedCodeHex.slice(0, 32)}`,
          { case: entry.name },
        );
      } catch (error) {
        record(false, 'encode', `probe ${probeIndex} failed: ${error.message}`, { case: entry.name });
      }
      try {
        const second = entry.kernel === 'd4'
          ? encodeD4(codec, probeVectors[probeIndex])
          : encodeE8(codec, probeVectors[probeIndex]);
        const secondHex = Buffer.from(second).toString('hex');
        record(
          firstHex !== null && secondHex === firstHex,
          'deterministic',
          `probe ${probeIndex}: second encode ${secondHex.slice(0, 32)} != first ${String(firstHex).slice(0, 32)}`,
          { case: entry.name },
        );
      } catch (error) {
        record(false, 'deterministic', `probe ${probeIndex} failed: ${error.message}`, { case: entry.name });
      }
      try {
        const codeBytes = Buffer.from(expectedCodeHex, 'hex');
        const decoded = entry.kernel === 'd4'
          ? decodeD4(codec, codeBytes)
          : decodeE8(codec, codeBytes);
        const expectedRaw = Buffer.from(expectedDecodedHex, 'hex');
        let mismatch = null;
        if (!decoded || decoded.length !== dim) {
          mismatch = `decoded length ${decoded ? decoded.length : 'null'} != ${dim}`;
        } else {
          for (let coordinate = 0; coordinate < dim; coordinate += 1) {
            const got = decoded[coordinate];
            if (!Number.isFinite(got)) {
              mismatch = `coordinate ${coordinate} is non-finite`;
              break;
            }
            const expected = expectedRaw.readFloatLE(coordinate * 4);
            const tolerance = TOLERANCE * Math.max(1, Math.abs(expected));
            if (Math.abs(got - expected) > tolerance) {
              mismatch = `coordinate ${coordinate}: got ${got} expected ${expected} (tolerance ${tolerance})`;
              break;
            }
          }
        }
        record(!mismatch, 'decode', `probe ${probeIndex}: ${mismatch || ''}`, { case: entry.name });
      } catch (error) {
        record(false, 'decode', `probe ${probeIndex} failed: ${error.message}`, { case: entry.name });
      }
    }
  }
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
  console.log('usage: node experiments/lane_browser_conformance.mjs --fixture PATH [--json]');
  process.exit(0);
}
if (!options.fixture) {
  console.error('a fixture path is required');
  process.exit(2);
}

const fixturePath = nodePath.resolve(options.fixture);
let raw;
try {
  raw = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
} catch (error) {
  console.error(`cannot read fixture: ${error.message}`);
  process.exit(2);
}
const parsed = parseFixture(raw);
if (parsed.errors.length) {
  const result = {
    schema: RESULT_SCHEMA,
    runtime: 'browser-lane-codec',
    fixture: fixturePath,
    cases: 0,
    checks: 0,
    passed: 0,
    failed: parsed.errors.length,
    errors: parsed.errors.slice(0, 60),
  };
  if (options.json) console.log(JSON.stringify(result));
  else for (const error of result.errors) console.log(`FAIL fixture: ${error}`);
  process.exit(2);
}

const result = runFixture(parsed.fixture, fixturePath);
if (options.json) {
  console.log(JSON.stringify(result));
} else {
  for (const error of result.errors) console.log(`FAIL ${error}`);
  console.log(
    `${result.failed === 0 ? 'PASS' : 'FAIL'} browser lane grid: ` +
    `${result.cases} cases, ${result.probes} probes, ${result.checks} checks, ` +
    `${result.passed} passed, ${result.failed} failed`,
  );
}
process.exit(result.failed === 0 ? 0 : 1);
