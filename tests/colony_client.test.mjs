import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import {
  ColonyError,
  addDevice,
  addReceipts,
  colonyCounts,
  createColonyClient,
  deviceView,
  emptyColony,
  mergeColony,
  nextWatermark,
} from '../web/public/js/colony-client.mjs';
import {
  GistoryCodecError,
  decryptPayload,
  deriveKey,
  deviceIdFor,
  pairingToken,
  readDeviceIdFor,
} from '../web/public/js/gistory-codec.mjs';

const PASS = 'colony-passphrase';
const CHAIN = 'chain-0001-test';
const SECRET = 'b'.repeat(43);
const TOKEN = pairingToken(CHAIN, SECRET);
const RELAY = 'https://relay.example';

function makeRelay() {
  const blobs = [];
  const devices = new Map();
  const calls = [];
  let seq = 0;
  const json = (status, payload) => ({
    status,
    ok: status >= 200 && status < 300,
    headers: { get: () => null },
    text: async () => JSON.stringify(payload),
  });
  async function fetchImpl(url, opts = {}) {
    const parsed = new URL(url);
    const method = opts.method || 'GET';
    const body = opts.body ? JSON.parse(opts.body) : null;
    const headers = opts.headers || {};
    calls.push({ method, path: parsed.pathname, query: Object.fromEntries(parsed.searchParams), headers, body });
    if (parsed.pathname === '/sync/handshake' && method === 'POST') {
      const member = body.writeSecret === SECRET;
      if (member) devices.set(body.deviceId, { id: body.deviceId, name: body.deviceName, lastSeen: seq + 1 });
      return json(200, { chainId: CHAIN, serverSeq: seq, version: 1, devices: member ? [...devices.values()] : [], writeAuth: true });
    }
    if (parsed.pathname === '/sync/status' && method === 'GET') {
      const member = headers['x-gistry-write-secret'] === SECRET;
      return json(200, { chainId: CHAIN, serverSeq: seq, version: 1, devices: member ? [...devices.values()] : [] });
    }
    if (parsed.pathname === '/sync/pull' && method === 'GET') {
      const since = Number(parsed.searchParams.get('since') || 0);
      const deviceId = parsed.searchParams.get('deviceId');
      const limit = Number(parsed.searchParams.get('limit') || 500);
      const head = seq;
      const rows = blobs
        .filter((blob) => blob.seq > since && blob.seq <= head && blob.deviceId !== deviceId)
        .slice(0, limit);
      return json(200, { blobs: rows, serverSeq: head });
    }
    if (parsed.pathname === '/sync/push' && method === 'POST') {
      if (body.writeSecret !== SECRET) return json(403, { error: 'Wrong write secret' });
      seq += 1;
      blobs.push({ seq, deviceId: body.deviceId, data: body.data, createdAt: 0 });
      return json(200, { seq, serverSeq: seq });
    }
    return json(404, { error: 'not found' });
  }
  return { fetchImpl, calls, blobs, devices, get seq() { return seq; } };
}

function seedReceipt(shard, device, signed = false) {
  return {
    schema: 'mycelium-forage-receipt@1',
    shard,
    foray: 'mycelium-official-e8-64',
    receipt_hash: `receipt-${shard}`,
    device,
    ...(signed ? { signature: `ed25519:${'A'.repeat(43)}:${'B'.repeat(86)}` } : {}),
  };
}

test('join, read, and publish over a relay with the Gistory wire format', async () => {
  const key = await deriveKey(PASS, CHAIN);
  const aId = await deviceIdFor('device-a');
  const bId = await deviceIdFor('device-b');
  const relay = makeRelay();
  const seeder = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: PASS, deviceName: 'device-a', fetchImpl: relay.fetchImpl });
  await seeder.handshake();
  let seedState = addDevice(emptyColony(), { deviceId: aId, name: 'device-a', now: '2026-12-28T00:00:00+00:00' });
  seedState.claims = {
    'shard-a': {
      shard: 'shard-a',
      device: aId,
      foray: 'mycelium-official-e8-64',
      issued: '2026-12-28T00:00:00+00:00',
      expires: '2099-01-01T00:00:00+00:00',
    },
  };
  seedState = addReceipts(seedState, [seedReceipt('shard-a', aId, true)]);
  const seeded = await seeder.push(seedState);
  assert.equal(seeded.seq, 1);

  // Device B joins: handshake -> pull -> add device -> encrypted push.
  const clientB = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: PASS, deviceName: 'device-b', fetchImpl: relay.fetchImpl });
  relay.calls.length = 0;
  const joined = await clientB.joinColony();
  assert.deepEqual(relay.calls.map((call) => `${call.method} ${call.path}`), [
    'POST /sync/handshake',
    'GET /sync/pull',
    'POST /sync/push',
  ]);
  const [handshakeCall, pullCall, pushCall] = relay.calls;
  assert.deepEqual(handshakeCall.body, { chainId: CHAIN, deviceId: bId, deviceName: 'device-b', writeSecret: SECRET });
  assert.equal(pullCall.query.chain, CHAIN);
  assert.equal(pullCall.query.deviceId, await readDeviceIdFor(bId));
  assert.equal(pullCall.query.since, '0');
  assert.equal(pullCall.query.limit, '500');
  assert.match(pushCall.body.data, /^[A-Za-z0-9+/]+=*\.[A-Za-z0-9+/]+=*$/);
  assert.ok(!pushCall.body.data.includes('device-b'), 'the pushed snapshot must be opaque ciphertext');
  assert.equal(pushCall.body.writeSecret, SECRET);
  assert.equal(joined.seq, 2);
  assert.equal(joined.head, 1);
  assert.equal(joined.pulled, 1);
  assert.equal(joined.device, bId);
  assert.deepEqual(joined.counts, { devices: 2, delegations: 0, forays: 0, claims: 1, receipts: 1, summaries: 0 });
  const pushedState = await decryptPayload(pushCall.body.data, key);
  assert.equal(pushedState.devices[bId].name, 'device-b');
  assert.match(pushedState.devices[bId].lastSeen, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/);
  assert.equal(joined.devices.schema, 'mycelium-devices@1');
  assert.equal(joined.devices.roster, 2);
  assert.equal(joined.devices.thisDevice, bId);
  const [alpha, beta] = joined.devices.devices;
  assert.equal(alpha.name, 'device-a');
  assert.equal(alpha.currentShard, 'shard-a');
  assert.equal(alpha.claims, 1);
  assert.equal(alpha.receipts, 1);
  assert.equal(alpha.this, false);
  assert.equal(beta.name, 'device-b');
  assert.equal(beta.id, bId);
  assert.equal(beta.claims, 0);
  assert.equal(beta.receipts, 0);
  assert.equal(beta.currentShard, null);
  assert.equal(beta.this, true);

  // A read-only view: status + pull only, under a random viewer id, no writes.
  const reader = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: PASS, deviceName: 'reader', fetchImpl: relay.fetchImpl });
  relay.calls.length = 0;
  const view = await reader.readColony();
  assert.deepEqual(relay.calls.map((call) => `${call.method} ${call.path}`), ['GET /sync/status', 'GET /sync/pull']);
  assert.ok(!relay.calls.some((call) => call.method === 'POST'));
  const statusCall = relay.calls[0];
  const viewPull = relay.calls[1];
  assert.equal(statusCall.headers['x-gistry-write-secret'], SECRET);
  assert.match(statusCall.query.deviceId, /^viewer-[0-9a-f]{12}$/);
  assert.equal(viewPull.query.deviceId, statusCall.query.deviceId);
  assert.equal(view.chain, CHAIN);
  assert.equal(view.head, 2);
  assert.equal(view.pulled, 2);
  assert.equal(view.relayDevices.length, 2);
  assert.equal(view.counts.devices, 2);
  assert.equal(view.counts.claims, 1);
  assert.equal(view.counts.receipts, 1);
  assert.equal(view.devices.thisDevice, null);
  assert.equal(view.devices.roster, 2);
  assert.equal(view.devices.devices[0].currentShard, 'shard-a');

  // Publishing merges shape-checked receipts and pushes one snapshot.
  relay.calls.length = 0;
  const published = await seeder.publishReceipts([seedReceipt('shard-b', aId)]);
  assert.deepEqual(relay.calls.map((call) => call.method), ['POST', 'GET', 'POST']);
  assert.equal(published.published, 1);
  assert.equal(published.seq, 3);
  assert.equal(published.counts.receipts, 2);
  const afterPublish = await reader.readColony();
  assert.equal(afterPublish.head, 3);
  assert.equal(afterPublish.counts.receipts, 2);
  assert.equal(afterPublish.devices.devices[0].receipts, 2);
});

test('the wrong passphrase fails closed on a blob it cannot decrypt', async () => {
  const relay = makeRelay();
  const seeder = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: PASS, deviceName: 'device-a', fetchImpl: relay.fetchImpl });
  await seeder.handshake();
  await seeder.push(addDevice(emptyColony(), { deviceId: await deviceIdFor('device-a'), name: 'device-a' }));
  const reader = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: 'not-the-passphrase', deviceName: 'reader', fetchImpl: relay.fetchImpl });
  await assert.rejects(
    reader.readColony(),
    (error) => error instanceof ColonyError && error.code === 'decrypt_failed' && /seq 1/.test(error.message),
  );
});

test('a missing passphrase or bad token or bad relay is refused before any request', async () => {
  const relay = makeRelay();
  const noPass = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: '', fetchImpl: relay.fetchImpl });
  await assert.rejects(
    noPass.readColony(),
    (error) => error instanceof ColonyError && error.code === 'missing_passphrase',
  );
  assert.throws(
    () => createColonyClient({ relay: RELAY, token: 'not-a-token', passphrase: PASS, fetchImpl: relay.fetchImpl }),
    (error) => error instanceof GistoryCodecError && error.code === 'invalid_token',
  );
  assert.throws(
    () => createColonyClient({ relay: 'http://relay.example', token: TOKEN, passphrase: PASS, fetchImpl: relay.fetchImpl }),
    (error) => error instanceof ColonyError && error.code === 'invalid_relay',
  );
  const local = createColonyClient({ relay: 'http://localhost:8788/', token: TOKEN, passphrase: PASS, fetchImpl: relay.fetchImpl });
  assert.equal(local.relay, 'http://localhost:8788');
  assert.equal(relay.calls.length, 0);
});

test('GET retries 429 and 503 through qos withRetry and surfaces the last status', async () => {
  let calls = 0;
  const flaky = async () => {
    calls += 1;
    return calls === 1
      ? { status: 429, ok: false, headers: { get: (name) => (name === 'retry-after' ? '0' : null) }, text: async () => JSON.stringify({ error: 'slow down' }) }
      : { status: 200, ok: true, headers: { get: () => null }, text: async () => JSON.stringify({ chainId: CHAIN, serverSeq: 3, version: 1, devices: [] }) };
  };
  const client = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: flaky,
    retry: { retries: 2, baseDelayMs: 5000, jitter: false },
  });
  const started = Date.now();
  const body = await client.status();
  assert.equal(calls, 2);
  assert.equal(body.serverSeq, 3);
  assert.ok(Date.now() - started < 2000, 'a Retry-After of 0 is honored instead of the computed backoff');

  let attempts = 0;
  const down = async () => {
    attempts += 1;
    return { status: 503, ok: false, headers: { get: () => null }, text: async () => JSON.stringify({ error: 'maintenance' }) };
  };
  const failing = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: down,
    retry: { retries: 2, baseDelayMs: 0, jitter: false },
  });
  await assert.rejects(
    failing.status(),
    (error) => error instanceof ColonyError && error.code === 'relay_error' && error.status === 503 && /maintenance/.test(error.message),
  );
  assert.equal(attempts, 3);
});

test('POST handshake and push are single-attempt like qosFetch unsafe methods', async () => {
  let attempts = 0;
  const down = async () => {
    attempts += 1;
    return { status: 503, ok: false, headers: { get: () => null }, text: async () => JSON.stringify({ error: 'maintenance' }) };
  };
  const failing = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: down,
    retry: { retries: 3, baseDelayMs: 0, jitter: false },
  });
  await assert.rejects(
    failing.handshake(),
    (error) => error instanceof ColonyError && error.code === 'relay_error' && error.status === 503 && /maintenance/.test(error.message),
  );
  assert.equal(attempts, 1);
});

test('a slow attempt aborts on its qos timeout signal and fails as unreachable', async (t) => {
  // The abort is the only thing this test awaits, and neither AbortSignal.timeout
  // nor the qos fallback pins the event loop, so Node 20 drains it and node:test
  // reports cancelledByParent instead of the rejection.
  const pin = setTimeout(() => {}, 10_000);
  t.after(() => clearTimeout(pin));
  const signals = [];
  const hanging = (url, opts) => {
    signals.push(opts.signal);
    return new Promise((resolve, reject) => {
      opts.signal.addEventListener('abort', () => reject(new Error('The operation was aborted')), { once: true });
    });
  };
  const client = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: hanging,
    timeoutMs: 20,
    retry: { retries: 1, baseDelayMs: 0, jitter: false },
  });
  await assert.rejects(
    client.status(),
    (error) => error instanceof ColonyError && error.code === 'relay_unreachable' && /aborted/i.test(error.message),
  );
  assert.equal(signals.length, 2);
  assert.ok(signals.every((signal) => signal instanceof AbortSignal));
  assert.notEqual(signals[0], signals[1], 'each attempt gets a fresh timeout signal');

  let posts = 0;
  const slowPost = (url, opts) => {
    posts += 1;
    return new Promise((resolve, reject) => {
      opts.signal.addEventListener('abort', () => reject(new Error('The operation was aborted')), { once: true });
    });
  };
  const posting = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: slowPost,
    timeoutMs: 20,
    retry: { retries: 2, baseDelayMs: 0, jitter: false },
  });
  await assert.rejects(posting.handshake(), (error) => error instanceof ColonyError && error.code === 'relay_unreachable');
  assert.equal(posts, 1, 'a handshake timeout is never retried');
});

test('the qos circuit breaker opens, fails fast, and closes after half-open probes succeed', async () => {
  let now = 1000;
  let calls = 0;
  let healthy = false;
  const fetchImpl = async (url) => {
    calls += 1;
    if (!healthy) throw new Error('connect ECONNREFUSED');
    const parsed = new URL(url);
    if (parsed.pathname === '/sync/status') {
      return { status: 200, ok: true, headers: { get: () => null }, text: async () => JSON.stringify({ chainId: CHAIN, serverSeq: 1, version: 1, devices: [] }) };
    }
    return { status: 404, ok: false, headers: { get: () => null }, text: async () => JSON.stringify({ error: 'not found' }) };
  };
  const client = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl,
    retry: { retries: 0, jitter: false },
    circuit: { failureThreshold: 2, successThreshold: 2, resetTimeoutMs: 1000, now: () => now },
  });
  for (let i = 0; i < 2; i += 1) {
    await assert.rejects(client.status(), (error) => error instanceof ColonyError && error.code === 'relay_unreachable');
  }
  assert.equal(calls, 2);
  await assert.rejects(
    client.status(),
    (error) => error instanceof ColonyError && error.code === 'circuit_open' && /Circuit open/.test(error.message),
  );
  assert.equal(calls, 2, 'an open breaker fails fast without calling the relay');

  healthy = true;
  now += 1001;
  const first = await client.status();
  assert.equal(first.serverSeq, 1);
  assert.equal(calls, 3, 'the cooldown allows one half-open probe');
  await client.status();
  assert.equal(calls, 4);
  await client.status();
  assert.equal(calls, 5, 'after two probe successes the breaker is closed and calls continue');
});

test('a failed half-open probe reopens the breaker', async () => {
  let now = 0;
  let calls = 0;
  const down = async () => {
    calls += 1;
    throw new Error('connect ECONNREFUSED');
  };
  const client = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: down,
    retry: { retries: 0, jitter: false },
    circuit: { failureThreshold: 1, resetTimeoutMs: 500, now: () => now },
  });
  await assert.rejects(client.status(), (error) => error instanceof ColonyError && error.code === 'relay_unreachable');
  await assert.rejects(client.status(), (error) => error instanceof ColonyError && error.code === 'circuit_open');
  assert.equal(calls, 1);
  now += 501;
  await assert.rejects(client.status(), (error) => error instanceof ColonyError && error.code === 'relay_unreachable');
  assert.equal(calls, 2, 'the cooled-down probe reached the relay once');
  await assert.rejects(client.status(), (error) => error instanceof ColonyError && error.code === 'circuit_open');
  assert.equal(calls, 2, 'the failed probe reopened the breaker');
});

test('a definite 404 answer is one attempt and never counts as a circuit failure', async () => {
  let calls = 0;
  const missing = async () => {
    calls += 1;
    return { status: 404, ok: false, headers: { get: () => null }, text: async () => JSON.stringify({ error: 'Unknown sync chain' }) };
  };
  const client = createColonyClient({
    relay: RELAY,
    token: TOKEN,
    passphrase: PASS,
    fetchImpl: missing,
    retry: { retries: 2, baseDelayMs: 0, jitter: false },
    circuit: { failureThreshold: 1 },
  });
  for (let i = 0; i < 3; i += 1) {
    await assert.rejects(
      client.status(),
      (error) => error instanceof ColonyError && error.code === 'relay_error' && error.status === 404 && /Unknown sync chain/.test(error.message),
    );
  }
  assert.equal(calls, 3);
});

test('an unknown chain surfaces the relay 404 message', async () => {
  const missing = async () => ({
    status: 404,
    ok: false,
    headers: { get: () => null },
    text: async () => JSON.stringify({ error: 'Unknown sync chain' }),
  });
  const client = createColonyClient({ relay: RELAY, token: TOKEN, passphrase: PASS, fetchImpl: missing });
  await assert.rejects(
    client.readColony(),
    (error) => error instanceof ColonyError && error.code === 'relay_error' && error.status === 404 && /Unknown sync chain/.test(error.message),
  );
});

test('deviceView mirrors the Python roster rules', () => {
  const state = {
    schema: 'mycelium-colony@1',
    devices: {
      a: { name: 'alpha', lastSeen: '2026-01-01T00:00:00+00:00' },
      b: { name: 'beta', lastSeen: '2026-01-01T00:01:00+00:00', currentShard: 's-record' },
      c: { name: 'gamma', lastSeen: '2026-01-01T00:02:00+00:00' },
    },
    delegations: {},
    forays: {},
    claims: {
      's-old': { shard: 's-old', device: 'a', issued: '2026-01-01T00:00:00+00:00', expires: '2026-01-01T00:15:00+00:00' },
      's-new': { shard: 's-new', device: 'a', issued: '2026-01-01T00:10:00+00:00', expires: '2026-01-01T00:25:00+00:00' },
      's-expired': { shard: 's-expired', device: 'c', issued: '2026-01-01T00:00:00+00:00', expires: '2026-01-01T00:04:00+00:00' },
    },
    receipts: {
      h1: { device: 'a' },
      h2: { device: 'a' },
      h3: { device: 'b' },
    },
    summaries: {},
  };
  const view = deviceView(state, 'a', '2026-01-01T00:05:00+00:00');
  assert.equal(view.schema, 'mycelium-devices@1');
  assert.equal(view.roster, 3);
  assert.equal(view.thisDevice, 'a');
  const byId = Object.fromEntries(view.devices.map((row) => [row.id, row]));
  assert.equal(byId.a.currentShard, 's-new');
  assert.equal(byId.a.claims, 2);
  assert.equal(byId.a.receipts, 2);
  assert.equal(byId.a.this, true);
  assert.equal(byId.b.currentShard, 's-record', 'a recorded shard wins over claims');
  assert.equal(byId.b.receipts, 1);
  assert.equal(byId.c.currentShard, null, 'an expired claim is not a current shard');
  assert.deepEqual(view.devices.map((row) => row.name), ['alpha', 'beta', 'gamma']);
});

test('mergeColony applies last-write-wins clocks and rejects bad receipts', () => {
  const left = {
    ...emptyColony(),
    devices: { a: { id: 'a', name: 'old', lastSeen: '2026-01-01T00:00:00+00:00' } },
    claims: { s: { shard: 's', device: 'a', expires: '2026-01-01T00:15:00+00:00' } },
  };
  const right = {
    ...emptyColony(),
    devices: { a: { id: 'a', name: 'new', lastSeen: '2026-01-01T00:05:00+00:00' } },
    claims: { s: { shard: 's', device: 'b', expires: '2026-01-01T00:30:00+00:00' } },
  };
  const merged = mergeColony(left, right);
  assert.equal(merged.devices.a.name, 'new');
  assert.equal(merged.claims.s.device, 'b');
  assert.equal(merged.claims.s.expires, '2026-01-01T00:30:00+00:00');
  assert.deepEqual(colonyCounts(merged), { devices: 1, delegations: 0, forays: 0, claims: 1, receipts: 0, summaries: 0 });
  assert.throws(
    () => mergeColony(left, { ...emptyColony(), receipts: { h: { schema: 'mycelium-foray@1' } } }),
    (error) => error instanceof ColonyError && error.code === 'invalid_receipt',
  );
  assert.throws(
    () => mergeColony(left, { schema: 'wrong' }),
    (error) => error instanceof ColonyError && error.code === 'invalid_colony',
  );
});

test('nextWatermark stops before a failed seq and jumps to the head on a short page', () => {
  assert.deepEqual(
    nextWatermark({ since: 0, serverSeq: 5, seqs: [1, 2], failedSeqs: [2], limit: 500 }),
    { since: 1, done: false, failed: true },
  );
  assert.deepEqual(
    nextWatermark({ since: 0, serverSeq: 5, seqs: [1, 2], limit: 500 }),
    { since: 5, done: true, failed: false },
  );
  assert.deepEqual(
    nextWatermark({ since: 0, serverSeq: 5, seqs: [1, 2], limit: 2 }),
    { since: 2, done: false, failed: false },
  );
});

test('browser qos vendor files match the pinned package', async () => {
  const root = new URL('../', import.meta.url);
  const pkg = JSON.parse(await readFile(new URL('package.json', root), 'utf8'));
  assert.equal(pkg.devDependencies['@creadev.org/qos'], '0.7.2');
  const vendorDir = new URL('web/public/js/vendor/creadev-qos/', root);
  const pinned = {
    LICENSE: '564c2b711d4b0b625a9caf4ace0c3dbdfd23a84bab39516d08715087413e16bd',
    'clock-guard.js': '4f0773040a5b4b3b7945a975427dd1343f8f268c7f7e95a336ae10f1f63605bb',
    'clock.js': '37d15315f719b4e9f21481c3380f41a39313af3374c4eee9c2da7b261fd65bd5',
    'retry.js': 'c1695c4152a67ce72755c4cf38e6a0c780004271a7cea5c719307e368e75bd8e',
    'timeout.js': 'b501f8d9ee900b1d1721d5e4bfad780484ee03d2c00028281014c12498b3cb82',
  };
  for (const [name, hash] of Object.entries(pinned)) {
    const bytes = await readFile(new URL(name, vendorDir));
    assert.equal(createHash('sha256').update(bytes).digest('hex'), hash, `${name} is pinned to @creadev.org/qos 0.7.2`);
  }
  const installed = new URL('node_modules/@creadev.org/qos/', root);
  let hasInstalled = true;
  try {
    await readFile(new URL('package.json', installed));
  } catch {
    hasInstalled = false;
  }
  if (hasInstalled) {
    for (const name of Object.keys(pinned)) {
      const source = name === 'LICENSE' ? 'LICENSE' : `dist/${name}`;
      assert.deepEqual(
        await readFile(new URL(name, vendorDir)),
        await readFile(new URL(source, installed)),
        `${name} matches the installed package byte for byte`,
      );
    }
  }
});

test('browser sync sources keep credentials out of storage and make no implicit request', async () => {
  const files = [
    '../web/public/js/gistory-codec.mjs',
    '../web/public/js/forage-progress.mjs',
    '../web/public/js/colony-client.mjs',
    '../web/src/pages/Colony.jsx',
  ];
  for (const file of files) {
    const source = await readFile(new URL(file, import.meta.url), 'utf8');
    for (const forbidden of ['localStorage', 'sessionStorage', 'indexedDB', 'document.cookie', 'sendBeacon']) {
      assert.ok(!source.includes(forbidden), `${file} must not use ${forbidden}`);
    }
    assert.ok(!/\bfetch\s*\(/.test(source), `${file} must not call global fetch directly`);
  }
});
