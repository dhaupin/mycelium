#!/usr/bin/env node
/**
 * T30: replay a delta in one batched rebuild and compare it with the old
 * per-record path.
 *
 *   node integrations/vant/demo/delta-replay.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot, readDelta } = require('../lib/mycelium-snapshot');

const HERE = __dirname;
const ROOT = path.resolve(HERE, '../../..');
const SOURCE = path.resolve(HERE, 'data/vant-demo.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-replay.mycs');
const BASE = path.resolve(HERE, 'data/vant-demo-replay-base.mycs');
const DELTA = `${TARGET}.delta`;
const REPORT_PATH = path.resolve(ROOT, 'labs/data/delta_replay_report.json');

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

function itemsFor(snapshot, count) {
    return Array.from({ length: count }, (_, index) => ({
        id: `replay-${index}`,
        vector: makeVector(index + 2000, snapshot.dim),
        payload: { text: `replay ${index}`, metadata: { index } }
    }));
}

function expectedKeys(baseKeys, records) {
    const keys = [...baseKeys];
    for (const record of records) {
        if (record.op === 2) {
            let write = 0;
            for (let index = 0; index < keys.length; index += 1) {
                if (keys[index] !== record.id) {
                    keys[write] = keys[index];
                    write += 1;
                }
            }
            keys.length = write;
        } else {
            keys.push(record.id);
        }
    }
    return keys;
}

async function main() {
    if (!fs.existsSync(SOURCE)) {
        execFileSync('node', [path.join(HERE, 'search-snapshot.js')], {
            cwd: ROOT,
            stdio: 'inherit'
        });
    }
    for (const file of [TARGET, BASE]) {
        fs.rmSync(file, { force: true });
        fs.rmSync(`${file}.delta`, { force: true });
        fs.copyFileSync(SOURCE, file);
    }

    const snapshot = await MyceliumSnapshot.load(TARGET);
    const baseKeys = [...snapshot.keys];
    snapshot.append(TARGET, itemsFor(snapshot, 100), { auto_compact: false });
    const deleteIds = [
        ...snapshot.keys.slice(0, 50),
        ...Array.from({ length: 50 }, (_, index) => `replay-${index}`)
    ];
    snapshot.deleteBulk(TARGET, deleteIds, { auto_compact: false });
    const records = readDelta(DELTA);
    const deltaMb = Number((fs.statSync(DELTA).size / 1e6).toFixed(3));

    const batch = await MyceliumSnapshot.load(TARGET);
    const expected = expectedKeys(baseKeys, records);
    const sameKeys = JSON.stringify(batch.keys) === JSON.stringify(expected);

    const sequential = await MyceliumSnapshot.load(BASE);
    const baseLoadMs = sequential.load_ms;
    const seqStart = typeof performance !== 'undefined' ? performance.now() : Date.now();
    for (const record of records) {
        if (record.op === 2) {
            sequential.deleteMany([record.id]);
        } else {
            sequential.addMany([record]);
        }
    }
    const sequentialReplayMs = Number(
        ((typeof performance !== 'undefined' ? performance.now() : Date.now()) - seqStart).toFixed(1)
    );
    const sequentialTotalMs = Number((baseLoadMs + sequentialReplayMs).toFixed(1));
    const sameSequential = JSON.stringify(batch.keys) === JSON.stringify(sequential.keys);

    const manual = snapshot.save(TARGET);
    const final = await MyceliumSnapshot.load(TARGET);
    const report = {
        generated_at: new Date().toISOString(),
        records: records.length,
        puts: records.filter((record) => record.op === 1).length,
        deletes: records.deletes,
        delta_mb: deltaMb,
        count: batch.count,
        same_keys: sameKeys,
        same_sequential: sameSequential,
        batch_load_ms: batch.load_ms,
        base_load_ms: baseLoadMs,
        sequential_replay_ms: sequentialReplayMs,
        sequential_total_ms: sequentialTotalMs,
        speedup: Number((sequentialTotalMs / batch.load_ms).toFixed(1)),
        manual_save_ms: manual.save_ms,
        manual_delta_removed: manual.delta_removed,
        final_count: final.count,
        final_delta_records: final.delta_records
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (records.length !== 200 || records.deletes !== 100) {
        throw new Error('expected 200 records with 100 tombstones');
    }
    if (batch.count !== 918 || !sameKeys || !sameSequential) {
        throw new Error('batched replay differs from sequential replay');
    }
    if (!(batch.load_ms < sequentialTotalMs)) {
        throw new Error('batched replay was not faster');
    }
    if (!report.manual_delta_removed || final.count !== 918 || final.delta_records !== 0) {
        throw new Error('manual save after replay did not compact');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
