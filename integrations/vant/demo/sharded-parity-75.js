#!/usr/bin/env node
'use strict';

/**
 * Cross-language probe for a 7+5 E8 (e8.v1.d*.b8.q7.r5) portable shard set.
 *
 * Loads a top-level shard manifest through ShardedSnapshot, reports the
 * per-shard record (keys, payloads, codec, code_nbytes, checksums, size) plus
 * the merged global top-k, and supports a broken-case mode so the driver can
 * confirm malformed shard sets fail closed.
 *
 * Usage:
 *   node integrations/vant/demo/sharded-parity-75.js \
 *     --manifest <manifest.json> --queries <queries.json> [--top-k 10]
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { ShardedSnapshot } = require('../lib/sharded-snapshot');

function arg(name, fallback) {
    const index = process.argv.indexOf(`--${name}`);
    return index === -1 ? fallback : process.argv[index + 1];
}

function sha256(buffer) {
    return crypto.createHash('sha256').update(buffer).digest('hex');
}

function topK(snapshot, queries, limit) {
    return queries.map((query) => ({
        query: query.name,
        hits: snapshot
            .search(query.vector, limit)
            .map((hit) => ({
                id: hit.id,
                distance: hit.distance,
                shard: hit.shard
            }))
    }));
}

async function main() {
    const manifestPath = arg('manifest');
    const queriesPath = arg('queries');
    const limit = Number(arg('top-k', '10'));
    if (!manifestPath || !queriesPath) {
        throw new Error('usage: sharded-parity-75.js --manifest <path> --queries <path>');
    }
    const directory = path.dirname(manifestPath);
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    const queries = JSON.parse(fs.readFileSync(queriesPath, 'utf8'));

    const snapshot = await ShardedSnapshot.load(directory);
    const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const ranked = topK(snapshot, queries, limit);
    const searchMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - start;

    const shards = snapshot.snapshots.map((shard, index) => {
        const entry = manifest.shards[index];
        const file = path.join(directory, entry.file);
        return {
            id: entry.id,
            file: entry.file,
            count: shard.count,
            codec: shard.codec,
            code_nbytes: shard.codeNbytes,
            checksum: shard.checksum,
            file_bytes: fs.statSync(file).size,
            file_sha256: sha256(fs.readFileSync(file)),
            manifest_sha256: entry.sha256,
            codes_sha256: sha256(Buffer.from(shard.codes)),
            keys: shard.keys,
            payloads: shard.payloads
        };
    });

    process.stdout.write(
        `${JSON.stringify(
            {
                schema: 'mycelium-shard-parity@1',
                count: snapshot.count,
                dim: snapshot.dim,
                shard_count: snapshot.shard_count,
                load_ms: snapshot.load_ms,
                search_ms: Number(searchMs.toFixed(3)),
                top_k: ranked,
                top_k_ids: ranked.map((entry) => entry.hits.map((hit) => hit.id)),
                shards
            },
            null,
            2
        )}\n`
    );
}

main().catch((error) => {
    process.stderr.write(`${error.message}\n`);
    process.exit(1);
});
