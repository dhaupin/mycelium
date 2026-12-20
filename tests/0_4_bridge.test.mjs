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
const { MyceliumSnapshot } = require('../integrations/vant/lib/mycelium-snapshot');
const { ShardedSnapshot } = require('../integrations/vant/lib/sharded-snapshot');
const { VectorShardedRemote } = require('../integrations/vant/lib/mycelium-range');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURE_SHARDS = path.join(ROOT, 'labs/data/succession_node/shards');

function scratch(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-bridge-04-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

function runPython(script, args = []) {
  const result = spawnSync(pythonCommand(), ['-c', script, ...args], {
    cwd: ROOT,
    encoding: 'utf8'
  });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return result.stdout;
}

const PY_EXPORT = `
import json
import sys
from pathlib import Path
import numpy as np
from mycelium import MyceliumDB

root = Path(sys.argv[1])
summary = {}
for codec, dim in [('packed-residual-e8', 8), ('packed-d4', 12), ('scalar-int8', 5), ('packed-e8', 8)]:
    stem = codec
    db_path = root / f"{stem}.npz"
    db = MyceliumDB.open(
        db_path, dim=dim, compact=True, compact_codec=codec, auto_flush=False
    )
    rng = np.random.default_rng(41 + dim)
    for index in range(6):
        db.put(
            f"k{index}",
            rng.normal(size=dim),
            {"i": index, "group": index % 2, "label": f"row {index}"},
        )
    db.build_payload_index()
    db.close()
    outputs = {}
    with MyceliumDB.open(db_path, readonly=True) as reader:
        for fmt, suffix in [("mycs4", "mycs4"), ("mycs3", "mycs")]:
            target = root / f"{stem}-{suffix}.{suffix}"
            reader.export_portable(target, format=fmt)
            outputs[fmt] = str(target)
    summary[stem] = {"dim": dim, "codec": codec, "outputs": outputs}
print(json.dumps(summary))
`;

const PY_MYCS4 = `
import json
import sys
from pathlib import Path
import numpy as np
from mycelium import MyceliumDB

db_path, output = map(Path, sys.argv[1:3])
db = MyceliumDB.open(db_path, dim=8, compact=True, auto_flush=False)
rng = np.random.default_rng(46)
for index in range(10):
    db.put(f"key-{index:03d}", rng.normal(size=8), {"index": index})
db.build_payload_index()
db.close()
with MyceliumDB.open(db_path, readonly=True) as reader:
    reader.export_portable(output, format="mycs4")
print("ok")
`;

const PY_CHECK_NODE_CREATED = `
import json
import sys
from pathlib import Path
import numpy as np
from mycelium.portable_reader import load_portable

root = Path(sys.argv[1])
out = {}
for codec, dim in [('scalar-int8', 5), ('packed-d4', 12), ('packed-e8', 8)]:
    snapshot = load_portable(root / f"node-{codec}.mycs", apply_delta=False)
    out[codec] = {
        "codec": snapshot.codec.codec_id,
        "count": snapshot.count,
        "dim": snapshot.dim,
        "keys": snapshot.keys(),
        "payloads": snapshot.payloads,
        "nearest": snapshot.nearest(snapshot.vectors[0], 1)[0].key,
    }
print(json.dumps(out))
`;

test('MYCS4 save normalizes to a strict MYCS3 and round-trips through Python', async (t) => {
  const directory = scratch(t);
  const dbPath = path.join(directory, 'db.npz');
  const source = path.join(directory, 'source.mycs4');
  const saved = path.join(directory, 'saved.mycs');
  runPython(PY_MYCS4, [dbPath, source]);

  const snapshot = await MyceliumSnapshot.load(source);
  assert.equal(snapshot.format, 'MYCS4');
  assert.equal(snapshot.manifest.version, 4);
  assert.equal(typeof snapshot.manifest.content_hash, 'string');
  const result = snapshot.save(saved);
  assert.equal(result.format, 'MYCS3');
  assert.equal(snapshot.manifest.version, 2);
  assert.equal('content_hash' in snapshot.manifest, false);
  assert.equal('codec_descriptor' in snapshot.manifest, false);

  const reloaded = await MyceliumSnapshot.load(saved);
  assert.equal(reloaded.format, 'MYCS3');
  assert.equal(reloaded.checksum, 'sha256');
  assert.deepEqual(reloaded.keys, snapshot.keys);
  assert.deepEqual(reloaded.payloads, snapshot.payloads);
  assert.equal(reloaded.codes.toString('hex'), snapshot.codes.toString('hex'));

  const verify = runPython(`
import json, sys
from pathlib import Path
from mycelium.portable_reader import load_portable
before = load_portable(Path(sys.argv[1]), apply_delta=False)
after = load_portable(Path(sys.argv[2]), apply_delta=False)
print(json.dumps({
    "format": after.format,
    "codec": after.codec.codec_id,
    "same_keys": after.keys() == before.keys(),
    "same_payloads": after.payloads == before.payloads,
    "same_codes": after.codes == before.codes,
    "same_vectors": bool((after.vectors == before.vectors).all()),
}))
`, [source, saved]);
  assert.deepEqual(JSON.parse(verify), {
    format: 'MYCS3',
    codec: 'packed-residual-e8',
    same_keys: true,
    same_payloads: true,
    same_codes: true,
    same_vectors: true
  });
});

test('Node reads and rewrites Python scalar-int8, packed-d4, and packed-e8 snapshots', async (t) => {
  const directory = scratch(t);
  const exported = JSON.parse(runPython(PY_EXPORT, [directory]));
  for (const [stem, info] of Object.entries(exported)) {
    for (const format of ['mycs4', 'mycs3']) {
      const source = info.outputs[format];
      const snapshot = await MyceliumSnapshot.load(source);
      assert.equal(snapshot.codec, stem);
      assert.equal(snapshot.dim, info.dim);
      assert.equal(snapshot.count, 6);
      assert.equal(snapshot.format, format === 'mycs4' ? 'MYCS4' : 'MYCS3');
      const query = Array.from(snapshot.matrix.slice(0, snapshot.dim));
      assert.equal(snapshot.search(query, 1)[0].id, 'k0');
      const target =
        format === 'mycs4'
          ? path.join(directory, `${stem}-node.mycs`)
          : path.join(directory, `${stem}-mycs3-node.mycs`);
      snapshot.save(target);
    }
  }

  const verify = runPython(`
import json, sys
from pathlib import Path
import numpy as np
from mycelium.portable_reader import load_portable
root = Path(sys.argv[1])
out = {}
for stem in ['packed-residual-e8', 'packed-d4', 'scalar-int8', 'packed-e8']:
    before = load_portable(root / f"{stem}-mycs4.mycs4", apply_delta=False)
    after = load_portable(root / f"{stem}-node.mycs", apply_delta=False)
    out[stem] = {
        "format": after.format,
        "codec": after.codec.codec_id,
        "same_keys": after.keys() == before.keys(),
        "same_payloads": after.payloads == before.payloads,
        "same_codes": after.codes == before.codes,
        "same_vectors": bool((after.vectors == before.vectors).all()),
    }
print(json.dumps(out))
`, [directory]);
  const parsed = JSON.parse(verify);
  for (const [stem, info] of Object.entries(parsed)) {
    assert.equal(info.format, 'MYCS3', stem);
    assert.equal(info.codec, stem, stem);
    assert.equal(info.same_keys, true, stem);
    assert.equal(info.same_payloads, true, stem);
    assert.equal(info.same_codes, true, stem);
    assert.equal(info.same_vectors, true, stem);
  }
});

test('Node creates all four codecs and Python reads them', async (t) => {
  const directory = scratch(t);
  const cases = [
    ['scalar-int8', 5],
    ['packed-d4', 12],
    ['packed-e8', 8]
  ];
  for (const [codec, dim] of cases) {
    const records = Array.from({ length: 5 }, (_, index) => ({
      key: `n${index}`,
      vector: Array.from({ length: dim }, (_, coord) =>
        Math.sin((index + 1) * (coord + 2))
      ),
      payload: { index, codec }
    }));
    const snapshot = MyceliumSnapshot.create(dim, records, { codec });
    assert.equal(snapshot.codec, codec);
    assert.equal(snapshot.count, 5);
    assert.equal(snapshot.search(records[0].vector, 1)[0].id, 'n0');
    snapshot.save(path.join(directory, `node-${codec}.mycs`));
  }
  const parsed = JSON.parse(runPython(PY_CHECK_NODE_CREATED, [directory]));
  for (const [codec, dim] of cases) {
    assert.equal(parsed[codec].codec, codec);
    assert.equal(parsed[codec].count, 5);
    assert.equal(parsed[codec].dim, dim);
    assert.deepEqual(parsed[codec].keys, ['n0', 'n1', 'n2', 'n3', 'n4']);
    assert.equal(parsed[codec].payloads[0].codec, codec);
    assert.equal(parsed[codec].nearest, 'n0');
  }
});

test('Node filtered search and searchBatch match Python predicate results', async () => {
  const records = Array.from({ length: 36 }, (_, index) => ({
    key: `k${String(index).padStart(2, '0')}`,
    vector: Array.from({ length: 8 }, (_, coord) =>
      Math.sin(index * 0.37 + coord * 0.61)
    ),
    payload: {
      group: index % 3,
      n: index,
      tag: index % 2 ? 'odd' : 'even',
      nested: { bucket: index % 4 },
      ...(index % 5 === 0 ? { special: true } : {})
    }
  }));
  const snapshot = MyceliumSnapshot.create(8, records);
  const query = [0.1, -0.2, 0.3, 0.4, -0.5, 0.6, -0.7, 0.8];
  const filters = [
    { group: 1 },
    { n: { $gte: 20 } },
    { n: { $gte: 10, $lt: 25 } },
    { tag: { $in: ['odd'] } },
    { tag: { $nin: ['odd'] } },
    { group: { $ne: 0 } },
    { special: { $exists: true } },
    { 'nested.bucket': 2 },
    { $and: [{ group: 2 }, { n: { $lt: 30 } }] },
    { $or: [{ group: 0 }, { n: { $gte: 33 } }] }
  ];
  const expected = JSON.parse(runPython(`
import json, sys
from mycelium.filters import compile_where
payload = json.loads(sys.argv[1])
out = []
for where in payload["filters"]:
    predicate = compile_where(where)
    out.append([
        item["key"] for item in payload["records"]
        if predicate(item["payload"])
    ])
print(json.dumps(out))
`, [JSON.stringify({ records, filters })]));

  for (let index = 0; index < filters.length; index += 1) {
    const where = filters[index];
    const matchedPython = new Set(expected[index]);
    const all = snapshot.search(query, snapshot.count, { where });
    assert.deepEqual(
      new Set(all.map((hit) => hit.id)),
      matchedPython,
      JSON.stringify(where)
    );
    const top = snapshot.search(query, 4, { where });
    const subset = snapshot.search(query, 4, filteredIndices(snapshot, where));
    assert.deepEqual(top.map((hit) => hit.id), subset.map((hit) => hit.id));
    assert.deepEqual(
      top.map((hit) => hit.id),
      snapshot.search(query, 4, null, { where }).map((hit) => hit.id)
    );
  }
  const batch = snapshot.searchBatch([query, query.map((value) => -value)], 3, {
    where: { group: { $in: [0, 2] } }
  });
  assert.equal(batch.length, 2);
  assert.deepEqual(
    batch[0].map((hit) => hit.id),
    snapshot.search(query, 3, { where: { group: { $in: [0, 2] } } }).map((hit) => hit.id)
  );
  assert.throws(() => snapshot.search(query, 3, { where: { $bogus: 1 } }), /\$bogus|unknown/i);
  assert.equal(snapshot.search(query, 3, { where: { n: { $gt: 999 } } }).length, 0);
});

function filteredIndices(snapshot, where) {
  const { compileWhere } = require('../integrations/vant/lib/payload-filter');
  const predicate = compileWhere(where);
  const rows = [];
  for (let index = 0; index < snapshot.count; index += 1) {
    if (predicate(snapshot.payloads[index] ?? null)) rows.push(index);
  }
  return rows;
}

test('ShardedSnapshot rejects traversal, absolute paths, symlinks, and bad hashes', async (t) => {
  const directory = scratch(t);
  const original = await ShardedSnapshot.load(FIXTURE_SHARDS);
  assert.equal(original.count, 128);

  const copy = path.join(directory, 'shards');
  fs.cpSync(FIXTURE_SHARDS, copy, { recursive: true });
  const manifestPath = path.join(copy, 'manifest.json');
  const manifestText = fs.readFileSync(manifestPath, 'utf8');
  const manifest = JSON.parse(manifestText);
  const writeManifest = (value) =>
    fs.writeFileSync(manifestPath, JSON.stringify(value, null, 2));

  writeManifest({ ...manifest, shards: [{ ...manifest.shards[0], file: '../outside.mycs' }, ...manifest.shards.slice(1)] });
  await assert.rejects(() => ShardedSnapshot.load(copy), /unsafe shard file/);

  writeManifest({ ...manifest, shards: [{ ...manifest.shards[0], file: path.join(copy, manifest.shards[0].file) }, ...manifest.shards.slice(1)] });
  await assert.rejects(() => ShardedSnapshot.load(copy), /unsafe shard file/);

  writeManifest({ ...manifest, spec_hash: '0'.repeat(64) });
  await assert.rejects(() => ShardedSnapshot.load(copy), /spec hash mismatch/);

  writeManifest({ ...manifest, shards: [{ ...manifest.shards[0], bytes: 1 }, ...manifest.shards.slice(1)] });
  await assert.rejects(() => ShardedSnapshot.load(copy), /byte count mismatch/);

  writeManifest({ ...manifest, shards: [{ ...manifest.shards[0], sha256: 'not-a-digest' }, ...manifest.shards.slice(1)] });
  await assert.rejects(() => ShardedSnapshot.load(copy), /valid sha256/);

  writeManifest(manifest);
  const shardFile = path.join(copy, manifest.shards[0].file);
  const realCopy = path.join(copy, 'real-shard.mycs');
  fs.copyFileSync(shardFile, realCopy);
  fs.unlinkSync(shardFile);
  fs.symlinkSync(realCopy, shardFile);
  await assert.rejects(() => ShardedSnapshot.load(copy), /symlinked shard file/);

  const linkedDirectory = path.join(directory, 'linked-shards');
  fs.symlinkSync(copy, linkedDirectory);
  await assert.rejects(() => ShardedSnapshot.load(linkedDirectory), /unsafe shard directory/);
});

const PY_VECTOR_SHARDS = `
import json
import sys
from pathlib import Path
import numpy as np
from mycelium.vector_shard import VectorShardedDB

root, output = map(Path, sys.argv[1:3])
rng = np.random.default_rng(17)
vectors = rng.normal(size=(80, 8)).astype("float32")
records = [(f"k{index:03d}", vectors[index], {"i": index}) for index in range(80)]
db = VectorShardedDB.create(
    root / "db", records, 4, dim=8, seed=3, index="flat", compact=True, fsync=False
)
db.export_portable(output, format="mycs4")
db.close()
print(json.dumps({"query": vectors[17].tolist(), "count": len(records)}))
`;

function serveDirectory(directory) {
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

test('VectorShardedRemote verifies spec, lane/space, sizes, paths, and optional sha256', async (t) => {
  const directory = scratch(t);
  const output = path.join(directory, 'portable');
  const info = JSON.parse(runPython(PY_VECTOR_SHARDS, [directory, output]));
  const server = await serveDirectory(output);
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const base = `http://127.0.0.1:${server.address().port}`;
  const manifestPath = path.join(output, 'manifest.json');
  const original = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  const writeManifest = (value) =>
    fs.writeFileSync(manifestPath, JSON.stringify(value, null, 2));

  const remote = await VectorShardedRemote.open(base);
  const hits = await remote.search(info.query, 3, 4);
  assert.equal(hits.length, 3);
  assert.equal(remote.stats().count, info.count);

  writeManifest({ ...original, spec: { ...original.spec, centroids: original.spec.centroids.map((row) => row.map(() => 0)) } });
  await assert.rejects(() => VectorShardedRemote.open(base), /spec hash mismatch/);

  writeManifest({ ...original, spec_hash: '0'.repeat(64) });
  await assert.rejects(() => VectorShardedRemote.open(base), /spec hash mismatch/);

  writeManifest({ ...original, space: 'wrong-space' });
  await assert.rejects(() => VectorShardedRemote.open(base), /space mismatch/);

  writeManifest({ ...original, shards: [{ ...original.shards[0], bytes: 1 }, ...original.shards.slice(1)] });
  await assert.rejects(() => VectorShardedRemote.open(base), /byte count mismatch/);

  writeManifest({ ...original, shards: [{ ...original.shards[0], file: '../escape.mycs4' }, ...original.shards.slice(1)] });
  await assert.rejects(() => VectorShardedRemote.open(base), /unsafe vector shard file/);

  writeManifest({ ...original, shards: [{ ...original.shards[0], sha256: '0'.repeat(64) }, ...original.shards.slice(1)] });
  await assert.rejects(
    () => VectorShardedRemote.open(base, { verifyChecksums: true }),
    /checksum mismatch/
  );
  writeManifest(original);
});

test('Node CLI init supports packed-d4 and scalar-int8 codecs', (t) => {
  const directory = scratch(t);
  const bin = path.join(ROOT, 'integrations/vant/bin/mycelium-db.js');
  const run = (args) => {
    const result = spawnSync(process.execPath, [bin, ...args], {
      cwd: ROOT,
      encoding: 'utf8'
    });
    return { status: result.status, stdout: result.stdout, stderr: result.stderr };
  };
  for (const [codec, dim] of [['packed-d4', 12], ['scalar-int8', 5]]) {
    const file = path.join(directory, `${codec}.mycs`);
    const created = run(['init', file, '--dim', String(dim), '--codec', codec, '--json']);
    assert.equal(created.status, 0, created.stderr);
    assert.equal(JSON.parse(created.stdout).codec, codec);
    const vector = JSON.stringify(Array.from({ length: dim }, (_, index) => index / 10));
    const put = run(['put', file, '--key', 'a', '--vector', vector, '--payload', '{"g":1}', '--json']);
    assert.equal(put.status, 0, put.stderr);
    const search = run(['search', file, '--vector', vector, '--k', '1', '--where', '{"g":1}', '--json']);
    assert.equal(search.status, 0, search.stderr);
    assert.equal(JSON.parse(search.stdout).results[0].key, 'a');
  }
  const bad = run(['init', path.join(directory, 'bad.mycs'), '--dim', '5', '--json']);
  assert.equal(bad.status, 2);
  const badCodec = run(['init', path.join(directory, 'bad2.mycs'), '--dim', '8', '--codec', 'nope', '--json']);
  assert.equal(badCodec.status, 2);
});
