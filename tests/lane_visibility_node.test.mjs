import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import zlib from 'node:zlib';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const {
    MyceliumSnapshot,
    normalizeLaneVisibility
} = require('../integrations/vant/lib/mycelium-snapshot');
const { ShardedSnapshot } = require('../integrations/vant/lib/sharded-snapshot');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURE_DIR = path.join(ROOT, 'labs/data/lane_visibility_node');
const CLI = path.join(ROOT, 'integrations/vant/bin/mycelium-db.js');
const fixture = JSON.parse(
    fs.readFileSync(path.join(FIXTURE_DIR, 'fixture.json'), 'utf8')
);

function scratch(t) {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-visibility-'));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    return directory;
}

function copySnapshot(t, name) {
    const target = path.join(scratch(t), name);
    fs.copyFileSync(path.join(FIXTURE_DIR, name), target);
    return target;
}

function copyShards(t, name) {
    const target = path.join(scratch(t), name);
    fs.cpSync(path.join(FIXTURE_DIR, name), target, { recursive: true });
    return target;
}

function runCli(...args) {
    const result = spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8' });
    assert.equal(result.error, undefined, `spawn failed: ${result.error}`);
    return result;
}

function runJson(...args) {
    const result = runCli(...args, '--json');
    return { ...result, body: JSON.parse(result.stdout || result.stderr) };
}

function sha256File(file) {
    return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function retagVisibility(file, visibility) {
    const raw = fs.readFileSync(file);
    assert.equal(raw.subarray(0, 6).toString('latin1'), 'MYCS3\n');
    const manifestLength = raw.readUInt32LE(6);
    const manifestEnd = 10 + manifestLength;
    const manifest = JSON.parse(
        zlib.inflateSync(raw.subarray(10, manifestEnd)).toString('utf8')
    );
    manifest.lane_visibility = visibility;
    const compressed = zlib.deflateSync(
        Buffer.from(JSON.stringify(manifest), 'utf8'),
        { level: 9 }
    );
    const prefix = Buffer.alloc(4);
    prefix.writeUInt32LE(compressed.length, 0);
    const body = Buffer.concat([
        raw.subarray(0, 6),
        prefix,
        compressed,
        raw.subarray(manifestEnd, raw.length - 32)
    ]);
    const digest = crypto.createHash('sha256').update(body.subarray(6)).digest();
    fs.writeFileSync(file, Buffer.concat([body, digest]));
}

function rewriteShardManifest(directory, mutate) {
    const manifestPath = path.join(directory, 'manifest.json');
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    mutate(manifest);
    fs.writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
}

function assertSnapshot(snapshot, file, record, label) {
    assert.equal(snapshot.count, record.count, `${label}: count drifted`);
    assert.equal(snapshot.dim, record.dim, `${label}: dim drifted`);
    assert.equal(snapshot.codec, record.codec, `${label}: codec drifted`);
    assert.equal(snapshot.codeNbytes, record.code_nbytes, `${label}: code_nbytes drifted`);
    assert.equal(snapshot.lane_visibility, record.lane_visibility, `${label}: visibility drifted`);
    assert.equal(
        snapshot.manifest.lane_visibility,
        record.lane_visibility,
        `${label}: manifest visibility drifted`
    );
    assert.equal(sha256File(file), record.file_sha256, `${label}: file drifted`);
}

test('normalizeLaneVisibility matches Python trim/lowercase semantics', () => {
    assert.equal(normalizeLaneVisibility(undefined), 'public');
    assert.equal(normalizeLaneVisibility(null), 'public');
    assert.equal(normalizeLaneVisibility('public'), 'public');
    assert.equal(normalizeLaneVisibility('  PRIVATE '), 'private');
    assert.throws(
        () => normalizeLaneVisibility('friends-only'),
        /lane visibility must be one of \['private', 'public'\]/
    );
});

test('public MYCS3 exposes lane_visibility public', async () => {
    const file = path.join(FIXTURE_DIR, fixture.public.file);
    const snapshot = await MyceliumSnapshot.load(file);
    assertSnapshot(snapshot, file, fixture.public, 'public');
});

test('private MYCS3 exposes lane_visibility private', async () => {
    const file = path.join(FIXTURE_DIR, fixture.private.file);
    const snapshot = await MyceliumSnapshot.load(file);
    assertSnapshot(snapshot, file, fixture.private, 'private');
});

test('an unnormalized manifest value is normalized like Python', async (t) => {
    const file = copySnapshot(t, fixture.public.file);
    retagVisibility(file, '  PRIVATE ');
    const snapshot = await MyceliumSnapshot.load(file);
    assert.equal(snapshot.lane_visibility, 'private');
    assert.equal(snapshot.manifest.lane_visibility, 'private');
});

test('an invalid manifest value is rejected with a clear error', async (t) => {
    const file = copySnapshot(t, fixture.public.file);
    retagVisibility(file, 'friends-only');
    await assert.rejects(
        MyceliumSnapshot.load(file),
        /lane visibility must be one of \['private', 'public'\], not "friends-only"/
    );
});

test('save preserves private visibility through add, append, and delete', async (t) => {
    const file = copySnapshot(t, fixture.private.file);
    const snapshot = await MyceliumSnapshot.load(file);
    assert.equal(snapshot.lane_visibility, 'private');

    const vector = Float32Array.from({ length: snapshot.dim }, (_, index) => index / 10);
    snapshot.addMany([{ id: 'add-1', vector }]);
    snapshot.append(file, [{ id: 'append-1', vector }], {
        auto_compact: false,
        fsync: false
    });
    snapshot.deleteMany(['doc-00']);
    assert.equal(snapshot.count, fixture.private.count + 1);

    const result = snapshot.save(file, { fsync: false });
    assert.equal(result.count, snapshot.count);

    const reloaded = await MyceliumSnapshot.load(file);
    assert.equal(reloaded.lane_visibility, 'private');
    assert.equal(reloaded.manifest.lane_visibility, 'private');
    assert.equal(reloaded.count, snapshot.count);
    assert.equal(fs.existsSync(`${file}.delta`), false);
});

test('CLI inspect reports lane_visibility in JSON and text', () => {
    const publicFile = path.join(FIXTURE_DIR, fixture.public.file);
    const privateFile = path.join(FIXTURE_DIR, fixture.private.file);

    const publicJson = runJson('inspect', publicFile);
    assert.equal(publicJson.status, 0, publicJson.stderr);
    assert.equal(publicJson.body.lane_visibility, 'public');

    const privateJson = runJson('inspect', privateFile);
    assert.equal(privateJson.status, 0, privateJson.stderr);
    assert.equal(privateJson.body.lane_visibility, 'private');

    const privateText = runCli('inspect', privateFile);
    assert.equal(privateText.status, 0, privateText.stderr);
    assert.match(privateText.stdout, /^lane_visibility: private$/m);
});

test('CLI inspect-shards reports top-level and per-shard visibility', () => {
    const directory = path.join(FIXTURE_DIR, 'shards-private');
    const json = runJson('inspect-shards', directory);
    assert.equal(json.status, 0, json.stderr);
    assert.equal(json.body.lane_visibility, 'private');
    assert.equal(json.body.shards.length, fixture.sharded_private.shards.length);
    json.body.shards.forEach((shard, index) => {
        assert.equal(shard.lane_visibility, 'private');
        assert.equal(shard.id, fixture.sharded_private.shards[index].id);
    });

    const text = runCli('inspect-shards', directory);
    assert.equal(text.status, 0, text.stderr);
    assert.match(text.stdout, /^lane_visibility: private$/m);
    assert.equal(text.stdout.match(/visibility=private/g).length, 2);
});

test('sharded reader exposes public and private scopes consistently', async () => {
    const publicShards = await ShardedSnapshot.load(path.join(FIXTURE_DIR, 'shards'));
    assert.equal(publicShards.lane_visibility, fixture.sharded.lane_visibility);
    assert.equal(publicShards.count, fixture.sharded.count);
    publicShards.snapshots.forEach((snapshot) => {
        assert.equal(snapshot.lane_visibility, 'public');
    });

    const privateShards = await ShardedSnapshot.load(
        path.join(FIXTURE_DIR, 'shards-private')
    );
    assert.equal(privateShards.lane_visibility, fixture.sharded_private.lane_visibility);
    assert.equal(privateShards.count, fixture.sharded_private.count);
    privateShards.snapshots.forEach((snapshot) => {
        assert.equal(snapshot.lane_visibility, 'private');
    });
});

test('a shard whose visibility disagrees with the manifest fails closed', async (t) => {
    const directory = copyShards(t, 'shards');
    const first = path.join(directory, 'shard-000.mycs');
    retagVisibility(first, 'private');
    rewriteShardManifest(directory, (manifest) => {
        manifest.shards[0].sha256 = sha256File(first);
    });

    await assert.rejects(
        ShardedSnapshot.load(directory),
        /shard lane visibility mismatch: shard-000\.mycs has private but manifest has public/
    );

    const cli = runCli('inspect-shards', directory, '--json');
    assert.equal(cli.status, 5, 'inspect-shards must fail with the integrity exit code');
    assert.match(cli.stderr, /shard lane visibility mismatch/);
});

test('a manifest visibility that disagrees with its shards fails closed', async (t) => {
    const directory = copyShards(t, 'shards');
    rewriteShardManifest(directory, (manifest) => {
        manifest.lane_visibility = 'private';
    });

    await assert.rejects(
        ShardedSnapshot.load(directory),
        /shard lane visibility mismatch: shard-000\.mycs has public but manifest has private/
    );
});

test('an invalid shard manifest visibility is rejected', async (t) => {
    const directory = copyShards(t, 'shards');
    rewriteShardManifest(directory, (manifest) => {
        manifest.lane_visibility = 'friends-only';
    });

    await assert.rejects(
        ShardedSnapshot.load(directory),
        /lane visibility must be one of \['private', 'public'\], not "friends-only"/
    );
});
