#!/usr/bin/env node
/**
 * End-to-end Vant + Mycelium demo.
 *
 * Starts the Python sidecar, indexes a slice of Vant's documentation through
 * Vant's real VectorStorage, searches it, and writes a report.
 *
 *   node integrations/vant/demo/index-vant.js
 *   VANT_ROOT=/path/to/vant node integrations/vant/demo/index-vant.js
 */

const { spawn } = require('child_process');
const fs = require('fs/promises');
const path = require('path');

const { MyceliumConnector } = require('../lib/connectors/mycelium');
const { MyceliumAdapter } = require('../lib/adapters/mycelium');

const HERE = __dirname;
const MYCELIUM_ROOT = path.resolve(HERE, '../../..');
const VANT_ROOT = path.resolve(
    process.env.VANT_ROOT || path.join(MYCELIUM_ROOT, '..', 'vant')
);
const SIDECAR_DIR = path.resolve(HERE, '../srv/mycelium-sidecar');
const SIDECAR_MAIN = path.join(SIDECAR_DIR, 'main.py');
const DATA_PATH = path.join(SIDECAR_DIR, 'data', 'vant-demo.npz');
const REPORT_PATH = path.join(MYCELIUM_ROOT, 'labs', 'data', 'vant_sidecar_report.json');
const PORT = Number(process.env.MYCELIUM_SIDECAR_PORT || 8765);
const URL = `http://127.0.0.1:${PORT}`;
const DIM = 384;

const { VectorStorage } = require(path.join(VANT_ROOT, 'lib/storage/vector.js'));
const { create: createHash } = require(path.join(VANT_ROOT, 'lib/embedders/hash.js'));

const hash = createHash();
const embed = (text) => hash.generate(text);

function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForSidecar(child) {
    for (let attempt = 0; attempt < 120; attempt += 1) {
        if (child.exitCode !== null) {
            throw new Error(`sidecar exited with code ${child.exitCode}`);
        }
        try {
            const response = await fetch(`${URL}/health`);
            if (response.ok) return response.json();
        } catch (error) {
            // not up yet
        }
        await sleep(100);
    }
    throw new Error(`sidecar did not become healthy at ${URL}`);
}

async function main() {
    await fs.mkdir(path.dirname(DATA_PATH), { recursive: true });
    await fs.rm(DATA_PATH, { force: true });
    await fs.rm(`${DATA_PATH}.wal`, { force: true });

    const child = spawn(
        'python3',
        [SIDECAR_MAIN, '--port', String(PORT), '--path', DATA_PATH, '--dim', String(DIM)],
        {
            cwd: SIDECAR_DIR,
            env: { ...process.env, PYTHONUNBUFFERED: '1' },
            stdio: ['ignore', 'pipe', 'pipe']
        }
    );
    child.stdout.on('data', (data) => process.stdout.write(`[sidecar] ${data}`));
    child.stderr.on('data', (data) => process.stderr.write(`[sidecar] ${data}`));

    const connector = new MyceliumConnector({ url: URL, embed, dim: DIM });
    const adapter = new MyceliumAdapter({ VectorStorage, connector });

    try {
        const health = await waitForSidecar(child);
        const healthReport = { ...health };
        delete healthReport.path;
        const connected = await adapter.connect();
        if (!connected.connected) {
            throw new Error(`connector could not connect: ${connected.error}`);
        }

        const viaStorage = process.env.MYCELIUM_DEMO_VIA_STORAGE === '1';
        const indexStart = Date.now();
        const indexed = await adapter.indexBrain(path.join(VANT_ROOT, 'docs'), {
            maxFiles: 120,
            chunkChars: 900,
            viaStorage
        });
        const indexMs = Date.now() - indexStart;
        const flush = await adapter.close();
        const flushReport = { ...flush };
        delete flushReport.path;

        if (indexed.documents.length === 0) {
            throw new Error(`no documents found under ${path.join(VANT_ROOT, 'docs')}`);
        }

        const selfQuery = indexed.documents[0].text.slice(0, 600);
        const selfHits = await adapter.search(selfQuery, { topK: 3 });
        const selfHit = selfHits.length > 0 && selfHits[0].id === indexed.documents[0].id;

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
            const hits = await adapter.search(query, { topK: 3 });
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
            docs_root: path.relative(MYCELIUM_ROOT, path.join(VANT_ROOT, 'docs')),
            sidecar: { url: URL, health: healthReport },
            files: indexed.files,
            documents: indexed.documents.length,
            dim: DIM,
            via_storage: viaStorage,
            index_ms: indexMs,
            flush: flushReport,
            self_hit: selfHit,
            search_ms_avg: Number((searchTotalMs / queries.length).toFixed(1)),
            queries: results
        };
        await fs.mkdir(path.dirname(REPORT_PATH), { recursive: true });
        await fs.writeFile(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
        console.log(JSON.stringify(report, null, 2));
        if (!selfHit) {
            throw new Error('exact-chunk self-hit failed');
        }
    } finally {
        try {
            await fetch(`${URL}/stop`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        } catch (error) {
            // sidecar already gone
        }
        await sleep(200);
        if (child.exitCode === null) child.kill('SIGTERM');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
