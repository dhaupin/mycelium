import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { pythonCommand } from './python-command.mjs';

const require = createRequire(import.meta.url);
const {
    VectorShardedRemote,
    routeVectorShards
} = require('../integrations/vant/lib/mycelium-range');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PYTHON = `
import json
import sys
from pathlib import Path

import numpy as np

from mycelium.vector_shard import VectorShardedDB

root, output, summary = map(Path, sys.argv[1:4])
rng = np.random.default_rng(17)
vectors = rng.normal(size=(200, 8)).astype("float32")
records = [(f"k{index:05d}", vectors[index], {"i": index}) for index in range(200)]
db = VectorShardedDB.create(
    root / "db", records, 4, dim=8, seed=3, index="flat", compact=True, fsync=False
)
manifest = db.export_portable(output, format="mycs4")
query = vectors[17]
hits = db.search(query, k=5, nprobe=4)
summary.write_text(json.dumps({
    "query": query.tolist(),
    "expected": [hit.key for hit in hits],
    "shard_count": len(manifest["shards"]),
}))
db.close()
`;

function buildFixture() {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vector-fanout-'));
    const output = path.join(directory, 'portable');
    const summary = path.join(directory, 'summary.json');
    const result = spawnSync(
        pythonCommand(),
        ['-c', PYTHON, directory, output, summary],
        { cwd: ROOT, encoding: 'utf8' }
    );
    assert.equal(result.status, 0, result.stderr || result.stdout);
    return {
        directory: output,
        summary: JSON.parse(fs.readFileSync(summary, 'utf8'))
    };
}

function serve(directory) {
    const server = http.createServer((request, response) => {
        const name = decodeURIComponent(
            new URL(request.url, 'http://localhost').pathname
        ).replace(/^\/+/, '');
        const file = path.join(directory, name);
        if (!file.startsWith(directory) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
            response.writeHead(404);
            response.end();
            return;
        }
        const size = fs.statSync(file).size;
        if (request.method === 'HEAD') {
            response.writeHead(200, { 'Content-Length': size, ETag: '"v1"' });
            response.end();
            return;
        }
        const range = request.headers.range;
        if (!range) {
            response.writeHead(200, { 'Content-Length': size, ETag: '"v1"' });
            fs.createReadStream(file).pipe(response);
            return;
        }
        const [start, end] = range.replace('bytes=', '').split('-').map(Number);
        const body = fs.readFileSync(file).subarray(start, end + 1);
        response.writeHead(206, {
            'Content-Length': body.length,
            'Content-Range': `bytes ${start}-${end}/${size}`,
            ETag: '"v1"'
        });
        response.end(body);
    });
    return new Promise((resolve) => {
        server.listen(0, '127.0.0.1', () => resolve(server));
    });
}

test('Node vector fanout reads only probed MYCS4 shards', async () => {
    const fixture = buildFixture();
    const server = await serve(fixture.directory);
    try {
        const base = `http://127.0.0.1:${server.address().port}`;
        const remote = await VectorShardedRemote.open(base);
        assert.equal(remote.stats().count, 200);
        assert.equal(remote.stats().shards, fixture.summary.shard_count);

        const hits = await remote.search(fixture.summary.query, 5, 4);
        assert.deepEqual(hits.map((hit) => hit.key), fixture.summary.expected);
        assert.equal(remote.lastSearch.shards.length, 4);
        assert.ok(remote.lastSearch.bytesRead < remote.stats().totalBytes);

        remote.clearCache();
        const one = await remote.search(fixture.summary.query, 5, 1);
        assert.equal(remote.lastSearch.shards.length, 1);
        assert.equal(one.length, 5);
        assert.ok(remote.stats().bytesFraction < 1);
        assert.equal(remote.route(fixture.summary.query, 1).length, 1);
    } finally {
        await new Promise((resolve) => server.close(resolve));
        fs.rmSync(fixture.directory, { recursive: true, force: true });
    }
});

test('routeVectorShards validates nprobe and spec shape', () => {
    const spec = {
        schema: 'mycelium-vector-shard@1',
        dim: 2,
        shards: 2,
        metric: 'l2',
        centroids: [[0, 0], [10, 10]]
    };
    assert.deepEqual(routeVectorShards(spec, [1, 1], 1), [0]);
    assert.deepEqual(routeVectorShards(spec, [9, 9], 1), [1]);
    assert.throws(() => routeVectorShards(spec, [1, 1], 0), /nprobe/);
    assert.throws(() => routeVectorShards(spec, [1], 1), /2D/);
});
