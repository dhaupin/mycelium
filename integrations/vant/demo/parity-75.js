/**
 * Cross-language parity probe for a 7+5 E8 (e8.v1.d*.b8.q7.r5) MYCS3 snapshot.
 *
 * Reads a Python-exported snapshot, reports count/keys/payloads/codes/top-k,
 * exercises batch append + tombstone delete in both delta and compacted form,
 * and confirms truncation and checksum flips are rejected.
 *
 * Usage:
 *   node integrations/vant/demo/parity-75.js <base.mycs> <job.json>
 *
 * The job JSON carries out_dir, top_k, queries, appends, and deletes. Prints a
 * single JSON object on stdout; the Python driver compares it to its own read.
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');

function sha256(buffer) {
    return crypto.createHash('sha256').update(buffer).digest('hex');
}

function topK(snapshot, job) {
    return job.queries.map((query) => ({
        query: query.name,
        hits: snapshot
            .search(query.vector, job.top_k)
            .map((hit) => ({ id: hit.id, distance: hit.distance, score: hit.score }))
    }));
}

function asItems(appends) {
    return appends.map((item) => ({
        id: item.id,
        vector: item.vector,
        payload: item.payload
    }));
}

async function main() {
    const base = process.argv[2];
    const job = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
    const outDir = job.out_dir;
    fs.mkdirSync(outDir, { recursive: true });

    const snapshot = await MyceliumSnapshot.load(base);
    const read = {
        count: snapshot.count,
        codec: snapshot.codec,
        code_nbytes: snapshot.codeNbytes,
        checksum: snapshot.checksum,
        file_bytes: fs.statSync(base).size,
        codes_sha256: sha256(Buffer.from(snapshot.codes)),
        keys: snapshot.keys,
        payloads: snapshot.payloads,
        top_k: topK(snapshot, job)
    };

    const deltaPath = path.join(outDir, 'node-delta.mycs');
    const deltaSidecar = `${deltaPath}.delta`;
    fs.copyFileSync(base, deltaPath);
    fs.rmSync(deltaSidecar, { force: true });
    const deltaSnapshot = await MyceliumSnapshot.load(deltaPath);
    const appended = deltaSnapshot.append(deltaPath, asItems(job.appends));
    const tombstoned = deltaSnapshot.deleteBulk(deltaPath, job.deletes);
    const delta = {
        appended: appended.appended,
        tombstoned: tombstoned.tombstoned,
        removed: tombstoned.removed,
        count: deltaSnapshot.count,
        keys: deltaSnapshot.keys,
        payloads: deltaSnapshot.payloads,
        codes_sha256: sha256(Buffer.from(deltaSnapshot.codes)),
        delta_records: deltaSnapshot.delta_records,
        delta_deletes: deltaSnapshot.delta_deletes,
        delta_version: deltaSnapshot.delta_version,
        delta_bytes: fs.statSync(deltaSidecar).size
    };

    const savedPath = path.join(outDir, 'node-saved.mycs');
    const savedSidecar = `${savedPath}.delta`;
    fs.copyFileSync(base, savedPath);
    fs.rmSync(savedSidecar, { force: true });
    const savedSnapshot = await MyceliumSnapshot.load(savedPath);
    savedSnapshot.append(savedPath, asItems(job.appends));
    savedSnapshot.deleteBulk(savedPath, job.deletes);
    const save = savedSnapshot.save(savedPath);
    const reloaded = await MyceliumSnapshot.load(savedPath);
    const saved = {
        count: reloaded.count,
        codec: reloaded.codec,
        code_nbytes: reloaded.codeNbytes,
        checksum: reloaded.checksum,
        file_bytes: fs.statSync(savedPath).size,
        codes_sha256: sha256(Buffer.from(reloaded.codes)),
        keys: reloaded.keys,
        payloads: reloaded.payloads,
        top_k: topK(reloaded, job),
        save
    };

    const raw = fs.readFileSync(base);
    const truncated = path.join(outDir, 'truncated.mycs');
    fs.writeFileSync(truncated, raw.subarray(0, raw.length - 8));
    const flipped = path.join(outDir, 'bitflip.mycs');
    const corrupted = Buffer.from(raw);
    corrupted[corrupted.length - 40] ^= 0xff;
    fs.writeFileSync(flipped, corrupted);
    const broken = {};
    for (const [name, target] of [
        ['truncated', truncated],
        ['bitflip', flipped]
    ]) {
        try {
            await MyceliumSnapshot.load(target);
            broken[name] = { rejected: false };
        } catch (error) {
            broken[name] = { rejected: true, error: error.message };
        }
    }

    process.stdout.write(
        `${JSON.stringify({ read, delta, saved, broken }, null, 2)}\n`
    );
}

main().catch((error) => {
    process.stderr.write(`${error.stack || error.message}\n`);
    process.exit(1);
});
