#!/usr/bin/env node
/**
 * T27: append 100 vectors to a delta journal, reload through the base + delta,
 * then compact with the full-snapshot fallback.
 *
 *   node integrations/vant/demo/delta-write.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');

const HERE = __dirname;
const MYCELIUM_ROOT = path.resolve(HERE, '../../..');
const SOURCE = path.resolve(HERE, 'data/vant-demo.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-delta.mycs');
const DELTA = `${TARGET}.delta`;
const REPORT_PATH = path.resolve(MYCELIUM_ROOT, 'labs/data/delta_report.json');
const APPEND_COUNT = 100;

function makeVector(seed, dim) {
    const vector = new Float32Array(dim);
    let state = seed >>> 0;
    for (let index = 0; index < dim; index += 1) {
        state ^= state << 13;
        state ^= state >>> 17;
        state ^= state << 5;
        vector[index] = (state / 0xffffffff) * 2 - 1;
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
    fs.rmSync(TARGET, { force: true });
    fs.rmSync(DELTA, { force: true });
    fs.copyFileSync(SOURCE, TARGET);

    const snapshot = await MyceliumSnapshot.load(TARGET);
    const sourceCount = snapshot.count;
    const items = Array.from({ length: APPEND_COUNT }, (_, index) => ({
        id: `delta-${index}`,
        vector: makeVector(1000 + index, snapshot.dim),
        payload: { text: `delta ${index}`, metadata: { index } }
    }));

    const append = snapshot.append(TARGET, items);
    const deltaExists = fs.existsSync(DELTA);
    const deltaBytes = deltaExists ? fs.statSync(DELTA).size : 0;
    const countAfterAppend = snapshot.count;

    const reloaded = await MyceliumSnapshot.load(TARGET);
    let selfHits = 0;
    for (const item of items) {
        const top = reloaded.search(item.vector, 1)[0];
        if (top && top.id === item.id) selfHits += 1;
    }

    const fullSave = snapshot.save(TARGET);
    const deltaRemoved = !fs.existsSync(DELTA);
    const compacted = await MyceliumSnapshot.load(TARGET);

    const report = {
        generated_at: new Date().toISOString(),
        source_count: sourceCount,
        appended: APPEND_COUNT,
        count_after_append: countAfterAppend,
        append_ms: append.append_ms,
        delta_mb: append.delta_mb,
        delta_bytes: deltaBytes,
        delta_exists: deltaExists,
        reload_count: reloaded.count,
        reload_delta_records: reloaded.delta_records,
        reload_load_ms: reloaded.load_ms,
        self_hits: selfHits,
        self_hit_ratio: Number((selfHits / APPEND_COUNT).toFixed(3)),
        full_save_ms: fullSave.save_ms,
        delta_removed: deltaRemoved,
        compacted_count: compacted.count,
        compacted_delta_records: compacted.delta_records,
        compacted_load_ms: compacted.load_ms,
        compacted_mb: fullSave.file_mb
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (countAfterAppend !== sourceCount + APPEND_COUNT) {
        throw new Error(`expected ${sourceCount + APPEND_COUNT}, got ${countAfterAppend}`);
    }
    if (!deltaExists || deltaBytes === 0) {
        throw new Error('delta journal was not written');
    }
    if (reloaded.count !== countAfterAppend || reloaded.delta_records !== APPEND_COUNT) {
        throw new Error('base + delta reload did not restore the appended vectors');
    }
    if (selfHits !== APPEND_COUNT) {
        throw new Error(`${selfHits}/${APPEND_COUNT} delta self-hits`);
    }
    if (!deltaRemoved || compacted.count !== countAfterAppend || compacted.delta_records !== 0) {
        throw new Error('full save did not compact and remove the delta');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
