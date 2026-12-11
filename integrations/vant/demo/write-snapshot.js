#!/usr/bin/env node
/**
 * T20: add a vector through Vant's VectorStorage, save MYCS3 from Node, reload,
 * and search it. No Python process is used once the source snapshot exists.
 *
 *   node integrations/vant/demo/write-snapshot.js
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
const TARGET = path.resolve(HERE, 'data/vant-demo-written.mycs');
const REPORT_PATH = path.resolve(
    MYCELIUM_ROOT, 'labs/data/vant_writable_report.json'
);
const PROBE_ID = 't20-node-probe';
const PROBE_TEXT = 'T20 writable snapshot probe: an E8 code written and saved by Node.';

const { VectorStorage } = require(path.join(VANT_ROOT, 'lib/storage/vector.js'));
const { create: createHash } = require(path.join(VANT_ROOT, 'lib/embedders/hash.js'));

const hash = createHash();
const embed = (text) => hash.generate(text);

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
    const baseBefore = fs.readFileSync(TARGET);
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

    const addStart = Date.now();
    const added = await store.addAsync(PROBE_ID, PROBE_TEXT, {
        title: 'T20 Node probe',
        path: 't20/write-snapshot'
    });
    const addMs = Date.now() - addStart;
    const baseUnchanged = fs.readFileSync(TARGET).equals(baseBefore);
    const compacted = await connector.compact();

    const searchStart = Date.now();
    const liveHits = await store.searchAsync(PROBE_TEXT, { topK: 3 });
    const liveSearchMs = Date.now() - searchStart;
    const liveSelfHit = liveHits.length > 0 && liveHits[0].id === PROBE_ID;

    const reloaded = await MyceliumSnapshot.load(TARGET);
    const vector = await embed(PROBE_TEXT);
    const reloadedHits = reloaded.search(vector, 3);
    const reloadedSelfHit =
        reloadedHits.length > 0 && reloadedHits[0].id === PROBE_ID;
    const record = reloaded.records.find((item) => item.id === PROBE_ID);

    const report = {
        generated_at: new Date().toISOString(),
        encoder: 'node',
        source: path.relative(MYCELIUM_ROOT, SOURCE),
        target: path.relative(MYCELIUM_ROOT, TARGET),
        snapshot_mb: Number((fs.statSync(TARGET).size / 1e6).toFixed(3)),
        count_before: before,
        count_after: reloaded.count,
        add_ms: addMs,
        write_mode: added.mode,
        base_unchanged: baseUnchanged,
        delta_mb: added.delta_mb,
        save_ms: compacted.save_ms,
        live_self_hit: liveSelfHit,
        reload_load_ms: reloaded.load_ms,
        reload_self_hit: reloadedSelfHit,
        search_ms: liveSearchMs,
        added: { id: PROBE_ID, text: record ? record.text : null }
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (!liveSelfHit || !reloadedSelfHit) {
        throw new Error('Node-written vector did not self-hit');
    }
    if (reloaded.count !== before + 1) {
        throw new Error(`expected ${before + 1} vectors, got ${reloaded.count}`);
    }
    if (!record || record.text !== PROBE_TEXT) {
        throw new Error('reloaded payload does not match the added vector');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
