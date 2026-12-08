#!/usr/bin/env node
/**
 * T31 fixture: leave a MYCS3 snapshot plus a mixed MYCD3 delta for Python.
 *
 *   node integrations/vant/demo/delta-python.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot, readDelta } = require('../lib/mycelium-snapshot');

const HERE = __dirname;
const ROOT = path.resolve(HERE, '../../..');
const SOURCE = path.resolve(HERE, 'data/vant-demo-durable.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-python.mycs');
const DELTA = `${TARGET}.delta`;
const REPORT_PATH = path.resolve(ROOT, 'labs/data/python_delta_fixture.json');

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

(async () => {
    if (!fs.existsSync(SOURCE)) {
        execFileSync('node', [path.join(HERE, 'durable-save.js')], {
            cwd: ROOT,
            stdio: 'inherit'
        });
    }
    fs.rmSync(TARGET, { force: true });
    fs.rmSync(DELTA, { force: true });
    fs.copyFileSync(SOURCE, TARGET);

    const snapshot = await MyceliumSnapshot.load(TARGET);
    const items = Array.from({ length: 40 }, (_, index) => ({
        id: `py-${index}`,
        vector: makeVector(index + 3000, snapshot.dim),
        payload: { text: `python ${index}`, metadata: { index } }
    }));
    snapshot.append(TARGET, items, { auto_compact: false });
    const deleteIds = [
        ...snapshot.keys.slice(0, 10),
        ...Array.from({ length: 10 }, (_, index) => `py-${index}`)
    ];
    snapshot.deleteBulk(TARGET, deleteIds, { auto_compact: false });
    const records = readDelta(DELTA);
    const report = {
        generated_at: new Date().toISOString(),
        path: path.relative(ROOT, TARGET),
        source_format: fs.readFileSync(SOURCE).subarray(0, 6).toString().trim(),
        count: snapshot.count,
        keys: snapshot.keys,
        delta_version: records.version,
        delta_records: records.length,
        delta_deletes: records.deletes,
        delta_mb: Number((fs.statSync(DELTA).size / 1e6).toFixed(3))
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify({
        path: report.path,
        count: report.count,
        delta_version: report.delta_version,
        delta_records: report.delta_records,
        delta_deletes: report.delta_deletes,
        delta_mb: report.delta_mb
    }, null, 2));
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
