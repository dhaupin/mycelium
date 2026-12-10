/**
 * Compare the wasm-bindgen codec with the shared JavaScript codec.
 *
 * Usage: node experiments/rust_wasm_check.mjs [wasm-dir]
 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const fs = require('fs');
const path = require('path');
const __dirname = path.dirname(fileURLToPath(import.meta.url));

const core = require(path.resolve(__dirname, '../shared/codec-core.js'));
const { MyceliumSnapshot } = require(
    path.resolve(__dirname, '../integrations/vant/lib/mycelium-snapshot')
);

const ROOT = path.resolve(__dirname, '..');
const GOLDEN = path.join(ROOT, 'experiments/conformance/golden');

async function main() {
    const wasmDir = process.argv[2] || '/tmp/mycelium_wasm';
    const wasm = require(path.join(wasmDir, 'mycelium_core.js'));
    const corpus = JSON.parse(
        fs.readFileSync(path.join(ROOT, 'experiments/conformance/golden/corpus.json'), 'utf8')
    );
    for (const [name, meta] of Object.entries(corpus.lanes)) {
        const snapshot = await MyceliumSnapshot.load(path.join(GOLDEN, meta.snapshot));
        const manifest = snapshot.manifest;
        const manifestJson = JSON.stringify(manifest);
        const jsCodec =
            manifest.codec === 'packed-d4'
                ? core.d4CodecFromManifest(manifest)
                : core.e8CodecFromManifest(manifest);
        const wasmCodec =
            manifest.codec === 'packed-d4'
                ? new wasm.WasmD4(manifestJson)
                : new wasm.WasmE8(manifestJson);
        if (wasmCodec.code_nbytes !== jsCodec.nbytes) {
            throw new Error(`${name}: code length mismatch`);
        }
        for (const vector of corpus.vectors) {
            const jsCode =
                manifest.codec === 'packed-d4'
                    ? core.encodeD4(jsCodec, vector)
                    : core.encodeE8(jsCodec, vector);
            const wasmCode = wasmCodec.encode(Float64Array.from(vector));
            if (Buffer.compare(Buffer.from(jsCode), Buffer.from(wasmCode)) !== 0) {
                throw new Error(`${name}: encoded bytes differ`);
            }
            const jsDecoded =
                manifest.codec === 'packed-d4'
                    ? core.decodeD4(jsCodec, jsCode)
                    : core.decodeE8(jsCodec, jsCode);
            const wasmDecoded = wasmCodec.decode(wasmCode);
            if (Buffer.compare(
                Buffer.from(Float64Array.from(jsDecoded).buffer),
                Buffer.from(Float64Array.from(wasmDecoded).buffer)
            ) !== 0) {
                throw new Error(`${name}: decoded values differ`);
            }
        }
        console.log(`${name}: ok`);
    }
    if (typeof wasm.delta_record_count === 'function') {
        const delta = fs.readFileSync(path.join(GOLDEN, corpus.delta.file));
        const count = wasm.delta_record_count(delta);
        if (count !== corpus.delta.records.length) {
            throw new Error('delta record count mismatch');
        }
        console.log('delta: ok');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
