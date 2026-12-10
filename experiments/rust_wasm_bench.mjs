/**
 * Node benchmark for the wasm-bindgen build.
 *
 * Build first:
 *   cargo build --target wasm32-unknown-unknown --release --features wasm
 *   wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm \
 *     target/wasm32-unknown-unknown/release/mycelium_core.wasm
 *   wasm-opt -Oz /tmp/mycelium_wasm/mycelium_core_bg.wasm \
 *     -o /tmp/mycelium_wasm/mycelium_core_bg.wasm
 *
 * Usage: node experiments/rust_wasm_bench.mjs <iterations> [wasm-dir]
 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const fs = require('fs');
const path = require('path');
const __dirname = path.dirname(fileURLToPath(import.meta.url));

const { MyceliumSnapshot } = require(
    path.resolve(__dirname, '../integrations/vant/lib/mycelium-snapshot')
);

const ROOT = path.resolve(__dirname, '..');
const GOLDEN = path.join(ROOT, 'experiments/conformance/golden');

async function main() {
    const iterations = Number(process.argv[2] || 1000);
    const wasmDir = process.argv[3] || '/tmp/mycelium_wasm';
    const wasm = require(path.join(wasmDir, 'mycelium_core.js'));
    const corpus = JSON.parse(
        fs.readFileSync(path.join(ROOT, 'experiments/conformance/golden/corpus.json'), 'utf8')
    );
    const lanes = {};
    for (const [name, meta] of Object.entries(corpus.lanes)) {
        const snapshot = await MyceliumSnapshot.load(path.join(GOLDEN, meta.snapshot));
        const manifest = JSON.stringify(snapshot.manifest);
        const codec =
            snapshot.manifest.codec === 'packed-d4'
                ? new wasm.WasmD4(manifest)
                : new wasm.WasmE8(manifest);
        const vectors = corpus.vectors.map((vector) => Float64Array.from(vector));
        const codes = vectors.map((vector) => codec.encode(vector));
        for (let round = 0; round < 10; round += 1) {
            for (const vector of vectors) codec.encode(vector);
            for (const code of codes) codec.decode(code);
        }
        let start = process.hrtime.bigint();
        for (let round = 0; round < iterations; round += 1) {
            for (const vector of vectors) codec.encode(vector);
        }
        const encodeNs = Number(process.hrtime.bigint() - start) / (iterations * corpus.vectors.length);
        start = process.hrtime.bigint();
        for (let round = 0; round < iterations; round += 1) {
            for (const code of codes) codec.decode(code);
        }
        const decodeNs = Number(process.hrtime.bigint() - start) / (iterations * codes.length);
        lanes[name] = {
            encode_ns: encodeNs,
            decode_ns: decodeNs,
            code_nbytes: codec.code_nbytes,
        };
    }
    process.stdout.write(
        JSON.stringify({ implementation: 'rust-wasm', iterations, lanes }) + '\n'
    );
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
