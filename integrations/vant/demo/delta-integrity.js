#!/usr/bin/env node
/**
 * T28: delta CRC integrity, truncation rejection, auto-compaction, and the
 * manual full-save fallback.
 *
 *   node integrations/vant/demo/delta-integrity.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');

const HERE = __dirname;
const ROOT = path.resolve(HERE, '../../..');
const SOURCE = path.resolve(HERE, 'data/vant-demo.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-integrity.mycs');
const DELTA = `${TARGET}.delta`;
const CORRUPT = path.resolve(HERE, 'data/vant-demo-corrupt.mycs');
const CORRUPT_DELTA = `${CORRUPT}.delta`;
const TRUNCATED = path.resolve(HERE, 'data/vant-demo-truncated.mycs');
const TRUNCATED_DELTA = `${TRUNCATED}.delta`;
const REPORT_PATH = path.resolve(ROOT, 'labs/data/delta_integrity_report.json');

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

function itemsFor(snapshot, start, count) {
    return Array.from({ length: count }, (_, offset) => ({
        id: `integrity-${start + offset}`,
        vector: makeVector(start + offset + 1000, snapshot.dim),
        payload: { text: `integrity ${start + offset}`, metadata: { index: start + offset } }
    }));
}

async function rejection(file) {
    try {
        await MyceliumSnapshot.load(file);
        return null;
    } catch (error) {
        return error.message;
    }
}

async function main() {
    if (!fs.existsSync(SOURCE)) {
        execFileSync('node', [path.join(HERE, 'search-snapshot.js')], {
            cwd: ROOT,
            stdio: 'inherit'
        });
    }
    fs.rmSync(TARGET, { force: true });
    fs.rmSync(DELTA, { force: true });
    fs.copyFileSync(SOURCE, TARGET);

    const snapshot = await MyceliumSnapshot.load(TARGET);
    const initial = snapshot.append(TARGET, itemsFor(snapshot, 0, 40), {
        auto_compact: false
    });
    const magic = fs.readFileSync(DELTA).subarray(0, 6).toString('utf8');

    fs.copyFileSync(TARGET, CORRUPT);
    fs.copyFileSync(DELTA, CORRUPT_DELTA);
    const corruptBytes = fs.readFileSync(CORRUPT_DELTA);
    corruptBytes[Math.floor(corruptBytes.length / 2)] ^= 0xff;
    fs.writeFileSync(CORRUPT_DELTA, corruptBytes);
    const corruptError = await rejection(CORRUPT);

    fs.copyFileSync(TARGET, TRUNCATED);
    fs.copyFileSync(DELTA, TRUNCATED_DELTA);
    fs.truncateSync(TRUNCATED_DELTA, fs.statSync(TRUNCATED_DELTA).size - 8);
    const truncatedError = await rejection(TRUNCATED);

    const auto = snapshot.append(TARGET, itemsFor(snapshot, 40, 40), {
        auto_compact: true,
        compact_records: 64
    });
    const autoDeltaGone = !fs.existsSync(DELTA);

    const manualAppend = snapshot.append(TARGET, itemsFor(snapshot, 80, 10), {
        auto_compact: false
    });
    const manualSave = snapshot.save(TARGET);
    const manualDeltaGone = !fs.existsSync(DELTA);
    const final = await MyceliumSnapshot.load(TARGET);

    const report = {
        generated_at: new Date().toISOString(),
        delta_magic: magic,
        delta_version: initial.delta_version,
        initial_appended: initial.appended,
        initial_append_ms: initial.append_ms,
        initial_delta_mb: initial.delta_mb,
        corrupt_rejected: corruptError !== null,
        corrupt_error: corruptError,
        truncated_rejected: truncatedError !== null,
        truncated_error: truncatedError,
        auto_appended: auto.appended,
        auto_records_before: auto.delta_records_before,
        auto_compacted: Boolean(auto.compacted),
        auto_save_ms: auto.save_ms,
        auto_count: auto.count,
        auto_delta_removed: autoDeltaGone,
        manual_appended: manualAppend.appended,
        manual_append_ms: manualAppend.append_ms,
        manual_saved: manualSave.mode === 'full',
        manual_save_ms: manualSave.save_ms,
        manual_delta_removed: manualDeltaGone,
        final_count: final.count,
        final_delta_records: final.delta_records
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (!['MYCD2\n', 'MYCD3\n'].includes(magic) || ![2, 3].includes(report.delta_version)) {
        throw new Error(`unexpected delta format: ${magic}`);
    }
    if (!report.corrupt_rejected || !String(corruptError).includes('checksum')) {
        throw new Error(`corrupt delta was not rejected: ${corruptError}`);
    }
    if (!report.truncated_rejected || !String(truncatedError).includes('truncated')) {
        throw new Error(`truncated delta was not rejected: ${truncatedError}`);
    }
    if (!report.auto_compacted || !autoDeltaGone || auto.count !== 998) {
        throw new Error('auto-compaction did not run');
    }
    if (!report.manual_saved || !manualDeltaGone || final.count !== 1008) {
        throw new Error('manual save did not compact');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
