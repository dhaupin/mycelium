/**
 * Node side of the Phase 0 conformance harness.
 *
 * Loads the committed golden corpus through the product Node snapshot codec and
 * the shard reader, then reports a canonical receipt as one JSON object on
 * stdout. It also rebuilds the MYCS3 envelope from frozen parts and applies the
 * mutated files the Python driver wrote.
 *
 * Usage:
 *   node experiments/conformance/node_probe.js <job.json>
 *
 * No third-party dependency: node builtins plus the repository's own modules.
 */
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const { MyceliumSnapshot, encodeVector, decodeInto, readDelta, appendDelta } =
    require(path.resolve(__dirname, '../../integrations/vant/lib/mycelium-snapshot'));
const { ShardedSnapshot } = require(
    path.resolve(__dirname, '../../integrations/vant/lib/sharded-snapshot')
);

const SNAPSHOT_MAGIC = Buffer.from('MYCS3\n');

function sha256(buffer) {
    return crypto.createHash('sha256').update(buffer).digest('hex');
}

function kernelOf(manifest) {
    switch (manifest.codec) {
        case 'packed-d4':
            return 'd4';
        case 'packed-residual-e8-hp':
            return 'e8-hp';
        case 'packed-residual-e8-e8':
            return 'e8-e8';
        case 'packed-residual-e8':
            return 'e8';
        default:
            throw new Error(`unsupported conformance codec: ${manifest.codec}`);
    }
}

function laneIdOf(manifest) {
    const kernel = kernelOf(manifest);
    if (kernel === 'd4') {
        return `d4.v1.d${manifest.dim}.b4.q${manifest.bits}`;
    }
    return `${kernel}.v1.d${manifest.dim}.b8.q${manifest.base_bits}.r${manifest.residual_bits}`;
}

function splitSnapshot(raw) {
    const manifestStart = SNAPSHOT_MAGIC.length + 4;
    const manifestLength = raw.readUInt32LE(SNAPSHOT_MAGIC.length);
    const manifestEnd = manifestStart + manifestLength;
    const codesLength = raw.readUInt32LE(manifestEnd);
    const codesStart = manifestEnd + 4;
    const codesEnd = codesStart + codesLength;
    return {
        manifestZlib: raw.subarray(manifestStart, manifestEnd),
        codes: raw.subarray(codesStart, codesEnd),
        codesEnd,
    };
}

function buildSnapshot(manifestZlib, codes) {
    const header = Buffer.alloc(SNAPSHOT_MAGIC.length + 4);
    SNAPSHOT_MAGIC.copy(header);
    header.writeUInt32LE(manifestZlib.length, SNAPSHOT_MAGIC.length);
    const length = Buffer.alloc(4);
    length.writeUInt32LE(codes.length, 0);
    const body = Buffer.concat([header, manifestZlib, length, codes]);
    const digest = crypto
        .createHash('sha256')
        .update(body.subarray(SNAPSHOT_MAGIC.length))
        .digest();
    return Buffer.concat([body, digest]);
}

function decodedDigest(codes, manifest) {
    const dim = manifest.dim;
    const hash = crypto.createHash('sha256');
    const scratch = new Float64Array(dim);
    const bytes = Buffer.alloc(dim * 8);
    for (const code of codes) {
        decodeInto(code, scratch, 0, manifest);
        for (let index = 0; index < dim; index += 1) {
            bytes.writeDoubleLE(scratch[index], index * 8);
        }
        hash.update(bytes);
    }
    return hash.digest('hex');
}

function topK(snapshot, queries, k) {
    return queries.map((query) => snapshot.search(query, k).map((hit) => hit.id));
}

function vectorDigest(vector) {
    if (!vector) return null;
    const bytes = Buffer.alloc(vector.length * 4);
    for (let index = 0; index < vector.length; index += 1) {
        bytes.writeFloatLE(vector[index], index * 4);
    }
    return sha256(bytes);
}

async function laneReceipt(corpus, name, k) {
    const meta = corpus.lanes[name];
    const file = path.join(corpus.golden_dir, meta.snapshot);
    const raw = fs.readFileSync(file);
    const split = splitSnapshot(raw);
    const snapshot = await MyceliumSnapshot.load(file);
    const codes = [];
    for (let index = 0; index < snapshot.count; index += 1) {
        codes.push(
            Buffer.from(
                snapshot.codes.subarray(
                    index * snapshot.codeNbytes,
                    (index + 1) * snapshot.codeNbytes
                )
            )
        );
    }
    const receipt = {
        count: snapshot.count,
        dim: snapshot.dim,
        codec: snapshot.codec,
        code_nbytes: snapshot.codeNbytes,
        lane_id: laneIdOf(snapshot.manifest),
        checksum: snapshot.checksum,
        keys: snapshot.keys,
        payloads: snapshot.payloads,
        codes_sha256: sha256(Buffer.concat(codes)),
        decoded_sha256: decodedDigest(codes, snapshot.manifest),
        top_k: topK(snapshot, corpus.queries, k),
    };
    const reencode =
        snapshot.codec === 'packed-d4'
            ? null
            : {
                  codes_sha256: sha256(
                      Buffer.concat(
                          corpus.vectors.map((vector) =>
                              encodeVector(vector, snapshot.manifest)
                          )
                      )
                  ),
              };
    const rebuilt = buildSnapshot(split.manifestZlib, split.codes);
    return {
        receipt,
        reencode,
        snapshot: {
            bytes: raw.length,
            sha256: sha256(raw),
            manifest_sha256: sha256(zlib.inflateSync(split.manifestZlib)),
            codes_sha256: sha256(split.codes),
            rebuild_sha256: sha256(rebuilt),
            rebuild_matches: rebuilt.equals(raw),
            checksum_bytes: raw.subarray(split.codesEnd),
        },
    };
}

function deltaReceipt(corpus, workDir) {
    const file = path.join(corpus.golden_dir, corpus.delta.file);
    const raw = fs.readFileSync(file);
    const records = readDelta(file);
    const items = records.map((record) => ({
        op: record.op,
        id: record.id,
        vector: record.vector || undefined,
        payload: record.payload || undefined,
    }));
    const written = path.join(workDir, 'node-puts.mycd');
    fs.rmSync(written, { force: true });
    appendDelta(written, items, false);
    return {
        bytes: raw.length,
        sha256: sha256(raw),
        version: records.version,
        deletes: records.deletes,
        records: records.map((record) => ({
            op: record.op,
            key: record.id,
            payload: record.payload,
            vector_sha256: vectorDigest(record.vector),
        })),
        written_sha256: sha256(fs.readFileSync(written)),
        write_matches: fs.readFileSync(written).equals(raw),
    };
}

async function mutations(job) {
    const snapshot = {};
    for (const [name, file] of Object.entries(job.mutations.snapshot || {})) {
        try {
            const loaded = await MyceliumSnapshot.load(file);
            const codes = [];
            for (let index = 0; index < loaded.count; index += 1) {
                codes.push(
                    Buffer.from(
                        loaded.codes.subarray(
                            index * loaded.codeNbytes,
                            (index + 1) * loaded.codeNbytes
                        )
                    )
                );
            }
            snapshot[name] = {
                rejected: false,
                codes_sha256: sha256(Buffer.concat(codes)),
                decoded_sha256: decodedDigest(codes, loaded.manifest),
                manifest_sha256: sha256(
                    zlib.inflateSync(splitSnapshot(fs.readFileSync(file)).manifestZlib)
                ),
            };
        } catch (error) {
            snapshot[name] = { rejected: true, error: error.message };
        }
    }
    const delta = {};
    for (const [name, file] of Object.entries(job.mutations.delta || {})) {
        try {
            const records = readDelta(file);
            delta[name] = {
                rejected: false,
                version: records.version,
                records: records.length,
            };
        } catch (error) {
            delta[name] = { rejected: true, error: error.message };
        }
    }
    return { snapshot, delta };
}

async function shardReceipt(job, corpus) {
    const result = { loaded: null, manifest_mutation: null, missing_shard: null };
    const dir = job.shards && job.shards.dir;
    if (!dir) return result;
    const sharded = await ShardedSnapshot.load(dir);
    result.loaded = {
        schema: sharded.manifest.schema,
        shard_count: sharded.shard_count,
        count: sharded.count,
        dim: sharded.dim,
        per_shard: sharded.snapshots.map((snapshot) => snapshot.count),
        top_k: corpus.queries.map((query) =>
            sharded.search(query, job.top_k).map((hit) => hit.id)
        ),
    };
    for (const [name, target] of [
        ['manifest_mutation', job.shards.manifest_mutation],
        ['missing_shard', job.shards.missing_shard],
    ]) {
        if (!target) continue;
        try {
            await ShardedSnapshot.load(target);
            result[name] = { rejected: false };
        } catch (error) {
            result[name] = { rejected: true, error: error.message };
        }
    }
    return result;
}

function driftReceipt() {
    const dim = 16;
    const baseBits = 7;
    const residualBits = 5;
    const blocks = dim / 8;
    const baseNbytes = Math.ceil((blocks * (baseBits * 8 + 1)) / 8);
    const residualNbytes = Math.ceil((dim * residualBits) / 8);
    const manifest = {
        dim,
        base_bits: baseBits,
        residual_bits: residualBits,
        base_nbytes: baseNbytes,
        residual_nbytes: residualNbytes,
        code_nbytes: baseNbytes + residualNbytes + 4,
        base_offset: 1 << (baseBits - 1),
        residual_offset: 1 << (residualBits - 1),
        base_center: new Array(dim).fill(0),
        base_scale: new Array(blocks).fill(1),
    };
    const vector = Array.from({ length: dim }, (_, index) => (index % 3) - 1);
    try {
        const code = encodeVector(vector, manifest);
        return {
            node_padded_base_bits: { rejected: false, codes_sha256: sha256(code) },
        };
    } catch (error) {
        return { node_padded_base_bits: { rejected: true, error: error.message } };
    }
}

async function main() {
    const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
    const corpus = JSON.parse(fs.readFileSync(job.corpus, 'utf8'));
    corpus.golden_dir = job.golden_dir;
    const lanes = {};
    const snapshots = {};
    const reencode = {};
    for (const name of Object.keys(corpus.lanes)) {
        const lane = await laneReceipt(corpus, name, job.top_k);
        lanes[name] = lane.receipt;
        snapshots[name] = lane.snapshot;
        reencode[name] = lane.reencode;
    }
    let product = null;
    if (job.product) {
        const snapshot = await MyceliumSnapshot.load(job.product);
        const codes = [];
        for (let index = 0; index < snapshot.count; index += 1) {
            codes.push(
                Buffer.from(
                    snapshot.codes.subarray(
                        index * snapshot.codeNbytes,
                        (index + 1) * snapshot.codeNbytes
                    )
                )
            );
        }
        product = {
            count: snapshot.count,
            codec: snapshot.manifest.codec,
            code_nbytes: snapshot.codeNbytes,
            codes_sha256: sha256(Buffer.concat(codes)),
            decoded_sha256: decodedDigest(codes, snapshot.manifest),
        };
    }
    const output = {
        node: process.version,
        product,
        lanes,
        reencode,
        snapshots,
        delta: deltaReceipt(corpus, job.work_dir),
        mutations: await mutations(job),
        shards: await shardReceipt(job, corpus),
        drift: driftReceipt(),
    };
    process.stdout.write(JSON.stringify(output));
}

main().catch((error) => {
    process.stderr.write(`${error.stack || error.message}\n`);
    process.exit(1);
});
