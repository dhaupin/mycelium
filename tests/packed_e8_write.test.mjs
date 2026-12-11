import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import zlib from 'node:zlib';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { MyceliumSnapshot } from '../integrations/vant/lib/mycelium-snapshot.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURE_DIR = path.join(ROOT, 'labs/data/packed_e8_node');
const CLI = path.join(ROOT, 'integrations/vant/bin/mycelium-db.js');
const fixture = JSON.parse(
    fs.readFileSync(path.join(FIXTURE_DIR, 'fixture.json'), 'utf8')
);

function scratch(t) {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-packed-e8-'));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    return directory;
}

function sha256(buffer) {
    return crypto.createHash('sha256').update(buffer).digest('hex');
}

function decodedBytes(snapshot) {
    const matrix = snapshot.matrix;
    return Buffer.from(matrix.buffer, matrix.byteOffset, matrix.byteLength);
}

function assertDecoded(snapshot, hex, label) {
    const expected = Buffer.from(hex, 'hex');
    assert.equal(
        expected.length,
        snapshot.count * snapshot.dim * 4,
        `${label}: decoded reference has the wrong length`
    );
    assert.equal(
        Buffer.compare(decodedBytes(snapshot), expected),
        0,
        `${label}: decoded float32 bytes drifted`
    );
}

function copyFixture(t, entry) {
    const target = path.join(scratch(t), entry.file);
    fs.copyFileSync(path.join(FIXTURE_DIR, entry.file), target);
    return target;
}

function runCli(...args) {
    const result = spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8' });
    assert.equal(result.error, undefined, `spawn failed: ${result.error}`);
    return result;
}

function runJson(...args) {
    const result = runCli(...args, '--json');
    assert.equal(result.status, 0, result.stderr || result.stdout);
    return JSON.parse(result.stdout || result.stderr);
}

for (const entry of fixture.cases) {
    const label = `d${entry.dim} q${entry.bits}`;

    test(`packed-e8 read and mutate ${label}`, async (t) => {
        const target = copyFixture(t, entry);
        const snapshot = await MyceliumSnapshot.load(target);
        assert.equal(snapshot.count, entry.count);
        assert.equal(snapshot.dim, entry.dim);
        assert.equal(snapshot.codec, 'packed-e8');
        assert.equal(snapshot.codeNbytes, entry.code_nbytes);
        assert.equal(snapshot.manifest.n_blocks, entry.n_blocks);
        assert.equal(snapshot.manifest.bits, entry.bits);
        assert.equal(snapshot.checksum, 'sha256');
        assert.deepEqual(snapshot.keys, entry.keys);
        assert.deepEqual(snapshot.payloads, entry.payloads);
        assert.equal(sha256(snapshot.codes), entry.codes_sha256);
        assertDecoded(snapshot, entry.decoded_hex, `${label} fixture`);

        const removed = snapshot.delete(entry.mutation.delete);
        assert.equal(removed.id, entry.mutation.delete);
        const added = snapshot.add(entry.mutation.put.vector, {
            id: entry.mutation.put.key,
            payload: entry.mutation.put.payload
        });
        assert.equal(added.code_nbytes, entry.code_nbytes);

        const saved = snapshot.save(target);
        assert.equal(saved.format, 'MYCS3');
        assert.equal(saved.checksum, 'sha256');
        assert.equal(saved.count, entry.after.count);
        assert.equal(fs.existsSync(`${target}.delta`), false);

        const reloaded = await MyceliumSnapshot.load(target);
        assert.equal(reloaded.count, entry.after.count);
        assert.equal(reloaded.codec, 'packed-e8');
        assert.equal(reloaded.codeNbytes, entry.code_nbytes);
        assert.equal(reloaded.checksum, 'sha256');
        assert.deepEqual(reloaded.keys, entry.after.keys);
        assert.deepEqual(reloaded.payloads, entry.after.payloads);
        assert.equal(sha256(reloaded.codes), entry.after.codes_sha256);
        assertDecoded(reloaded, entry.after.decoded_hex, `${label} saved`);
    });
}

test('packed-e8 delta append and tombstone replay', async (t) => {
    const entry = fixture.cases.find((item) => item.dim === 64 && item.bits === 6);
    assert.ok(entry, 'fixture is missing the d64 q6 case');
    const target = copyFixture(t, entry);
    const snapshot = await MyceliumSnapshot.load(target);

    const appended = snapshot.append(target, [
        {
            id: entry.delta.append.key,
            vector: entry.delta.append.vector,
            payload: entry.delta.append.payload
        }
    ]);
    assert.equal(appended.mode, 'delta');
    assert.equal(appended.appended, 1);
    const tombstoned = snapshot.deleteBulk(target, [entry.delta.delete]);
    assert.equal(tombstoned.tombstoned, 1);
    assert.equal(fs.existsSync(`${target}.delta`), true);

    const reloaded = await MyceliumSnapshot.load(target);
    assert.equal(reloaded.count, entry.delta.count);
    assert.equal(reloaded.codec, 'packed-e8');
    assert.equal(reloaded.delta_version, 3);
    assert.deepEqual(reloaded.keys, entry.delta.keys);
    assert.deepEqual(reloaded.payloads, entry.delta.payloads);
    assert.equal(sha256(reloaded.codes), entry.delta.codes_sha256);
    assertDecoded(reloaded, entry.delta.decoded_hex, 'delta replay');
});

test('an empty delta sidecar is an empty journal', async (t) => {
    const entry = fixture.cases.find((item) => item.dim === 64 && item.bits === 6);
    assert.ok(entry, 'fixture is missing the d64 q6 case');
    const target = copyFixture(t, entry);
    fs.writeFileSync(`${target}.delta`, '');

    const snapshot = await MyceliumSnapshot.load(target);
    assert.equal(snapshot.count, entry.count);
    assert.equal(snapshot.delta_version, 3);
    assert.equal(snapshot.delta_records, 0);
    assert.equal(snapshot.delta_deletes, 0);
    assert.deepEqual(snapshot.keys, entry.keys);
});

test('packed-e8 CLI put and delete keep the codec', async (t) => {
    const entry = fixture.cases.find((item) => item.dim === 24 && item.bits === 6);
    assert.ok(entry, 'fixture is missing the d24 q6 case');
    const target = copyFixture(t, entry);
    const vector = entry.mutation.put.vector;

    const put = runJson(
        'put',
        target,
        '--key',
        entry.mutation.put.key,
        '--vector',
        JSON.stringify(vector),
        '--payload',
        JSON.stringify(entry.mutation.put.payload)
    );
    assert.equal(put.key, entry.mutation.put.key);
    assert.equal(put.created, true);
    assert.equal(put.count, entry.count + 1);

    const deleted = runJson('delete', target, '--key', entry.mutation.delete);
    assert.equal(deleted.key, entry.mutation.delete);
    assert.equal(deleted.count, entry.count);

    const inspected = runJson('inspect', target);
    assert.equal(inspected.codec, 'packed-e8');
    assert.equal(inspected.bits, entry.bits);
    assert.equal(inspected.code_nbytes, entry.code_nbytes);
    assert.equal(inspected.checksum, 'sha256');
    assert.equal(inspected.count, entry.after.count);

    const reloaded = await MyceliumSnapshot.load(target);
    assert.deepEqual(reloaded.keys, entry.after.keys);
    assert.deepEqual(reloaded.payloads, entry.after.payloads);
    assert.equal(sha256(reloaded.codes), entry.after.codes_sha256);
    assertDecoded(reloaded, entry.after.decoded_hex, 'cli saved');
});


function rewriteMycs3(target, transform) {
    const raw = fs.readFileSync(target);
    const manifestLength = raw.readUInt32LE(6);
    const manifestEnd = 10 + manifestLength;
    const manifest = JSON.parse(
        zlib.inflateSync(raw.subarray(10, manifestEnd)).toString('utf8')
    );
    const codesLength = raw.readUInt32LE(manifestEnd);
    const codes = raw.subarray(manifestEnd + 4, manifestEnd + 4 + codesLength);
    const next = transform(manifest, codes);
    const manifestBytes = zlib.deflateSync(
        Buffer.from(JSON.stringify(next.manifest), 'utf8'),
        { level: 9 }
    );
    const length = Buffer.alloc(4);
    length.writeUInt32LE(next.codes.length, 0);
    const body = Buffer.concat([
        raw.subarray(0, 6),
        (() => {
            const prefix = Buffer.alloc(4);
            prefix.writeUInt32LE(manifestBytes.length, 0);
            return prefix;
        })(),
        manifestBytes,
        length,
        next.codes
    ]);
    const digest = crypto.createHash('sha256').update(body.subarray(6)).digest();
    fs.writeFileSync(target, Buffer.concat([body, digest]));
}

test('packed-e8 save rejects a flipped checksum', async (t) => {
    const entry = fixture.cases[0];
    const target = copyFixture(t, entry);
    const raw = fs.readFileSync(target);
    raw[raw.length - 1] ^= 0xff;
    fs.writeFileSync(target, raw);
    await assert.rejects(
        MyceliumSnapshot.load(target),
        /checksum mismatch/
    );
});

test('new snapshots still default to packed-residual-e8', () => {
    const snapshot = MyceliumSnapshot.create(64);
    assert.equal(snapshot.codec, 'packed-residual-e8');
    assert.equal(snapshot.manifest.codec, 'packed-residual-e8');
});

test('packed-e8 load rejects a code_nbytes mismatch', async (t) => {
    const entry = fixture.cases.find((item) => item.dim === 64 && item.bits === 6);
    assert.ok(entry, 'fixture is missing the d64 q6 case');
    const target = copyFixture(t, entry);
    rewriteMycs3(target, (manifest, codes) => {
        const width = manifest.code_nbytes;
        const short = Buffer.alloc(manifest.count);
        for (let index = 0; index < manifest.count; index += 1) {
            short[index] = codes[index * width];
        }
        return { manifest: { ...manifest, code_nbytes: 1 }, codes: short };
    });
    await assert.rejects(
        MyceliumSnapshot.load(target),
        /code_nbytes=1 but encodes 49/
    );
});

test('packed-e8 load rejects a wrong n_blocks', async (t) => {
    const entry = fixture.cases.find((item) => item.dim === 64 && item.bits === 6);
    assert.ok(entry, 'fixture is missing the d64 q6 case');
    const target = copyFixture(t, entry);
    rewriteMycs3(target, (manifest, codes) => ({
        manifest: { ...manifest, n_blocks: 4 },
        codes
    }));
    await assert.rejects(
        MyceliumSnapshot.load(target),
        /n_blocks does not match dim/
    );
});
