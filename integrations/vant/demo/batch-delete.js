#!/usr/bin/env node
/**
 * T23: delete 100 vectors in one connector batch and one MYCS3 save, then
 * verify none are searchable while sampled survivors still self-hit.
 *
 *   node integrations/vant/demo/batch-delete.js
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
const TARGET = path.resolve(HERE, 'data/vant-demo-batch-delete.mycs');
const REPORT_PATH = path.resolve(
    MYCELIUM_ROOT, 'labs/data/vant_batch_delete_report.json'
);
const BATCH_SIZE = 100;
const REMAINING_CHECK = 50;

const { create: createHash } = require(path.join(VANT_ROOT, 'lib/embedders/hash.js'));

const hash = createHash();
const embed = (text) => hash.generate(text);

function row(snapshot, index) {
    return snapshot.matrix.slice(index * snapshot.dim, (index + 1) * snapshot.dim);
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

    const baseline = await MyceliumSnapshot.load(TARGET);
    const before = baseline.count;
    const deleted = [];
    for (let index = 0; index < baseline.count && deleted.length < BATCH_SIZE; index += 1) {
        const id = baseline.keys[index];
        const vector = row(baseline, index);
        const top = baseline.search(vector, 1)[0];
        if (top && top.id === id) deleted.push({ id, vector });
    }
    if (deleted.length !== BATCH_SIZE) {
        throw new Error(`only found ${deleted.length} baseline self-hits`);
    }
    const deletedIds = deleted.map((item) => item.id);
    const deletedSet = new Set(deletedIds);

    const connector = new MyceliumSnapshotConnector({
        path: TARGET,
        embed,
        write: true
    });
    const health = await connector.connect();
    if (!health.connected) {
        throw new Error(`snapshot load failed: ${health.error}`);
    }

    const batchStart = Date.now();
    const removed = await connector.deleteBulk(deletedIds);
    const batchMs = Date.now() - batchStart;
    const saved = removed[0] || {};
    const compacted = await connector.compact();

    const reloaded = await MyceliumSnapshot.load(TARGET);
    const remainingKeys = new Set(reloaded.keys);
    const stillPresent = deletedIds.filter((id) => remainingKeys.has(id));
    let deletedQueryHits = 0;
    for (const item of deleted) {
        for (const hit of reloaded.search(item.vector, 5)) {
            if (deletedSet.has(hit.id)) deletedQueryHits += 1;
        }
    }

    let remainingChecked = 0;
    let remainingSelfHits = 0;
    for (let index = 0; index < baseline.count && remainingChecked < REMAINING_CHECK; index += 1) {
        const id = baseline.keys[index];
        if (deletedSet.has(id)) continue;
        const vector = row(baseline, index);
        const baselineTop = baseline.search(vector, 1)[0];
        if (!baselineTop || baselineTop.id !== id) continue;
        remainingChecked += 1;
        const reloadedTop = reloaded.search(vector, 1)[0];
        if (reloadedTop && reloadedTop.id === id) remainingSelfHits += 1;
    }

    const report = {
        generated_at: new Date().toISOString(),
        encoder: 'node',
        surface: 'connector.deleteBulk',
        batch_size: BATCH_SIZE,
        count_before: before,
        count_after: reloaded.count,
        batch_ms: batchMs,
        write_mode: saved.mode,
        delta_mb: saved.delta_mb,
        save_ms: compacted.save_ms,
        per_id_ms: Number((batchMs / BATCH_SIZE).toFixed(2)),
        reload_load_ms: reloaded.load_ms,
        removed: removed.length,
        still_present: stillPresent.length,
        deleted_query_hits: deletedQueryHits,
        remaining_checked: remainingChecked,
        remaining_self_hits: remainingSelfHits,
        snapshot_mb: Number((fs.statSync(TARGET).size / 1e6).toFixed(3))
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (removed.length !== BATCH_SIZE) {
        throw new Error(`removed ${removed.length} ids, expected ${BATCH_SIZE}`);
    }
    if (reloaded.count !== before - BATCH_SIZE) {
        throw new Error(`expected ${before - BATCH_SIZE} vectors, got ${reloaded.count}`);
    }
    if (stillPresent.length !== 0 || deletedQueryHits !== 0) {
        throw new Error('a deleted vector is still present or searchable');
    }
    if (remainingSelfHits !== remainingChecked) {
        throw new Error(`${remainingSelfHits}/${remainingChecked} remaining self-hits`);
    }
    if (!(saved.save_ms < 100)) {
        throw new Error(`save was ${saved.save_ms} ms, expected under 100 ms`);
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
