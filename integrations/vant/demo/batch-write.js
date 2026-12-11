#!/usr/bin/env node
/**
 * T21: add 100 vectors in one connector batch and one MYCS3 save.
 *
 * Uses Vant's VectorStorage.addBulk when the local patch delegates to a
 * connector batch method; otherwise calls connector.addBulk directly. No
 * Python process is used once the source snapshot exists.
 *
 *   node integrations/vant/demo/batch-write.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');
const { MyceliumSnapshotConnector } = require('../lib/connectors/mycelium-snapshot');

const HERE = __dirname;
const MYCELIUM_ROOT = path.resolve(HERE, '../../..');
const VANT_ROOT = path.resolve(
    process.env.VANT_ROOT || path.join(MYCELIUM_ROOT, '..', 'vant')
);
const SOURCE = path.resolve(HERE, 'data/vant-demo.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-batch.mycs');
const REPORT_PATH = path.resolve(
    MYCELIUM_ROOT, 'labs/data/vant_batch_report.json'
);
const BATCH_SIZE = 100;

const { VectorStorage } = require(path.join(VANT_ROOT, 'lib/storage/vector.js'));
const { create: createHash } = require(path.join(VANT_ROOT, 'lib/embedders/hash.js'));

const hash = createHash();
const embed = (text) => hash.generate(text);

function makeVector(seed) {
    const vector = new Float32Array(384);
    let state = (seed * 2654435761) >>> 0;
    let norm = 0;
    for (let coord = 0; coord < vector.length; coord += 1) {
        state = (state * 1664525 + 1013904223) >>> 0;
        const value = state / 0xffffffff - 0.5;
        vector[coord] = value;
        norm += value * value;
    }
    norm = Math.sqrt(norm);
    for (let coord = 0; coord < vector.length; coord += 1) {
        vector[coord] /= norm;
    }
    return vector;
}

async function main() {
    if (!fs.existsSync(SOURCE)) {
        console.log('building the source snapshot with the read demo');
        execFileSync('node', [path.join(HERE, 'search-snapshot.js')], {
            cwd: MYCELIUM_ROOT,
            stdio: 'inherit'
        });
    }
    fs.mkdirSync(path.dirname(TARGET), { recursive: true });
    fs.copyFileSync(SOURCE, TARGET);

    const before = (await MyceliumSnapshot.load(TARGET)).count;
    const connector = new MyceliumSnapshotConnector({
        path: TARGET,
        embed,
        write: true
    });
    const health = await connector.connect();
    if (!health.connected) {
        throw new Error(`snapshot load failed: ${health.error}`);
    }
    const store = new VectorStorage({ connector });
    const docs = Array.from({ length: BATCH_SIZE }, (_, index) => ({
        id: `t21-batch-${index}`,
        text: `T21 batch vector ${index}: packed E8 codes and payloads written in one Node save key-${index}.`,
        metadata: { batch: 't21', index }
    }));
    const vectors = docs.map((_, index) => makeVector(index + 1));
    docs.forEach((doc, index) => {
        doc.metadata.vector = vectors[index];
    });

    const batchStart = Date.now();
    const delegates = /connector\.addBulk/.test(store.addBulk.toString());
    const added = delegates
        ? await store.addBulk(docs)
        : await connector.addBulk(docs);
    const batchMs = Date.now() - batchStart;
    const saved = added[0] || {};
    const compacted = await connector.compact();

    const reloaded = await MyceliumSnapshot.load(TARGET);
    let selfHits = 0;
    const misses = [];
    for (let index = 0; index < docs.length; index += 1) {
        const top = reloaded.search(vectors[index], 1)[0];
        if (top && top.id === docs[index].id) {
            selfHits += 1;
        } else {
            misses.push({ expected: docs[index].id, got: top ? top.id : null });
        }
    }

    const report = {
        generated_at: new Date().toISOString(),
        encoder: 'node',
        surface: delegates ? 'VectorStorage.addBulk' : 'connector.addBulk',
        batch_size: BATCH_SIZE,
        count_before: before,
        count_after: reloaded.count,
        batch_ms: batchMs,
        write_mode: saved.mode,
        delta_mb: saved.delta_mb,
        save_ms: compacted.save_ms,
        per_vector_ms: Number((batchMs / BATCH_SIZE).toFixed(2)),
        reload_load_ms: reloaded.load_ms,
        self_hits: selfHits,
        self_hit_ratio: Number((selfHits / BATCH_SIZE).toFixed(3)),
        misses,
        snapshot_mb: Number((fs.statSync(TARGET).size / 1e6).toFixed(3))
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (reloaded.count !== before + BATCH_SIZE) {
        throw new Error(`expected ${before + BATCH_SIZE} vectors, got ${reloaded.count}`);
    }
    if (selfHits !== BATCH_SIZE) {
        throw new Error(`${selfHits}/${BATCH_SIZE} batch vectors self-hit`);
    }
    if (!(saved.save_ms < 100)) {
        throw new Error(`save was ${saved.save_ms} ms, expected under 100 ms`);
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
