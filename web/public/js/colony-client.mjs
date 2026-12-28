/* Browser sync client and colony views for the Gistory relay.
 *
 * Same chain, token, and codec as `mycelium forage`: PBKDF2-SHA256, AES-256-GCM,
 * raw DEFLATE (gistory-codec.mjs), then handshake / push / pull / status on the
 * relay. The passphrase, write secret, and derived key live only in this
 * closure; nothing is written to storage, cookies, or the URL.
 *
 * The roster view mirrors `mycelium.views.device_view` (`mycelium-devices@1`):
 * name, last seen, current shard, claim count, and receipt count per device,
 * sorted by name and id. It is a view of decrypted chain snapshots, not an
 * authority.
 */

import {
  PULL_LIMIT,
  canonicalJson,
  decryptPayload,
  deriveKey,
  deviceIdFor,
  encryptPayload,
  parsePairingToken,
  randomHex,
  readDeviceIdFor,
} from './gistory-codec.mjs';
import { ForageProgressError, validateReceiptShape } from './forage-progress.mjs';
import { CircuitBreaker, withRetry } from './vendor/creadev-qos/retry.js';
import { timeoutSignal } from './vendor/creadev-qos/timeout.js';

export const COLONY_SCHEMA = 'mycelium-colony@1';
export const DEVICES_SCHEMA = 'mycelium-devices@1';
export const COLONY_SECTIONS = ['devices', 'delegations', 'forays', 'claims', 'receipts', 'summaries'];
export const DEFAULT_RELAY = 'https://mycelium-sync.creadev.org';

export class ColonyError extends Error {
  constructor(code, message, status = null) {
    super(message);
    this.name = 'ColonyError';
    this.code = code;
    this.status = status;
  }
}

function fail(code, message, status = null) {
  throw new ColonyError(code, message, status);
}

export function isoSeconds(value = Date.now()) {
  return new Date(value).toISOString().replace(/\.\d{3}Z$/, '+00:00');
}

export function emptyColony() {
  return { schema: COLONY_SCHEMA, devices: {}, delegations: {}, forays: {}, claims: {}, receipts: {}, summaries: {} };
}

export function checkColony(state) {
  if (!state || typeof state !== 'object' || Array.isArray(state)) {
    fail('invalid_colony', 'colony snapshot must be a JSON object');
  }
  if (state.schema !== COLONY_SCHEMA) {
    fail('invalid_colony', `colony schema must be ${COLONY_SCHEMA}`);
  }
  for (const key of COLONY_SECTIONS) {
    const section = state[key];
    if (!section || typeof section !== 'object' || Array.isArray(section)) {
      fail('invalid_colony', `colony snapshot is missing ${key}`);
    }
  }
  return state;
}

function clockNumber(record, field) {
  const value = Number(record?.[field]);
  return Number.isFinite(value) ? value : 0;
}

function clockText(record, field) {
  return String(record?.[field] ?? '');
}

function clockTuple(record, fields) {
  return fields.map((field) => String(record?.[field] ?? ''));
}

function compareTuples(left, right) {
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const a = index < left.length ? left[index] : '';
    const b = index < right.length ? right[index] : '';
    if (typeof a === 'number' && typeof b === 'number') {
      if (a !== b) return a > b ? 1 : -1;
    } else {
      const x = String(a);
      const y = String(b);
      if (x !== y) return x > y ? 1 : -1;
    }
  }
  return 0;
}

function later(candidate, current, clock) {
  if (current === undefined) return true;
  const order = compareTuples(clock(candidate), clock(current));
  if (order !== 0) return order > 0;
  return canonicalJson(candidate) > canonicalJson(current);
}

function mergeLww(left, right, clock) {
  const out = { ...left };
  for (const [key, record] of Object.entries(right)) {
    if (later(record, out[key], clock)) out[key] = record;
  }
  return out;
}

function keyed(records, keyOf) {
  const out = {};
  for (const record of Object.values(records)) out[keyOf(record)] = record;
  return out;
}

/** Pure colony merge, matching `mycelium.colony.merge`. */
export function mergeColony(left, right) {
  checkColony(left);
  checkColony(right);
  for (const receipt of Object.values(right.receipts)) {
    try {
      validateReceiptShape(receipt, 'colony receipt');
    } catch (error) {
      if (error instanceof ForageProgressError) fail('invalid_receipt', `colony receipt is invalid: ${error.message}`);
      throw error;
    }
  }
  const out = emptyColony();
  out.devices = mergeLww(left.devices, right.devices, (record) => [clockText(record, 'lastSeen')]);
  out.delegations = mergeLww(
    keyed(left.delegations, (record) => `${record?.device}|${record?.scope}`),
    keyed(right.delegations, (record) => `${record?.device}|${record?.scope}`),
    (record) => [clockText(record, 'expires')],
  );
  out.forays = mergeLww(left.forays, right.forays, (record) => [clockNumber(record, 'version')]);
  out.claims = mergeLww(left.claims, right.claims, (record) => clockTuple(record, ['expires', 'device']));
  out.receipts = mergeLww(left.receipts, right.receipts, (record) => [clockText(record, 'receipt_hash')]);
  out.summaries = mergeLww(left.summaries, right.summaries, (record) => [clockText(record, 'generatedAt')]);
  return out;
}

export function addDevice(state, { deviceId, name, currentShard = null, now = null }) {
  if (!deviceId || !name) fail('invalid_device', 'a device needs an id and a name');
  const record = { id: deviceId, name, lastSeen: now || isoSeconds() };
  if (currentShard) record.currentShard = currentShard;
  return mergeColony(state, { ...emptyColony(), devices: { [deviceId]: record } });
}

export function addReceipts(state, receipts) {
  const batch = {};
  for (const receipt of receipts) {
    let checked;
    try {
      checked = validateReceiptShape(receipt, 'receipt');
    } catch (error) {
      fail('invalid_receipt', error.message);
    }
    batch[checked.receipt_hash] = checked;
  }
  return mergeColony(state, { ...emptyColony(), receipts: batch });
}

export function colonyCounts(state) {
  checkColony(state);
  const out = {};
  for (const key of COLONY_SECTIONS) out[key] = Object.keys(state[key]).length;
  return out;
}

/** Newest unexpired claim shard for a device, or null. */
export function latestLiveShard(claims, deviceId, stamp) {
  let bestKey = null;
  let bestShard = null;
  for (const claim of Object.values(claims || {})) {
    if (!claim || claim.device !== deviceId) continue;
    const shard = claim.shard;
    const expires = String(claim.expires || '');
    if (!shard || (expires && expires <= stamp)) continue;
    const key = [expires, String(claim.issued || ''), String(shard)];
    if (bestKey === null || compareTuples(key, bestKey) > 0) {
      bestKey = key;
      bestShard = String(shard);
    }
  }
  return bestShard;
}

/** The `mycelium-devices@1` roster view, matching `mycelium.views.device_view`. */
export function deviceView(state, thisDevice = null, now = null) {
  checkColony(state);
  const receipts = new Map();
  for (const receipt of Object.values(state.receipts)) {
    const device = receipt?.device;
    if (device !== undefined && device !== null) receipts.set(device, (receipts.get(device) || 0) + 1);
  }
  const claims = new Map();
  for (const claim of Object.values(state.claims)) {
    const device = claim?.device;
    if (device !== undefined && device !== null) claims.set(device, (claims.get(device) || 0) + 1);
  }
  const stamp = now === null ? isoSeconds() : isoSeconds(now);
  const rows = Object.entries(state.devices).map(([deviceId, record]) => ({
    id: deviceId,
    name: record?.name ?? deviceId,
    lastSeen: record?.lastSeen ?? null,
    currentShard: record?.currentShard || latestLiveShard(state.claims, deviceId, stamp),
    claims: claims.get(deviceId) || 0,
    receipts: receipts.get(deviceId) || 0,
    this: deviceId === thisDevice,
  }));
  rows.sort((left, right) => {
    const byName = compareTuples([left.name], [right.name]);
    return byName !== 0 ? byName : compareTuples([left.id], [right.id]);
  });
  return { schema: DEVICES_SCHEMA, roster: rows.length, thisDevice: thisDevice ?? null, devices: rows };
}

/** Advance one pull page without moving past a blob that did not decrypt. */
export function nextWatermark({ since, serverSeq, seqs, failedSeqs = [], limit = PULL_LIMIT }) {
  const failed = new Set(failedSeqs);
  let nextSince = since;
  for (const seq of seqs) {
    if (failed.has(seq)) {
      return { since: Math.max(since, seq - 1), done: false, failed: true };
    }
    nextSince = Math.max(nextSince, seq);
  }
  if (!seqs.length || seqs.length < limit) {
    return { since: Math.max(nextSince, serverSeq), done: true, failed: false };
  }
  return { since: nextSince, done: nextSince >= serverSeq, failed: false };
}

/** Accept only https relays, plus http on loopback for local `relay:dev`. */
export function normalizeRelay(relay) {
  const raw = String(relay ?? '').trim() || DEFAULT_RELAY;
  let url;
  try {
    url = new URL(raw);
  } catch {
    fail('invalid_relay', 'relay must be a full URL, such as https://mycelium-sync.creadev.org');
  }
  const loopback = ['localhost', '127.0.0.1', '[::1]', '::1'].includes(url.hostname);
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback)) {
    fail('invalid_relay', 'relay must use https (http is allowed only on localhost)');
  }
  return url.href.replace(/\/+$/, '');
}

function retryAfterMs(value) {
  if (!value) return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds * 1000;
  const when = Date.parse(value);
  if (Number.isFinite(when)) return Math.max(0, when - Date.now());
  return null;
}

const RETRY_STATUSES = [408, 429, 500, 502, 503, 504];
const DEFAULT_TIMEOUT_MS = 15000;

/** Internal failure thrown inside the breaker; mapped to ColonyError outside. */
class RelayAttemptError extends Error {
  constructor(code, message, { status = null, retryable = false, retryAfterMs = null } = {}) {
    super(message);
    this.name = 'RelayAttemptError';
    this.code = code;
    this.status = status;
    this.retryable = retryable;
    this.retryAfterMs = retryAfterMs;
  }
}

/**
 * One browser device on one chain. Options:
 *   relay, token, passphrase, deviceName, deviceId, fetchImpl,
 *   retry: { retries, baseDelayMs, maxDelayMs, jitter, statuses },
 *   timeoutMs, circuit: { failureThreshold, successThreshold, resetTimeoutMs, halfOpenMaxCalls, now }
 * Requests run through the vendored @creadev.org/qos pieces: a per-attempt
 * timeoutSignal, withRetry for idempotent GETs only, and a CircuitBreaker
 * around each call. The passphrase and write secret are kept in this closure only.
 */
export function createColonyClient({
  relay = DEFAULT_RELAY,
  token,
  passphrase = '',
  deviceName = '',
  deviceId = null,
  fetchImpl = globalThis.fetch,
  retry = {},
  timeoutMs = DEFAULT_TIMEOUT_MS,
  circuit = {},
} = {}) {
  const pairing = parsePairingToken(token);
  const baseUrl = normalizeRelay(relay);
  const chainId = pairing.chainId;
  const writeSecret = pairing.writeSecret;
  const name = String(deviceName || '').trim() || 'web-forager';
  const retries = retry.retries ?? 2;
  const baseDelayMs = retry.baseDelayMs ?? 500;
  const maxDelayMs = retry.maxDelayMs ?? 5000;
  const jitter = retry.jitter ?? true;
  const retryStatuses = new Set(retry.statuses ?? RETRY_STATUSES);
  if (!Number.isInteger(retries) || retries < 0) fail('invalid_retry', 'retry.retries must be a non-negative integer');
  if (!Number.isFinite(baseDelayMs) || baseDelayMs < 0) fail('invalid_retry', 'retry.baseDelayMs must be a finite number >= 0');
  if (!Number.isFinite(maxDelayMs) || maxDelayMs < 0) fail('invalid_retry', 'retry.maxDelayMs must be a finite number >= 0');
  if (!Number.isFinite(timeoutMs) || timeoutMs < 0) fail('invalid_timeout', 'timeoutMs must be a finite number >= 0');
  const breaker = new CircuitBreaker({
    failureThreshold: circuit.failureThreshold ?? 5,
    successThreshold: circuit.successThreshold ?? 3,
    resetTimeoutMs: circuit.resetTimeoutMs ?? 30000,
    halfOpenMaxCalls: circuit.halfOpenMaxCalls ?? 1,
    now: circuit.now,
  });
  if (typeof fetchImpl !== 'function') fail('unsupported', 'fetch is not available in this browser');

  let keyPromise = null;
  let deviceIdPromise = deviceId ? Promise.resolve(String(deviceId)) : null;

  function ensureKey() {
    if (!passphrase) fail('missing_passphrase', 'A passphrase is required to decrypt the colony.');
    if (!keyPromise) {
      keyPromise = deriveKey(passphrase, chainId).catch((error) => {
        keyPromise = null;
        throw new ColonyError('key_derivation_failed', error.message || String(error));
      });
    }
    return keyPromise;
  }

  function resolveDeviceId() {
    if (!deviceIdPromise) deviceIdPromise = deviceIdFor(name);
    return deviceIdPromise;
  }

  async function request(method, path, { body, headers } = {}) {
    const opts = { method, headers: { accept: 'application/json', ...(headers || {}) } };
    if (body !== undefined) {
      opts.headers['content-type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const idempotent = method === 'GET';
    const route = path.split('?')[0];
    const colonyError = (code, message, status = null) => new ColonyError(code, message, status);

    async function attempt() {
      const signal = timeoutSignal(timeoutMs);
      let response;
      try {
        response = await fetchImpl(baseUrl + path, { ...opts, signal });
      } catch (error) {
        throw new RelayAttemptError('relay_unreachable', `Relay is unreachable: ${error?.message || error}`, {
          retryable: idempotent,
        });
      }
      let text = '';
      try {
        text = await response.text();
      } catch (error) {
        if (signal?.aborted) {
          throw new RelayAttemptError('relay_unreachable', `Relay is unreachable: ${error?.message || error}`, {
            retryable: idempotent,
          });
        }
        text = '';
      }
      let json = null;
      try {
        json = text ? JSON.parse(text) : null;
      } catch {
        json = null;
      }
      const ok = response.ok !== undefined ? response.ok : response.status >= 200 && response.status < 300;
      if (ok) return json ?? {};
      const detail = (json && (json.error || json.message)) || text.slice(0, 200) || `HTTP ${response.status}`;
      const message = `Relay ${method} ${route} failed: ${response.status} ${detail}`;
      if (retryStatuses.has(response.status)) {
        throw new RelayAttemptError('relay_error', message, {
          status: response.status,
          retryable: idempotent,
          retryAfterMs: retryAfterMs(response.headers?.get?.('retry-after')),
        });
      }
      // A definite client answer (400, 401, 403, 404 and the like) is a healthy
      // relay reply: return it as a value so the breaker does not count it.
      return { error: colonyError('relay_error', message, response.status) };
    }

    const run = () => {
      if (!idempotent) return attempt();
      return withRetry(attempt, {
        retries,
        baseDelayMs,
        maxDelayMs,
        jitter,
        retryableErrors: (error) => error instanceof RelayAttemptError && error.retryable,
        delayFor: (error, _attempt, computed) =>
          error instanceof RelayAttemptError && Number.isFinite(error.retryAfterMs) ? error.retryAfterMs : computed,
      });
    };

    let result;
    try {
      result = await breaker.execute(run);
    } catch (error) {
      if (error instanceof ColonyError) throw error;
      if (error instanceof RelayAttemptError) throw colonyError(error.code, error.message, error.status);
      if (error instanceof Error && error.message.startsWith('Circuit open.')) {
        throw colonyError('circuit_open', `Relay ${method} ${route} skipped: ${error.message}`);
      }
      throw error;
    }
    if (result && result.error instanceof ColonyError) throw result.error;
    return result;
  }

  async function handshake() {
    const id = await resolveDeviceId();
    return request('POST', '/sync/handshake', {
      body: { chainId, deviceId: id, deviceName: name, writeSecret },
    });
  }

  async function status() {
    const id = await resolveDeviceId();
    const query = new URLSearchParams({ chain: chainId, deviceId: id });
    return request('GET', `/sync/status?${query}`, { headers: { 'x-gistry-write-secret': writeSecret } });
  }

  async function pullWith(readDevice, since = 0) {
    const key = await ensureKey();
    const records = [];
    const failures = [];
    let watermark = Math.max(0, Math.floor(Number(since) || 0));
    let head = watermark;
    for (let page = 0; page < 20; page += 1) {
      const query = new URLSearchParams({
        chain: chainId,
        since: String(watermark),
        deviceId: readDevice,
        limit: String(PULL_LIMIT),
      });
      const body = await request('GET', `/sync/pull?${query}`);
      const blobs = Array.isArray(body.blobs) ? body.blobs : [];
      const serverSeq = Number(body.serverSeq) || watermark;
      head = Math.max(head, serverSeq);
      const seqs = [];
      const failedSeqs = [];
      for (const blob of blobs) {
        const seq = blob?.seq;
        if (!Number.isInteger(seq)) fail('relay_error', 'relay blob is missing an integer seq');
        seqs.push(seq);
        try {
          const data = await decryptPayload(blob.data ?? '', key);
          records.push({ seq, deviceId: blob.deviceId, createdAt: blob.createdAt ?? null, data });
        } catch (error) {
          failures.push({ seq, deviceId: blob.deviceId, error: error.message || String(error) });
          failedSeqs.push(seq);
          break;
        }
      }
      const step = nextWatermark({ since: watermark, serverSeq, seqs, failedSeqs, limit: PULL_LIMIT });
      watermark = step.since;
      if (step.failed || step.done) break;
    }
    return { records, failures, serverSeq: watermark, head };
  }

  async function pull({ since = 0, includeSelf = false } = {}) {
    const id = await resolveDeviceId();
    const readDevice = includeSelf ? await readDeviceIdFor(id) : id;
    return pullWith(readDevice, since);
  }

  async function push(state) {
    const key = await ensureKey();
    const id = await resolveDeviceId();
    const data = await encryptPayload(state, key);
    return request('POST', '/sync/push', { body: { chainId, deviceId: id, data, writeSecret } });
  }

  async function pullMerged() {
    const pulled = await pull({ includeSelf: true });
    if (pulled.failures.length) {
      const seqs = pulled.failures.slice(0, 3).map((item) => item.seq).join(', ');
      fail('decrypt_failed', `Colony has undecryptable blob(s) at seq ${seqs}. Check the passphrase and token.`);
    }
    let state = emptyColony();
    for (const record of pulled.records) state = mergeColony(state, record.data);
    return { state, pulled: pulled.records.length, head: pulled.head };
  }

  /**
   * Read-only view: `status` + `pull` under a random viewer id. No handshake,
   * no push, no writes.
   */
  async function readColony() {
    await ensureKey();
    const viewerId = `viewer-${randomHex(6)}`;
    const statusBody = await request(
      'GET',
      `/sync/status?${new URLSearchParams({ chain: chainId, deviceId: viewerId })}`,
      { headers: { 'x-gistry-write-secret': writeSecret } },
    );
    const pulled = await pullWith(viewerId);
    if (pulled.failures.length) {
      const seqs = pulled.failures.slice(0, 3).map((item) => item.seq).join(', ');
      fail('decrypt_failed', `Colony has undecryptable blob(s) at seq ${seqs}. Check the passphrase and token.`);
    }
    let state = emptyColony();
    for (const record of pulled.records) state = mergeColony(state, record.data);
    const relayDevices = Array.isArray(statusBody.devices) ? statusBody.devices : [];
    return {
      chain: chainId,
      head: Number(statusBody.serverSeq) || 0,
      version: statusBody.version ?? null,
      relayDevices,
      pulled: pulled.records.length,
      state,
      counts: colonyCounts(state),
      devices: deviceView(state, null),
    };
  }

  /** Join like `mycelium forage join`: handshake, pull, add device, push. */
  async function joinColony() {
    const id = await resolveDeviceId();
    const joined = await handshake();
    const { state, pulled } = await pullMerged();
    const next = addDevice(state, { deviceId: id, name, now: isoSeconds() });
    const pushed = await push(next);
    return {
      chain: chainId,
      device: id,
      head: Number(joined.serverSeq) || 0,
      seq: pushed.seq,
      pulled,
      state: next,
      counts: colonyCounts(next),
      devices: deviceView(next, id),
    };
  }

  /** Publish shape-checked receipts like `mycelium forage publish` (no --require-signature). */
  async function publishReceipts(receipts) {
    const id = await resolveDeviceId();
    await handshake();
    const { state, pulled } = await pullMerged();
    const next = addReceipts(state, receipts);
    const pushed = await push(next);
    return {
      chain: chainId,
      device: id,
      seq: pushed.seq,
      pulled,
      published: receipts.length,
      counts: colonyCounts(next),
    };
  }

  return {
    relay: baseUrl,
    chainId,
    deviceName: name,
    resolveDeviceId,
    handshake,
    status,
    pull,
    push,
    readColony,
    joinColony,
    publishReceipts,
  };
}
