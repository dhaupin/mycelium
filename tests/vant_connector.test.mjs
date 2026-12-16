import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { MyceliumConnector } = require(
  '../integrations/vant/lib/connectors/mycelium.js'
);

function respond(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' }
  });
}

test('connect refuses an unknown contract with a typed error', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () =>
    respond({ ok: true, service: 'mycelium', contract: 3, store: 'open' });
  try {
    const result = await new MyceliumConnector().connect();
    assert.equal(result.connected, false);
    assert.equal(result.code, 'MYCELIUM_CONTRACT_MISMATCH');
  } finally {
    globalThis.fetch = original;
  }
});

test('connect accepts contract 2', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () =>
    respond({ ok: true, service: 'mycelium', contract: 2, store: 'open', dim: 8 });
  try {
    const result = await new MyceliumConnector().connect();
    assert.equal(result.connected, true);
    assert.equal(result.contract, 2);
  } finally {
    globalThis.fetch = original;
  }
});

test('connect refuses a sidecar whose store is not open', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () =>
    respond({ ok: true, service: 'mycelium', contract: 1, store: 'damaged' });
  try {
    const result = await new MyceliumConnector().connect();
    assert.equal(result.connected, false);
    assert.equal(result.code, 'MYCELIUM_STORE_NOT_OPEN');
  } finally {
    globalThis.fetch = original;
  }
});

function installFetch(handler) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : null;
    calls.push({ url: String(url), method: options.method || 'GET', body });
    return handler({ url: String(url), method: options.method || 'GET', body });
  };
  return {
    calls,
    restore() {
      globalThis.fetch = original;
    }
  };
}

test('a connector collection is attached to every POST and never to GET', async () => {
  const fake = installFetch(({ url }) => {
    if (url.endsWith('/health')) {
      return respond({
        ok: true,
        service: 'mycelium',
        contract: 2,
        store: 'open',
        collections: [{ name: 'notes', dim: 4, count: 0 }]
      });
    }
    return respond({ ok: true, count: 1, results: [] });
  });
  try {
    const connector = new MyceliumConnector({
      collection: 'notes',
      embed: async () => [1, 0, 0, 0]
    });
    const health = await connector.connect();
    assert.equal(health.connected, true);
    assert.equal(connector.dim, 4);
    await connector.addAsync('a', 'alpha', { tag: 'x' });
    const write = fake.calls.find((call) => call.url.endsWith('/index'));
    assert.equal(write.body.collection, 'notes');
    const read = fake.calls.find((call) => call.url.endsWith('/health'));
    assert.equal(read.body, null);
  } finally {
    fake.restore();
  }
});

test('addBulk sends one index request with every prepared vector', async () => {
  const fake = installFetch(() =>
    respond({ ok: true, indexed: 2, count: 2 })
  );
  try {
    const connector = new MyceliumConnector({
      embed: async (text) => (text === 'a' ? [1, 0] : [0, 1])
    });
    const result = await connector.addBulk([
      { id: 1, text: 'a', metadata: { n: 1 } },
      { id: 2, text: 'b' }
    ]);
    assert.equal(result.indexed, 2);
    const writes = fake.calls.filter((call) => call.url.endsWith('/index'));
    assert.equal(writes.length, 1);
    assert.deepEqual(
      writes[0].body.items.map((item) => item.id),
      ['1', '2']
    );
  } finally {
    fake.restore();
  }
});

test('searchAsync forwards filters and top_k, and topK 0 never calls out', async () => {
  const fake = installFetch(() =>
    respond({
      ok: true,
      results: [{ id: 'a', text: 'alpha', metadata: {}, score: 1 }]
    })
  );
  try {
    const connector = new MyceliumConnector({ embed: async () => [1, 0] });
    const hits = await connector.searchAsync('alpha', {
      topK: 3,
      where: { tag: 'x' },
      prefix: 'a'
    });
    assert.equal(hits[0].id, 'a');
    const search = fake.calls.find((call) => call.url.endsWith('/search'));
    assert.equal(search.body.top_k, 3);
    assert.deepEqual(search.body.where, { tag: 'x' });
    assert.equal(search.body.prefix, 'a');

    fake.calls.length = 0;
    assert.deepEqual(await connector.searchAsync('alpha', { topK: 0 }), []);
    assert.equal(fake.calls.length, 0);
  } finally {
    fake.restore();
  }
});

test('sync add, search, and delete refuse instead of returning a promise', () => {
  const connector = new MyceliumConnector({ embed: async () => [1, 0] });
  for (const [name, call] of [
    ['add', () => connector.add('a', 'alpha')],
    ['search', () => connector.search('alpha')],
    ['delete', () => connector.delete('a')]
  ]) {
    assert.throws(call, (error) => error.code === 'MYCELIUM_ASYNC_ONLY', name);
  }
});

test('verify and backup use the sidecar maintenance routes', async () => {
  const fake = installFetch(({ url }) => {
    if (url.endsWith('/verify')) return respond({ ok: true, count: 1 });
    return respond({ ok: true, path: '/tmp/copy.npz', bytes: 10 });
  });
  try {
    const connector = new MyceliumConnector();
    const verified = await connector.verifyAsync();
    assert.equal(verified.count, 1);
    const copied = await connector.backupAsync('/tmp/copy.npz');
    assert.equal(copied.path, '/tmp/copy.npz');
    assert.deepEqual(
      fake.calls.map((call) => call.url.split('/').pop()),
      ['verify', 'backup']
    );
  } finally {
    fake.restore();
  }
});


test('callAsync sends a typed EFI call', async () => {
  const fake = installFetch(() =>
    respond({ ok: true, function: 'l2_topk', result: { indices: [0] } })
  );
  try {
    const connector = new MyceliumConnector();
    const result = await connector.callAsync('l2_topk', {
      query: [0, 0],
      rows: [[1, 0]],
      k: 1
    });
    assert.deepEqual(result.result.indices, [0]);
    const call = fake.calls.find((item) => item.url.endsWith('/call'));
    assert.equal(call.method, 'POST');
    assert.equal(call.body.function, 'l2_topk');
    assert.deepEqual(call.body.args.query, [0, 0]);
  } finally {
    fake.restore();
  }
});

test('callAsync rejects an empty function name', async () => {
  const connector = new MyceliumConnector();
  await assert.rejects(() => connector.callAsync(''), {
    code: 'MYCELIUM_BAD_FUNCTION'
  });
});
