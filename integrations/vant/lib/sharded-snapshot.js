/**
 * Read-only fanout over a top-level shard manifest and per-shard `MYCS3` files.
 * Shards are key-hash storage partitions; this reader only merges top-k.
 */
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('./mycelium-snapshot');

function now() {
    return typeof performance !== 'undefined' ? performance.now() : Date.now();
}

function sha256(file) {
    return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

class ShardedSnapshot {
    constructor(manifest, snapshots, directory) {
        this.manifest = manifest;
        this.snapshots = snapshots;
        this.directory = directory;
        this.dim = manifest.dim;
        this.shard_count = manifest.shard_count;
        this.count = snapshots.reduce((total, snapshot) => total + snapshot.count, 0);
    }

    static async load(directory) {
        const start = now();
        const manifestPath = path.join(directory, 'manifest.json');
        const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
        if (manifest.schema !== 'mycelium-shard-portable@1') {
            throw new Error(`unsupported shard manifest schema: ${manifest.schema}`);
        }
        if (manifest.shard_count !== manifest.shards.length) {
            throw new Error('shard count does not match manifest entries');
        }
        const snapshots = [];
        for (const entry of manifest.shards) {
            const file = path.join(directory, entry.file);
            if (!fs.existsSync(file)) throw new Error(`missing shard: ${file}`);
            if (sha256(file) !== entry.sha256) {
                throw new Error(`shard checksum mismatch: ${file}`);
            }
            const snapshot = await MyceliumSnapshot.load(file);
            if (snapshot.dim !== manifest.dim) {
                throw new Error(`shard dimension mismatch: ${file}`);
            }
            snapshots.push(snapshot);
        }
        const sharded = new ShardedSnapshot(manifest, snapshots, directory);
        sharded.load_ms = Number((now() - start).toFixed(1));
        return sharded;
    }

    search(vector, topK = 5) {
        const limit = Math.max(0, Math.floor(Number(topK) || 5));
        const matches = [];
        this.snapshots.forEach((snapshot, shard) => {
            for (const match of snapshot.search(vector, limit)) {
                matches.push({ ...match, shard });
            }
        });
        matches.sort((left, right) => left.distance - right.distance || left.id.localeCompare(right.id));
        return matches.slice(0, limit);
    }
}

module.exports = { ShardedSnapshot };
