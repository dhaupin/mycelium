// Node side of the codec pilot gate.
// Usage: node scripts/codec_pilot_node.mjs --package DIR --fixture PATH
// It imports DIR/node_adapter.mjs (the package under test), checks golden
// bytes/decoded values and fit parity, runs adversarial fail-closed checks,
// and emits one JSON object on stdout. It never runs fixture commands or URLs.

import fs from 'node:fs';
import nodePath from 'node:path';
import { pathToFileURL } from 'node:url';

const SCHEMA = 'mycelium-codec-pilot-node@1';
const TOLERANCE = 1e-5;
const FIT_TOLERANCE = 1e-6;

function parseArgs(argv) {
  let packageDir = null;
  let fixture = null;
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--package') packageDir = argv[++index];
    else if (arg === '--fixture') fixture = argv[++index];
    else if (arg === '--help' || arg === '-h') return { help: true };
    else throw new Error(`unknown argument: ${arg}`);
  }
  if (!packageDir || !fixture) throw new Error('--package and --fixture are required');
  return { help: false, packageDir, fixture };
}

function readJson(path) {
  return JSON.parse(fs.readFileSync(path, 'utf8'));
}

function close(got, want, tolerance) {
  return (
    Number.isFinite(got) &&
    Math.abs(got - want) <= tolerance * Math.max(1, Math.abs(want))
  );
}

async function main() {
  let options;
  try {
    options = parseArgs(process.argv.slice(2));
  } catch (error) {
    console.error(error.message);
    process.exit(2);
  }
  if (options.help) {
    console.log('usage: node scripts/codec_pilot_node.mjs --package DIR --fixture PATH');
    process.exit(0);
  }

  const packageDir = nodePath.resolve(options.packageDir);
  const adapterPath = nodePath.join(packageDir, 'node_adapter.mjs');
  const result = {
    schema: SCHEMA,
    runtime: 'node',
    package: packageDir,
    passed: 0,
    failed: 0,
    errors: [],
    checks: [],
  };
  const pass = (kind, detail, extra = {}) => {
    result.passed += 1;
    result.checks.push({ kind, ok: true, detail, ...extra });
  };
  const fail = (kind, detail, extra = {}) => {
    result.failed += 1;
    result.errors.push(`${kind}: ${detail}`);
    result.checks.push({ kind, ok: false, detail, ...extra });
  };

  if (nodePath.relative(packageDir, adapterPath).startsWith('..')) {
    fail('package', 'adapter path escapes the package directory');
    return finish(result);
  }
  if (!fs.existsSync(adapterPath) || fs.lstatSync(adapterPath).isSymbolicLink()) {
    fail('package', 'node_adapter.mjs is missing or is a symlink');
    return finish(result);
  }
  let fixture;
  try {
    fixture = readJson(nodePath.resolve(options.fixture));
  } catch (error) {
    fail('fixture', `cannot read fixture: ${error.message}`);
    return finish(result);
  }
  if (!fixture || typeof fixture !== 'object' || fixture.schema !== 'mycelium-codec-golden@1') {
    fail('fixture', 'fixture schema must be mycelium-codec-golden@1');
    return finish(result);
  }
  if (!Array.isArray(fixture.cases) || fixture.cases.length === 0) {
    fail('fixture', 'fixture must contain at least one case');
    return finish(result);
  }

  let adapter;
  try {
    adapter = await import(`${pathToFileURL(adapterPath).href}?pilot=${Date.now()}`);
  } catch (error) {
    fail('import', `cannot import node_adapter.mjs: ${error.message}`);
    return finish(result);
  }
  for (const name of ['codecId', 'codecFromManifest', 'fit', 'encode', 'decodeInto']) {
    if (typeof adapter[name] !== 'function' && name !== 'codecId') {
      fail('contract', `node_adapter.mjs must export ${name}`);
      return finish(result);
    }
  }
  if (typeof adapter.codecId !== 'string' || !adapter.codecId) {
    fail('contract', 'node_adapter.mjs must export a non-empty codecId');
    return finish(result);
  }

  const firstCase = fixture.cases[0];
  const codecId = firstCase?.manifest?.codec;
  if (codecId !== adapter.codecId) {
    fail('contract', `adapter codecId ${adapter.codecId} does not match fixture ${codecId}`);
    return finish(result);
  }

  let firstManifest = null;
  let firstCodec = null;
  for (let caseIndex = 0; caseIndex < fixture.cases.length; caseIndex += 1) {
    const entry = fixture.cases[caseIndex];
    const name = typeof entry?.name === 'string' ? entry.name : `case-${caseIndex}`;
    if (!entry || typeof entry !== 'object') {
      fail('case', `${name}: case must be an object`);
      continue;
    }
    const manifest = entry.manifest;
    if (!manifest || typeof manifest !== 'object') {
      fail('manifest', `${name}: manifest must be an object`);
      continue;
    }
    if (manifest.codec !== adapter.codecId) {
      fail('manifest', `${name}: manifest codec does not match adapter`);
      continue;
    }
    const dim = Number(manifest.dim);
    if (!Number.isInteger(dim) || dim <= 0) {
      fail('manifest', `${name}: manifest dim must be a positive integer`);
      continue;
    }
    if (!Array.isArray(entry.vectors) || entry.vectors.length === 0) {
      fail('vectors', `${name}: vectors must be a non-empty array`);
      continue;
    }
    if (
      !Array.isArray(entry.codes_hex) ||
      !Array.isArray(entry.decoded_hex) ||
      entry.codes_hex.length !== entry.vectors.length ||
      entry.decoded_hex.length !== entry.vectors.length
    ) {
      fail('shape', `${name}: vectors, codes_hex, and decoded_hex must have equal length`);
      continue;
    }

    if (Array.isArray(entry.fit_vectors) && entry.fit_vectors.length > 0) {
      try {
        const fitted = adapter.fit(entry.fit_vectors, dim);
        if (fitted.codec !== adapter.codecId || Number(fitted.dim) !== dim) {
          fail('fit', `${name}: fit returned wrong codec or dim`);
        } else if (Number(fitted.code_nbytes) !== Number(manifest.code_nbytes)) {
          fail('fit', `${name}: fit returned wrong code_nbytes`);
        } else {
          let mismatch = null;
          for (const field of ['center', 'scale']) {
            const got = fitted[field];
            const want = manifest[field];
            if (!Array.isArray(got) || !Array.isArray(want) || got.length !== dim || want.length !== dim) {
              mismatch = `${field} arrays have wrong length`;
              break;
            }
            for (let index = 0; index < dim; index += 1) {
              const tolerance = field === 'scale' ? FIT_TOLERANCE : FIT_TOLERANCE;
              if (!close(Number(got[index]), Number(want[index]), tolerance)) {
                mismatch = `${field}[${index}]: got ${got[index]} expected ${want[index]}`;
                break;
              }
            }
            if (mismatch) break;
          }
          if (mismatch) fail('fit', `${name}: ${mismatch}`);
          else pass('fit', `${name}: fit manifest matches golden`, { case: name });
        }
      } catch (error) {
        fail('fit', `${name}: fit failed: ${error.message}`);
      }
    }

    let codec;
    try {
      codec = adapter.codecFromManifest(manifest);
    } catch (error) {
      fail('manifest', `${name}: codecFromManifest failed: ${error.message}`);
      continue;
    }
    if (Number(codec.nbytes) !== Number(manifest.code_nbytes)) {
      fail('width', `${name}: codec width does not match manifest`);
      continue;
    }
    if (!firstManifest) {
      firstManifest = manifest;
      firstCodec = codec;
    }

    entry.vectors.forEach((vector, index) => {
      const codeHex = entry.codes_hex[index];
      const decodedHex = entry.decoded_hex[index];
      if (!Array.isArray(vector) || vector.length !== dim) {
        fail('vector', `${name}: vector ${index} must have ${dim} coordinates`);
        return;
      }
      if (typeof codeHex !== 'string' || !/^[0-9a-f]+$/.test(codeHex)) {
        fail('code', `${name}: codes_hex[${index}] must be lowercase hex`);
        return;
      }
      if (codeHex.length !== dim * 2) {
        fail('width', `${name}: codes_hex[${index}] has wrong width`);
        return;
      }
      try {
        const input = Float32Array.from(vector);
        const first = Buffer.from(adapter.encode(codec, input)).toString('hex');
        const second = Buffer.from(adapter.encode(codec, input)).toString('hex');
        if (first !== second) {
          fail('deterministic', `${name}: encode ${index} was not deterministic`);
        } else if (first !== codeHex) {
          fail(
            'encode',
            `${name}: encode ${index} bytes differ: got ${first.slice(0, 32)} expected ${codeHex.slice(0, 32)}`
          );
        } else {
          pass('encode', `${name}: encode ${index} bytes match golden`, { case: name, index });
        }
      } catch (error) {
        fail('encode', `${name}: encode ${index} failed: ${error.message}`);
      }

      if (typeof decodedHex !== 'string' || !/^[0-9a-f]+$/.test(decodedHex)) {
        fail('decoded', `${name}: decoded_hex[${index}] must be lowercase hex`);
        return;
      }
      if (decodedHex.length !== dim * 8) {
        fail('decoded', `${name}: decoded_hex[${index}] has wrong width`);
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
            mismatch = `coordinate ${coordinate}: got ${got} expected ${expected} (tolerance ${tolerance})`;
            break;
          }
        }
        if (mismatch) fail('decode', `${name}: decode ${index} mismatch: ${mismatch}`);
        else pass('decode', `${name}: decode ${index} matches golden`, { case: name, index });
      } catch (error) {
        fail('decode', `${name}: decode ${index} failed: ${error.message}`);
      }
    });
  }

  // Adversarial fail-closed checks against the adapter itself.
  if (firstManifest && firstCodec) {
    const dim = Number(firstManifest.dim);
    const expectThrow = (kind, detail, callback) => {
      try {
        callback();
      } catch (error) {
        pass(kind, detail);
        return;
      }
      fail(kind, `${detail} did not throw`);
    };
    const badVector = new Array(dim).fill(0);
    badVector[0] = Number.NaN;
    const infVector = new Array(dim).fill(0);
    infVector[0] = Number.POSITIVE_INFINITY;
    expectThrow('fail_closed', 'codecFromManifest rejects dim=0', () =>
      adapter.codecFromManifest({ ...firstManifest, dim: 0, code_nbytes: 0 })
    );
    expectThrow('fail_closed', 'codecFromManifest rejects wrong code_nbytes', () =>
      adapter.codecFromManifest({ ...firstManifest, code_nbytes: dim + 1 })
    );
    expectThrow('fail_closed', 'codecFromManifest rejects short center', () =>
      adapter.codecFromManifest({ ...firstManifest, center: firstManifest.center.slice(0, -1) })
    );
    expectThrow('fail_closed', 'codecFromManifest rejects zero scale', () => {
      const scale = firstManifest.scale.slice();
      scale[0] = 0;
      return adapter.codecFromManifest({ ...firstManifest, scale });
    });
    expectThrow('fail_closed', 'codecFromManifest rejects negative scale', () => {
      const scale = firstManifest.scale.slice();
      scale[0] = -1;
      return adapter.codecFromManifest({ ...firstManifest, scale });
    });
    expectThrow('fail_closed', 'codecFromManifest rejects non-finite center', () => {
      const center = firstManifest.center.slice();
      center[0] = Number.NaN;
      return adapter.codecFromManifest({ ...firstManifest, center });
    });
    expectThrow('fail_closed', 'encode rejects wrong vector width', () =>
      adapter.encode(firstCodec, new Float32Array(dim + 1))
    );
    expectThrow('fail_closed', 'encode rejects NaN', () =>
      adapter.encode(firstCodec, Float32Array.from(badVector))
    );
    expectThrow('fail_closed', 'encode rejects Infinity', () =>
      adapter.encode(firstCodec, Float32Array.from(infVector))
    );
    expectThrow('fail_closed', 'decodeInto rejects wrong code width', () =>
      adapter.decodeInto(firstCodec, new Uint8Array(dim + 1), new Float32Array(dim), 0)
    );
    expectThrow('fail_closed', 'decodeInto rejects small output buffer', () =>
      adapter.decodeInto(firstCodec, new Uint8Array(dim), new Float32Array(Math.max(0, dim - 1)), 0)
    );
    expectThrow('fail_closed', 'fit rejects empty vectors', () =>
      adapter.fit([], dim)
    );
    expectThrow('fail_closed', 'fit rejects wrong row width', () =>
      adapter.fit([[0, 1]], dim)
    );
    expectThrow('fail_closed', 'fit rejects NaN', () =>
      adapter.fit([badVector], dim)
    );
  }

  return finish(result);
}

function finish(result) {
  if (result.failed > 0 || result.passed === 0) {
    if (result.failed === 0) {
      result.failed = 1;
      result.errors.push('no Node pilot checks ran');
    }
  }
  console.log(JSON.stringify(result));
  process.exit(result.failed === 0 ? 0 : 1);
}

main().catch((error) => {
  console.log(
    JSON.stringify({
      schema: SCHEMA,
      runtime: 'node',
      passed: 0,
      failed: 1,
      errors: [`node pilot crashed: ${error.message}`],
      checks: [],
    })
  );
  process.exit(1);
});
