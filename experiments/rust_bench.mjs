/**
 * Node side of the Rust spike benchmark.
 *
 * Usage: node experiments/rust_bench.mjs <iterations>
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

function makeCodec(manifest) {
    return manifest.codec === 'packed-d4'
        ? core.d4CodecFromManifest(manifest)
        : core.e8CodecFromManifest(manifest);
}

function encode(codec, vector) {
    return codec.codec === 'packed-d4'
        ? core.encodeD4(codec, vector)
        : core.encodeE8(codec, vector);
}

function decode(codec, bytes) {
    return codec.codec === 'packed-d4'
        ? core.decodeD4(codec, bytes)
        : core.decodeE8(codec, bytes);
}

async function main() {
    const iterations = Number(process.argv[2] || 1000);
    const corpus = JSON.parse(
        fs.readFileSync(path.join(ROOT, 'experiments/conformance/golden/corpus.json'), 'utf8')
    );
    const lanes = {};
    for (const [name, meta] of Object.entries(corpus.lanes)) {
        const snapshot = await MyceliumSnapshot.load(path.join(GOLDEN, meta.snapshot));
        const codec = makeCodec(snapshot.manifest);
        const codes = corpus.vectors.map((vector) => encode(codec, vector));
        for (let round = 0; round < 10; round += 1) {
            for (const vector of corpus.vectors) encode(codec, vector);
            for (const code of codes) decode(codec, code);
        }
        let start = process.hrtime.bigint();
        for (let round = 0; round < iterations; round += 1) {
            for (const vector of corpus.vectors) encode(codec, vector);
        }
        const encodeNs = Number(process.hrtime.bigint() - start) / (iterations * corpus.vectors.length);
        start = process.hrtime.bigint();
        for (let round = 0; round < iterations; round += 1) {
            for (const code of codes) decode(codec, code);
        }
        const decodeNs = Number(process.hrtime.bigint() - start) / (iterations * codes.length);
        lanes[name] = {
            encode_ns: encodeNs,
            decode_ns: decodeNs,
            code_nbytes: codec.nbytes,
        };
    }
    process.stdout.write(
        JSON.stringify({ implementation: 'node-js', iterations, lanes }) + '\n'
    );
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
