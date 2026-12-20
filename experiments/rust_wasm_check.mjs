/**
 * Execute the wasm-bindgen codec and format exports against the golden
 * fixtures and the cross-runtime conformance corpus.
 *
 * Build with format support so every WASM export is callable:
 *   cargo build --target wasm32-unknown-unknown --no-default-features --features wasm,format
 *   wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm \
 *     target/wasm32-unknown-unknown/debug/mycelium_core.wasm
 *
 * Usage: node experiments/rust_wasm_check.mjs [wasm-dir]
 */
import crypto from 'node:crypto';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const fs = require('fs');
const path = require('path');
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const core = require(path.resolve(__dirname, '../shared/codec-core.js'));
const { MyceliumSnapshot } = require(
    path.resolve(__dirname, '../integrations/vant/lib/mycelium-snapshot')
);

const ROOT = path.resolve(__dirname, '..');
const GOLDEN = path.join(ROOT, 'experiments/conformance/golden');
const CODEC_GOLDEN = path.join(ROOT, 'labs/data/codec_golden');

const CODECS = {
    'packed-d4': {
        struct: 'WasmD4',
        encode: 'encode_d4',
        decode: 'decode_d4',
        jsCodec: (manifest) => core.d4CodecFromManifest(manifest),
        jsEncode: (codec, vector) => core.encodeD4(codec, vector),
        jsDecode: (codec, code) => core.decodeD4(codec, code),
    },
    'packed-residual-e8': {
        struct: 'WasmE8',
        encode: 'encode_e8',
        decode: 'decode_e8',
        jsCodec: (manifest) => core.e8CodecFromManifest(manifest),
        jsEncode: (codec, vector) => core.encodeE8(codec, vector),
        jsDecode: (codec, code) => core.decodeE8(codec, code),
    },
    'packed-residual-e8-hp': {
        struct: 'WasmE8HP',
        encode: 'encode_e8_hp',
        decode: 'decode_e8_hp',
        jsCodec: (manifest) => core.e8HPCodecFromManifest(manifest),
        jsEncode: (codec, vector) => core.encodeE8HP(codec, vector),
        jsDecode: (codec, code) => core.decodeE8HP(codec, code),
    },
    'packed-residual-e8-e8': {
        struct: 'WasmE8E8',
        encode: 'encode_e8_e8',
        decode: 'decode_e8_e8',
        jsCodec: (manifest) => core.e8E8CodecFromManifest(manifest),
        jsEncode: (codec, vector) => core.encodeE8E8(codec, vector),
        jsDecode: (codec, code) => core.decodeE8E8(codec, code),
    },
};

const HIGH_RECALL_FIXTURES = [
    {
        file: 'packed_residual_e8_hp.json',
        codec: 'packed-residual-e8-hp',
        struct: 'WasmE8HP',
        encode: 'encode_e8_hp',
        decode: 'decode_e8_hp',
    },
    {
        file: 'packed_residual_e8_e8.json',
        codec: 'packed-residual-e8-e8',
        struct: 'WasmE8E8',
        encode: 'encode_e8_e8',
        decode: 'decode_e8_e8',
    },
];

function sha256Hex(data) {
    return crypto.createHash('sha256').update(data).digest('hex');
}

function hexOf(bytes) {
    return Buffer.from(bytes).toString('hex');
}

function float64Bytes(values) {
    const array = Float64Array.from(values);
    const buffer = Buffer.alloc(array.length * 8);
    for (let index = 0; index < array.length; index += 1) {
        buffer.writeDoubleLE(array[index], index * 8);
    }
    return buffer;
}

function float32Bytes(values) {
    const array = Float32Array.from(values);
    const buffer = Buffer.alloc(array.length * 4);
    for (let index = 0; index < array.length; index += 1) {
        buffer.writeFloatLE(array[index], index * 4);
    }
    return buffer;
}

function float64Hex(values) {
    return float64Bytes(values).toString('hex');
}

function float32Hex(values) {
    return float32Bytes(values).toString('hex');
}

function assertSameBytes(actual, expected, label) {
    const left = Buffer.from(actual);
    const right = Buffer.from(expected);
    if (Buffer.compare(left, right) !== 0) {
        throw new Error(
            `${label}: bytes differ (got ${left.toString('hex').slice(0, 64)}, ` +
                `expected ${right.toString('hex').slice(0, 64)})`
        );
    }
}

function assertError(callback, label) {
    let caught = null;
    try {
        callback();
    } catch (error) {
        caught = error;
    }
    if (caught === null) {
        throw new Error(`${label}: expected an error, but the call succeeded`);
    }
    const message =
        typeof caught === 'string'
            ? caught
            : caught && caught.message
              ? caught.message
              : String(caught);
    if (!message) {
        throw new Error(`${label}: threw an empty error`);
    }
    return message;
}

function assertFinite(values, label) {
    if (values.length === 0) {
        throw new Error(`${label}: empty decoded vector`);
    }
    for (let index = 0; index < values.length; index += 1) {
        if (!Number.isFinite(values[index])) {
            throw new Error(`${label}: non-finite value at index ${index}`);
        }
    }
}

function assertBytesEqual(actual, expected, label) {
    if (hexOf(actual) !== hexOf(expected)) {
        throw new Error(`${label}: encoded bytes differ`);
    }
}

function assertSameBytesVector(actual, expected, label) {
    if (float64Hex(actual) !== float64Hex(expected)) {
        throw new Error(`${label}: decoded float64 values differ`);
    }
}

async function checkConformance(wasm, summary) {
    const corpus = JSON.parse(
        fs.readFileSync(path.join(GOLDEN, 'corpus.json'), 'utf8')
    );
    const lanes = {};
    for (const [name, meta] of Object.entries(corpus.lanes)) {
        const file = path.join(GOLDEN, meta.snapshot);
        const snapshot = await MyceliumSnapshot.load(file);
        const manifest = snapshot.manifest;
        const manifestJson = JSON.stringify(manifest);
        const spec = CODECS[manifest.codec];
        if (!spec) {
            throw new Error(`${name}: unsupported conformance codec ${manifest.codec}`);
        }
        for (const member of [spec.struct, spec.encode, spec.decode]) {
            if (typeof wasm[member] !== 'function') {
                throw new Error(`${name}: missing WASM export ${member}`);
            }
        }
        const jsCodec = spec.jsCodec(manifest);
        if (jsCodec.nbytes !== meta.code_nbytes) {
            throw new Error(`${name}: JS code length differs from golden metadata`);
        }
        const wasmStruct = new wasm[spec.struct](manifestJson);
        if (
            wasmStruct.code_nbytes !== meta.code_nbytes ||
            wasmStruct.code_nbytes !== manifest.code_nbytes
        ) {
            throw new Error(`${name}: Wasm${spec.struct}.code_nbytes mismatch`);
        }
        const wasmCodes = [];
        const wasmDecoded = [];
        let checksummed = false;
        for (let index = 0; index < corpus.vectors.length; index += 1) {
            const vector = Float64Array.from(corpus.vectors[index]);
            const expectedCode = Buffer.from(meta.codes_hex[index], 'hex');
            const jsCode = Buffer.from(spec.jsEncode(jsCodec, vector));
            assertSameBytes(jsCode, expectedCode, `${name}[${index}] JS encode`);

            const structCode = Buffer.from(wasmStruct.encode(vector));
            summary.counts.struct_calls += 1;
            assertSameBytes(structCode, expectedCode, `${name}[${index}] ${spec.struct}.encode`);

            const freeCode = Buffer.from(wasm[spec.encode](manifestJson, vector));
            summary.counts.free_calls += 1;
            assertSameBytes(freeCode, expectedCode, `${name}[${index}] ${spec.encode}`);

            const jsDecoded = Float64Array.from(spec.jsDecode(jsCodec, jsCode));
            const structDecoded = Float64Array.from(wasmStruct.decode(structCode));
            summary.counts.struct_calls += 1;
            assertSameBytesVector(structDecoded, jsDecoded, `${name}[${index}] ${spec.struct}.decode`);

            const freeDecoded = Float64Array.from(
                wasm[spec.decode](manifestJson, structCode)
            );
            summary.counts.free_calls += 1;
            assertSameBytesVector(freeDecoded, jsDecoded, `${name}[${index}] ${spec.decode}`);

            if (typeof wasmStruct.decode_f32 === 'function') {
                const decodedF32 = Float32Array.from(wasmStruct.decode_f32(structCode));
                summary.counts.struct_calls += 1;
                if (decodedF32.length !== manifest.dim) {
                    throw new Error(`${name}[${index}] ${spec.struct}.decode_f32 length mismatch`);
                }
                assertFinite(decodedF32, `${name}[${index}] ${spec.struct}.decode_f32`);
            }
            wasmCodes.push(structCode);
            wasmDecoded.push(structDecoded);
            summary.counts.conformance_vectors += 1;
        }
        const codesHash = sha256Hex(Buffer.concat(wasmCodes));
        const decodedHash = sha256Hex(
            Buffer.concat(wasmDecoded.map((vector) => float64Bytes(vector)))
        );
        if (codesHash !== meta.codes_sha256) {
            throw new Error(`${name}: WASM codes sha256 differs from golden`);
        }
        if (decodedHash !== meta.decoded_sha256) {
            throw new Error(`${name}: WASM decoded sha256 differs from golden`);
        }

        const shortCode = new Uint8Array(Math.max(1, meta.code_nbytes - 1));
        assertError(
            () => wasmStruct.decode(shortCode),
            `${name} ${spec.struct}.decode short code`
        );
        summary.counts.struct_error_calls += 1;
        assertError(
            () => wasm[spec.decode](manifestJson, shortCode),
            `${name} ${spec.decode} short code`
        );
        summary.counts.free_error_calls += 1;

        if (typeof wasm.snapshot_code_nbytes === 'function') {
            const raw = new Uint8Array(fs.readFileSync(file));
            const nbytes = wasm.snapshot_code_nbytes(raw);
            summary.counts.format_calls += 1;
            if (nbytes !== meta.code_nbytes) {
                throw new Error(`${name}: snapshot_code_nbytes returned ${nbytes}`);
            }
            checksummed = true;
        }

        lanes[name] = {
            codec: manifest.codec,
            lane_id: meta.lane_id,
            code_nbytes: meta.code_nbytes,
            codes_sha256: codesHash,
            decoded_sha256: decodedHash,
            snapshot_code_nbytes: checksummed,
        };
        summary.counts.conformance_lanes += 1;
    }
    return lanes;
}

async function checkHighRecallFixtures(wasm, summary) {
    const fixtures = {};
    for (const fixture of HIGH_RECALL_FIXTURES) {
        const data = JSON.parse(
            fs.readFileSync(path.join(CODEC_GOLDEN, fixture.file), 'utf8')
        );
        if (typeof wasm[fixture.struct] !== 'function') {
            throw new Error(`${fixture.codec}: missing WASM export ${fixture.struct}`);
        }
        let vectors = 0;
        for (const golden of data.cases) {
            const manifest = golden.manifest;
            if (manifest.codec !== fixture.codec) {
                throw new Error(`${fixture.file}: unexpected codec ${manifest.codec}`);
            }
            const manifestJson = JSON.stringify(manifest);
            const codec = new wasm[fixture.struct](manifestJson);
            if (codec.code_nbytes !== manifest.code_nbytes) {
                throw new Error(`${golden.name}: code_nbytes mismatch`);
            }
            for (let index = 0; index < golden.vectors.length; index += 1) {
                const vector = Float64Array.from(golden.vectors[index]);
                const expectedCode = golden.codes_hex[index];
                const expectedDecodedF32 = golden.decoded_hex[index];

                const structCode = Buffer.from(codec.encode(vector));
                summary.counts.struct_calls += 1;
                if (hexOf(structCode) !== expectedCode) {
                    throw new Error(`${golden.name}[${index}]: struct encode bytes differ`);
                }
                const freeCode = Buffer.from(wasm[fixture.encode](manifestJson, vector));
                summary.counts.free_calls += 1;
                if (hexOf(freeCode) !== expectedCode) {
                    throw new Error(`${golden.name}[${index}]: ${fixture.encode} bytes differ`);
                }

                const decodedF32 = Float32Array.from(codec.decode_f32(structCode));
                summary.counts.struct_calls += 1;
                if (float32Hex(decodedF32) !== expectedDecodedF32) {
                    throw new Error(`${golden.name}[${index}]: decode_f32 bytes differ`);
                }
                const decoded = Float64Array.from(codec.decode(structCode));
                summary.counts.struct_calls += 1;
                if (decoded.length !== manifest.dim) {
                    throw new Error(`${golden.name}[${index}]: struct decode length mismatch`);
                }
                assertFinite(decoded, `${golden.name}[${index}] struct decode`);
                const freeDecoded = Float64Array.from(
                    wasm[fixture.decode](manifestJson, structCode)
                );
                summary.counts.free_calls += 1;
                assertSameBytesVector(
                    freeDecoded,
                    decoded,
                    `${golden.name}[${index}] ${fixture.decode}`
                );
                vectors += 1;
                summary.counts.golden_vectors += 1;
            }
            summary.counts.golden_cases += 1;
        }
        fixtures[fixture.codec] = { cases: data.cases.length, vectors };

        const first = data.cases[0];
        const firstManifest = JSON.stringify(first.manifest);
        const codec = new wasm[fixture.struct](firstManifest);
        const vector = Float64Array.from(first.vectors[0]);
        const badVector = Float64Array.from(vector);
        badVector[0] = NaN;
        assertError(
            () => codec.encode(badVector),
            `${fixture.struct}.encode NaN`
        );
        summary.counts.struct_error_calls += 1;
        assertError(
            () => wasm[fixture.encode](firstManifest, badVector),
            `${fixture.encode} NaN`
        );
        summary.counts.free_error_calls += 1;
        const shortCode = new Uint8Array(Math.max(1, first.manifest.code_nbytes - 1));
        assertError(
            () => codec.decode(shortCode),
            `${fixture.struct}.decode short code`
        );
        summary.counts.struct_error_calls += 1;
        assertError(
            () => wasm[fixture.decode](firstManifest, shortCode),
            `${fixture.decode} short code`
        );
        summary.counts.free_error_calls += 1;
        const badManifest = JSON.parse(JSON.stringify(first.manifest));
        badManifest.residual_bits = 17;
        const badManifestJson = JSON.stringify(badManifest);
        assertError(
            () => new wasm[fixture.struct](badManifestJson),
            `${fixture.struct} invalid manifest`
        );
        summary.counts.struct_error_calls += 1;
        assertError(
            () => wasm[fixture.encode](badManifestJson, vector),
            `${fixture.encode} invalid manifest`
        );
        summary.counts.free_error_calls += 1;
        summary.error_behaviors.push(
            `${fixture.codec}: NaN encode, short decode, invalid manifest rejected`
        );
    }
    return fixtures;
}

function checkRoundTrips(wasm, summary) {
    const roundTrips = {};
    for (const fixture of HIGH_RECALL_FIXTURES) {
        const data = JSON.parse(
            fs.readFileSync(path.join(CODEC_GOLDEN, fixture.file), 'utf8')
        );
        const golden = data.cases.find(
            (item) =>
                item.manifest.dim === 64 &&
                item.manifest.base_bits === 6 &&
                item.manifest.residual_bits === 10
        );
        if (!golden) {
            throw new Error(`${fixture.codec}: no 64D 6+10 golden case`);
        }
        const manifestJson = JSON.stringify(golden.manifest);
        const codec = new wasm[fixture.struct](manifestJson);
        const dim = golden.manifest.dim;
        const seed = fixture.codec === 'packed-residual-e8-hp' ? 0.1 : 0.2;
        const vector = Float64Array.from({ length: dim }, (_, index) => {
            return (
                Math.sin((index + 1) * 0.37 + seed) * 2.5 +
                Math.cos((index + 1) * 0.11 + seed) * 0.4
            );
        });
        const structCode = Buffer.from(codec.encode(vector));
        summary.counts.struct_calls += 1;
        const freeCode = Buffer.from(wasm[fixture.encode](manifestJson, vector));
        summary.counts.free_calls += 1;
        assertBytesEqual(structCode, freeCode, `${fixture.codec} round-trip encode`);
        const decoded = Float64Array.from(codec.decode(structCode));
        summary.counts.struct_calls += 1;
        const freeDecoded = Float64Array.from(
            wasm[fixture.decode](manifestJson, structCode)
        );
        summary.counts.free_calls += 1;
        assertFinite(decoded, `${fixture.codec} round-trip decode`);
        assertSameBytesVector(freeDecoded, decoded, `${fixture.codec} round-trip decode`);
        let squared = 0;
        for (let index = 0; index < dim; index += 1) {
            const delta = decoded[index] - vector[index];
            squared += delta * delta;
        }
        const mse = squared / dim;
        if (!(mse < 1e-2)) {
            throw new Error(`${fixture.codec}: round-trip MSE too high: ${mse}`);
        }
        roundTrips[fixture.codec] = {
            dim,
            base_bits: golden.manifest.base_bits,
            residual_bits: golden.manifest.residual_bits,
            code_nbytes: codec.code_nbytes,
            code_sha256: sha256Hex(structCode),
            decoded_sha256: sha256Hex(float64Bytes(decoded)),
            mse,
        };
        summary.counts.roundtrip_cases += 1;
    }
    return roundTrips;
}

function checkBaseFixture(wasm, summary) {
    const baseFixture = JSON.parse(
        fs.readFileSync(path.join(CODEC_GOLDEN, 'packed_e8_base.json'), 'utf8')
    );
    for (const golden of baseFixture.cases) {
        const manifestJson = JSON.stringify(golden.manifest);
        const codec = new wasm.WasmE8Base(manifestJson);
        if (codec.code_nbytes !== golden.manifest.code_nbytes) {
            throw new Error(`${golden.name}: code length mismatch`);
        }
        golden.vectors.forEach((rawVector, index) => {
            const vector = Float64Array.from(rawVector);
            const structCode = Buffer.from(codec.encode(vector));
            summary.counts.struct_calls += 1;
            const expectedCode = golden.codes_hex[index];
            if (hexOf(structCode) !== expectedCode) {
                throw new Error(`${golden.name}: struct encoded bytes differ`);
            }
            const freeCode = Buffer.from(wasm.encode_e8_base(manifestJson, vector));
            summary.counts.free_calls += 1;
            if (hexOf(freeCode) !== expectedCode) {
                throw new Error(`${golden.name}: encode_e8_base bytes differ`);
            }
            const decoded = Float64Array.from(codec.decode(structCode));
            summary.counts.struct_calls += 1;
            if (float32Hex(Float32Array.from(decoded)) !== golden.decoded_hex[index]) {
                throw new Error(`${golden.name}: struct decoded values differ`);
            }
            const freeDecoded = Float64Array.from(
                wasm.decode_e8_base(manifestJson, structCode)
            );
            summary.counts.free_calls += 1;
            assertSameBytesVector(freeDecoded, decoded, `${golden.name} decode_e8_base`);
        });
        summary.counts.base_cases += 1;
    }
}

function checkFormatExports(wasm, summary) {
    for (const member of ['crc32', 'snapshot_code_nbytes', 'delta_record_count']) {
        if (typeof wasm[member] !== 'function') {
            throw new Error(
                `missing WASM export ${member}; build with --no-default-features --features wasm,format`
            );
        }
    }
    const crc = wasm.crc32(new Uint8Array(Buffer.from('123456789')));
    summary.counts.format_calls += 1;
    if (crc !== 0xcbf43926) {
        throw new Error(`crc32 mismatch: ${crc}`);
    }
    const corpus = JSON.parse(
        fs.readFileSync(path.join(GOLDEN, 'corpus.json'), 'utf8')
    );
    const delta = new Uint8Array(
        fs.readFileSync(path.join(GOLDEN, corpus.delta.file))
    );
    const count = wasm.delta_record_count(delta);
    summary.counts.format_calls += 1;
    if (count !== corpus.delta.records.length) {
        throw new Error(`delta record count mismatch: ${count}`);
    }
}

export async function runChecks(wasmDir) {
    if (!wasmDir) {
        throw new Error('a wasm-bindgen output directory is required');
    }
    const resolved = path.resolve(wasmDir);
    const wasm = require(path.join(resolved, 'mycelium_core.js'));
    const summary = {
        schema: 'mycelium-wasm-execution@1',
        ok: true,
        wasm_dir: resolved,
        node: process.version,
        counts: {
            conformance_lanes: 0,
            conformance_vectors: 0,
            golden_cases: 0,
            golden_vectors: 0,
            base_cases: 0,
            roundtrip_cases: 0,
            struct_calls: 0,
            free_calls: 0,
            struct_error_calls: 0,
            free_error_calls: 0,
            format_calls: 0,
        },
        conformance_lanes: {},
        golden_fixtures: {},
        roundtrips: {},
        error_behaviors: [],
    };
    summary.conformance_lanes = await checkConformance(wasm, summary);
    summary.golden_fixtures = await checkHighRecallFixtures(wasm, summary);
    summary.roundtrips = checkRoundTrips(wasm, summary);
    checkBaseFixture(wasm, summary);
    checkFormatExports(wasm, summary);
    return summary;
}

async function main() {
    const args = process.argv.slice(2);
    const asJson = args.includes('--json');
    const wasmDir = args.find((arg) => !arg.startsWith('--')) || '/tmp/mycelium_wasm';
    const summary = await runChecks(wasmDir);
    if (asJson) {
        process.stdout.write(JSON.stringify(summary, null, 2) + '\n');
        return;
    }
    for (const [name, lane] of Object.entries(summary.conformance_lanes)) {
        console.log(
            `${name}: ok (${lane.codec}, ${lane.code_nbytes} B, lane ${lane.lane_id})`
        );
    }
    for (const [codec, info] of Object.entries(summary.golden_fixtures)) {
        console.log(`${codec}: ${info.cases} cases/${info.vectors} vectors ok`);
    }
    for (const [codec, info] of Object.entries(summary.roundtrips)) {
        console.log(`${codec}: round-trip ok (${info.code_nbytes} B, MSE ${info.mse.toExponential(3)})`);
    }
    console.log(
        `wasm execution checks passed: ${summary.counts.struct_calls} struct calls, ` +
            `${summary.counts.free_calls} free-function calls, ` +
            `${summary.counts.struct_error_calls + summary.counts.free_error_calls} error-path calls`
    );
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
    main().catch((error) => {
        console.error(error.stack || error.message || String(error));
        process.exit(1);
    });
}
