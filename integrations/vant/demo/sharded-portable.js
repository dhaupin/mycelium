#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');
const { ShardedSnapshot } = require('../lib/sharded-snapshot');

async function main() {
    const args = process.argv.slice(2);
    const manifest = args[args.indexOf('--manifest') + 1];
    const queries = JSON.parse(fs.readFileSync(args[args.indexOf('--queries') + 1], 'utf8'));
    if (!manifest) throw new Error('usage: sharded-portable.js --manifest <manifest.json> --queries <queries.json>');
    const snapshot = await ShardedSnapshot.load(path.dirname(manifest));
    const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const results = queries.map((query) => snapshot.search(query, 10).map((match) => match.id));
    const searchMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - start;
    process.stdout.write(JSON.stringify({
        count: snapshot.count,
        dim: snapshot.dim,
        shard_count: snapshot.shard_count,
        load_ms: snapshot.load_ms,
        search_ms: Number(searchMs.toFixed(3)),
        results,
    }));
}

main().catch((error) => {
    console.error(error.stack || String(error));
    process.exit(1);
});
