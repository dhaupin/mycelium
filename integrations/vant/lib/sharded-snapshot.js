/**
 * Read-only fanout over a top-level shard manifest and per-shard portable snapshot files.
 * Shards are key-hash storage partitions; this reader only merges top-k.
 */
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot, normalizeLaneVisibility } = require('./mycelium-snapshot');

function now() {
    return typeof performance !== 'undefined' ? performance.now() : Date.now();
}

function sha256(file) {
    return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function laneOf(snapshot) {
    const lane = snapshot.manifest.lane || {};
    return {
        codec: snapshot.codec,
        code_nbytes: snapshot.codeNbytes,
        base_bits: snapshot.manifest.base_bits,
        residual_bits: snapshot.manifest.residual_bits,
        bits: snapshot.manifest.bits,
        lane_id: lane.lane_id,
        spec_hash: lane.spec_hash,
        space: snapshot.manifest.space
    };
}

function laneMismatch(file, field, actual, expected, source) {
    return new Error(
        `shard lane mismatch: ${path.basename(file)} has ${field}=${actual} but ` +
            `${source}=${expected}; re-export every shard from one ShardedDB lane`
    );
}

function assertLaneField(file, field, actual, expected, source) {
    if (actual === undefined || expected === undefined) return;
    if (actual !== expected) throw laneMismatch(file, field, actual, expected, source);
}

function checkManifestLane(entry, file, snapshot, storage) {
    const lane = laneOf(snapshot);
    assertLaneField(file, 'codec', lane.codec, entry.codec, 'manifest shards[].codec');
    assertLaneField(
        file,
        'code_nbytes',
        lane.code_nbytes,
        entry.code_nbytes,
        'manifest shards[].code_nbytes'
    );
    assertLaneField(
        file,
        'codec',
        lane.codec,
        storage.compact_codec,
        'manifest storage.compact_codec'
    );
    assertLaneField(
        file,
        'base_bits',
        lane.base_bits,
        storage.compact_bits,
        'manifest storage.compact_bits'
    );
    assertLaneField(
        file,
        'bits',
        lane.bits,
        storage.compact_bits,
        'manifest storage.compact_bits'
    );
    assertLaneField(
        file,
        'residual_bits',
        lane.residual_bits,
        storage.residual_bits,
        'manifest storage.residual_bits'
    );
    return lane;
}

function checkShardAgreement(lane, file, seen) {
    for (const field of [
        'codec',
        'code_nbytes',
        'base_bits',
        'bits',
        'residual_bits',
        'lane_id',
        'spec_hash',
        'space'
    ]) {
        const value = lane[field];
        if (value === undefined) continue;
        if (!(field in seen)) {
            seen[field] = { value, file };
            continue;
        }
        const first = seen[field];
        if (first.value !== value) {
            throw new Error(
                `shard lane mismatch: ${path.basename(file)} has ${field}=${value} but ` +
                    `${path.basename(first.file)} has ${field}=${first.value}; ` +
                    're-export every shard from one ShardedDB lane'
            );
        }
    }
}

class ShardedSnapshot {
    constructor(manifest, snapshots, directory) {
        this.manifest = manifest;
        this.snapshots = snapshots;
        this.directory = directory;
        this.dim = manifest.dim;
        this.shard_count = manifest.shard_count;
        this.lane_visibility = normalizeLaneVisibility(
            manifest.lane_visibility ??
                snapshots[0]?.lane_visibility ??
                'public'
        );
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
        const storage = manifest.storage || {};
        const declaredVisibility = normalizeLaneVisibility(manifest.lane_visibility);
        const seenLane = {};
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
            const shardVisibility = snapshot.lane_visibility;
            if (shardVisibility !== declaredVisibility) {
                throw new Error(
                    `shard lane visibility mismatch: ${path.basename(file)} has ` +
                        `${shardVisibility} but manifest has ${declaredVisibility}`
                );
            }
            const lane = checkManifestLane(entry, file, snapshot, storage);
            checkShardAgreement(lane, file, seenLane);
            if (manifest.lane) {
                assertLaneField(
                    file,
                    'lane_id',
                    lane.lane_id,
                    manifest.lane.lane_id,
                    'manifest lane.lane_id'
                );
                assertLaneField(
                    file,
                    'spec_hash',
                    lane.spec_hash,
                    manifest.lane.spec_hash,
                    'manifest lane.spec_hash'
                );
            }
            if ('space' in manifest) {
                assertLaneField(file, 'space', lane.space, manifest.space, 'manifest.space');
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
