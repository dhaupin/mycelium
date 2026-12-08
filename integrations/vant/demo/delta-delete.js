#!/usr/bin/env node
/**
 * T29: tombstone deletes in the delta journal, replay them on load, and keep
 * auto-compaction plus the manual full-save fallback.
 *
 *   node integrations/vant/demo/delta-delete.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot, readDelta } = require('../lib/mycelium-snapshot');

const HERE = __dirname;
const ROOT = path.resolve(HERE, '../../..');
const SOURCE = path.resolve(HERE, 'data/vant-demo.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-delete.mycs');
const DELTA = `${TARGET}.delta`;
const REPORT_PATH = path.resolve(ROOT, 'labs/data/delta_delete_report.json');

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
        id: `delta-${start + offset}`,
        vector: makeVector(start + offset + 1000, snapshot.dim),
        payload: { text: `delta ${start + offset}`, metadata: { index: start + offset } }
    }));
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
    const appended = snapshot.append(TARGET, itemsFor(snapshot, 0, 40), {
        auto_compact: false
    });
    const deletedIds = Array.from({ length: 20 }, (_, index) => `delta-${index}`);
    const deleted = snapshot.deleteBulk(TARGET, deletedIds, { auto_compact: false });
    const countAfterDelete = snapshot.count;

    const reloaded = await MyceliumSnapshot.load(TARGET);
    const deltaRecords = readDelta(DELTA);
    const deletedAbsent = deletedIds.every((id) => !reloaded.keys.includes(id));
    let deletedSearchAbsent = true;
    for (let index = 0; index < 20; index += 1) {
        const top = reloaded.search(makeVector(1000 + index, reloaded.dim), 1)[0];
        if (top && deletedIds.includes(top.id)) deletedSearchAbsent = false;
    }
    let survivorHits = 0;
    for (let index = 20; index < 40; index += 1) {
        const top = reloaded.search(makeVector(1000 + index, reloaded.dim), 1)[0];
        if (top && top.id === `delta-${index}`) survivorHits += 1;
    }

    const auto = snapshot.deleteBulk(
        TARGET,
        Array.from({ length: 10 }, (_, index) => `delta-${20 + index}`),
        { auto_compact: true, compact_records: 65 }
    );
    const autoDeltaGone = !fs.existsSync(DELTA);

    const manualAppend = snapshot.append(TARGET, itemsFor(snapshot, 40, 5), {
        auto_compact: false
    });
    const manualSave = snapshot.save(TARGET);
    const manualDeltaGone = !fs.existsSync(DELTA);
    const final = await MyceliumSnapshot.load(TARGET);

    const report = {
        generated_at: new Date().toISOString(),
        delta_version: reloaded.delta_version,
        appended: appended.appended,
        append_ms: appended.append_ms,
        tombstoned: deleted.tombstoned,
        removed: deleted.removed,
        delete_ms: deleted.delete_ms,
        count_after_delete: countAfterDelete,
        delta_records: reloaded.delta_records,
        delta_deletes: reloaded.delta_deletes,
        delta_mb: deleted.delta_mb,
        reload_count: reloaded.count,
        reload_ms: reloaded.load_ms,
        deleted_absent: deletedAbsent,
        deleted_search_absent: deletedSearchAbsent,
        survivor_hits: survivorHits,
        delta_delete_ops: deltaRecords.deletes,
        auto_tombstoned: auto.tombstoned,
        auto_compacted: Boolean(auto.compacted),
        auto_save_ms: auto.save_ms,
        auto_count: auto.count,
        auto_delta_removed: autoDeltaGone,
        manual_appended: manualAppend.appended,
        manual_save_ms: manualSave.save_ms,
        manual_delta_removed: manualDeltaGone,
        final_count: final.count,
        final_delta_records: final.delta_records
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (report.delta_version !== 3 || report.delta_delete_ops !== 20) {
        throw new Error('MYCD3 tombstones were not written');
    }
    if (reloaded.count !== 938 || !deletedAbsent || !deletedSearchAbsent) {
        throw new Error('deleted vectors survived delta replay');
    }
    if (survivorHits !== 20) {
        throw new Error(`${survivorHits}/20 survivors self-hit`);
    }
    if (!report.auto_compacted || !autoDeltaGone || auto.count !== 928) {
        throw new Error('delete auto-compaction did not run');
    }
    if (!manualDeltaGone || final.count !== 933) {
        throw new Error('manual save after delete did not compact');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
