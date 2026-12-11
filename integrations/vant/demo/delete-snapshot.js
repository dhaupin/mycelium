#!/usr/bin/env node
/**
 * T22: delete one vector through Vant's VectorStorage, save MYCS3 from Node,
 * reload, and verify the deleted vector is gone while remaining vectors still
 * self-hit.
 *
 *   node integrations/vant/demo/delete-snapshot.js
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
const TARGET = path.resolve(HERE, 'data/vant-demo-delete.mycs');
const REPORT_PATH = path.resolve(
    MYCELIUM_ROOT, 'labs/data/vant_delete_report.json'
);
const DELETE_INDEX = 10;
const REMAINING_CHECK = 50;

const { VectorStorage } = require(path.join(VANT_ROOT, 'lib/storage/vector.js'));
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
    const deletedId = baseline.keys[DELETE_INDEX];
    const deletedVector = row(baseline, DELETE_INDEX);
    const beforeTop = baseline.search(deletedVector, 1)[0];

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

    const deleteStart = Date.now();
    const deleted = store.delete(deletedId);
    const deleteMs = Date.now() - deleteStart;
    const compacted = await connector.compact();

    const reloaded = await MyceliumSnapshot.load(TARGET);
    const deletedPresent = reloaded.keys.includes(deletedId);
    const deletedHits = reloaded.search(deletedVector, 5);
    const deletedGone = deletedHits.every((hit) => hit.id !== deletedId);

    let remainingChecked = 0;
    let remainingSelfHits = 0;
    for (let index = 0; index < baseline.count && remainingChecked < REMAINING_CHECK; index += 1) {
        if (index === DELETE_INDEX) continue;
        const id = baseline.keys[index];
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
        surface: 'VectorStorage.delete',
        count_before: before,
        count_after: reloaded.count,
        deleted_id: deletedId,
        deleted_before_self_hit: Boolean(beforeTop && beforeTop.id === deletedId),
        deleted_removed: !deletedPresent && deletedGone,
        deleted_query_top: deletedHits[0] ? deletedHits[0].id : null,
        delete_ms: deleteMs,
        write_mode: deleted.mode,
        delta_mb: deleted.delta_mb,
        save_ms: compacted.save_ms,
        reload_load_ms: reloaded.load_ms,
        remaining_checked: remainingChecked,
        remaining_self_hits: remainingSelfHits,
        snapshot_mb: Number((fs.statSync(TARGET).size / 1e6).toFixed(3))
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (!deleted.success) {
        throw new Error(`delete failed: ${JSON.stringify(deleted)}`);
    }
    if (reloaded.count !== before - 1) {
        throw new Error(`expected ${before - 1} vectors, got ${reloaded.count}`);
    }
    if (deletedPresent || !deletedGone) {
        throw new Error('deleted vector is still searchable');
    }
    if (remainingSelfHits !== remainingChecked) {
        throw new Error(`${remainingSelfHits}/${remainingChecked} remaining self-hits`);
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
