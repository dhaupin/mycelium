#!/usr/bin/env node
/**
 * T18: load the exported Mycelium snapshot in Node, with no sidecar/Python
 * process. The Python exporter runs once to turn the compact .npz into MYCS1;
 * search is then entirely local to Node through Vant's VectorStorage.
 *
 *   node integrations/vant/demo/search-snapshot.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs/promises');
const path = require('path');

const { MyceliumSnapshotConnector } = require('../lib/connectors/mycelium-snapshot');

const HERE = __dirname;
const MYCELIUM_ROOT = path.resolve(HERE, '../../..');
const VANT_ROOT = path.resolve(
    process.env.VANT_ROOT || path.join(MYCELIUM_ROOT, '..', 'vant')
);
const DATA_PATH = path.resolve(
    HERE, '../srv/mycelium-sidecar/data/vant-demo.npz'
);
const SNAPSHOT_PATH = path.resolve(HERE, 'data/vant-demo.mycs');
const REPORT_PATH = path.resolve(
    MYCELIUM_ROOT, 'labs/data/vant_snapshot_report.json'
);
const DIM = 384;

const { VectorStorage } = require(path.join(VANT_ROOT, 'lib/storage/vector.js'));
const { create: createHash } = require(path.join(VANT_ROOT, 'lib/embedders/hash.js'));

const hash = createHash();
const embed = (text) => hash.generate(text);

async function ensureSnapshot() {
    try {
        await fs.access(DATA_PATH);
    } catch (error) {
        console.log('no compact snapshot yet; running the sidecar demo to build it');
        execFileSync('node', [path.join(HERE, 'index-vant.js')], {
            cwd: MYCELIUM_ROOT,
            stdio: 'inherit'
        });
    }
    await fs.mkdir(path.dirname(SNAPSHOT_PATH), { recursive: true });
    execFileSync(
        'python3',
        ['-m', 'mycelium.portable', DATA_PATH, SNAPSHOT_PATH],
        { cwd: MYCELIUM_ROOT, stdio: 'inherit' }
    );
}

async function main() {
    if (process.env.MYCELIUM_SKIP_EXPORT === '1') {
        await fs.access(SNAPSHOT_PATH);
    } else {
        await ensureSnapshot();
    }
    const connector = new MyceliumSnapshotConnector({
        path: SNAPSHOT_PATH,
        embed,
        dim: DIM
    });
    const health = await connector.connect();
    if (!health.connected) {
        throw new Error(`snapshot load failed: ${health.error}`);
    }
    const snapshot = connector.snapshot;
    const store = new VectorStorage({ connector });
    const snapshotStat = await fs.stat(SNAPSHOT_PATH);

    const selfHits = await store.searchAsync(snapshot.records[0].text, { topK: 3 });
    const selfHit = selfHits.length > 0 && selfHits[0].id === snapshot.records[0].id;

    const queries = [
        'How does Vant persist memory across restarts?',
        'write-ahead log replay and snapshots',
        'sidecar contract token health endpoint',
        'icosahedral geometry addressing',
        'agent crews and MCP doors'
    ];
    const results = [];
    let searchTotalMs = 0;
    for (const query of queries) {
        const start = Date.now();
        const hits = await store.searchAsync(query, { topK: 3 });
        const elapsed = Date.now() - start;
        searchTotalMs += elapsed;
        results.push({
            query,
            ms: elapsed,
            hits: hits.map((hit) => ({
                id: hit.id,
                score: hit.score,
                title: hit.metadata && hit.metadata.title,
                path: hit.metadata && hit.metadata.path
            }))
        });
    }

    const report = {
        generated_at: new Date().toISOString(),
        vant_root: path.relative(MYCELIUM_ROOT, VANT_ROOT),
        snapshot: path.relative(MYCELIUM_ROOT, SNAPSHOT_PATH),
        snapshot_mb: Number((snapshotStat.size / 1e6).toFixed(3)),
        count: snapshot.count,
        dim: snapshot.dim,
        load_ms: snapshot.load_ms,
        self_hit: selfHit,
        search_ms_avg: Number((searchTotalMs / queries.length).toFixed(1)),
        queries: results
    };
    await fs.mkdir(path.dirname(REPORT_PATH), { recursive: true });
    await fs.writeFile(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));
    if (!selfHit) throw new Error('exact-chunk self-hit failed');
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
