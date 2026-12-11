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
