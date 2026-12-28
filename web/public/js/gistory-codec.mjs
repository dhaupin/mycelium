/* Gistory wire codec for the browser colony view.
 *
 * Mirrors the Gistory sync protocol (gistory-sync 1.3.0, pinned at Gistory
 * commit 1b6a454): PBKDF2-SHA256 (100,000 iterations, the chain id as salt)
 * derives a 32-byte AES-256-GCM key; the plaintext is one tag byte
 * (0x01 raw JSON, 0x02 raw-DEFLATE JSON) followed by the JSON body; the wire
 * payload is `base64(iv).base64(ciphertext || tag)`.
 *
 * Everything here runs in the tab with WebCrypto. No key, passphrase, or
 * plaintext leaves this module: callers pass them in and never get them back.
 */

export const PBKDF2_ITERATIONS = 100_000;
export const TAG_RAW = 0x01;
export const TAG_DEFLATE = 0x02;
export const MAX_DECODED_PLAINTEXT_BYTES = 64 * 1024 * 1024;
export const PULL_LIMIT = 500;

const TOKEN_RE = /^GS1-([A-Za-z0-9-]{8,64})\.([A-Za-z0-9_-]{43,128})$/i;
const BASE64_RE = /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/;
const encoder = new TextEncoder();
const decoder = new TextDecoder();

export class GistoryCodecError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'GistoryCodecError';
    this.code = code;
  }
}

function fail(code, message) {
  throw new GistoryCodecError(code, message);
}

export function bytesToHex(bytes) {
  let out = '';
  for (const value of bytes) out += value.toString(16).padStart(2, '0');
  return out;
}

export function bytesToBase64(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

export function base64ToBytes(text) {
  const value = String(text ?? '');
  if (!value || value.length % 4 !== 0 || !BASE64_RE.test(value)) {
    fail('malformed_ciphertext', 'malformed ciphertext');
  }
  let binary;
  try {
    binary = atob(value);
  } catch {
    fail('malformed_ciphertext', 'malformed ciphertext');
  }
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

export function bytesToBase64Url(bytes) {
  return bytesToBase64(bytes).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function randomBytes(length) {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return bytes;
}

export function randomHex(byteLength) {
  return bytesToHex(randomBytes(byteLength));
}

export async function sha256Hex(input) {
  const bytes = typeof input === 'string' ? encoder.encode(input) : input;
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return bytesToHex(new Uint8Array(digest));
}

/** The CLI's default device id for a device name (sha256 prefix, 16 hex). */
export async function deviceIdFor(name) {
  return (await sha256Hex(String(name))).slice(0, 16);
}

/** The observer identity a device reads its own rows under. */
export async function readDeviceIdFor(deviceId) {
  return 'read-' + (await sha256Hex(String(deviceId))).slice(0, 32);
}

export function newWriteSecret() {
  return bytesToBase64Url(randomBytes(32));
}

export function newChainId() {
  return crypto.randomUUID();
}

export function pairingToken(chainId, writeSecret) {
  return `GS1-${chainId}.${writeSecret}`;
}

export function parsePairingToken(token) {
  const match = TOKEN_RE.exec(String(token ?? '').trim());
  if (!match) {
    fail('invalid_token', 'pairing token must look like GS1-<chainId>.<writeSecret>');
  }
  return { chainId: match[1], writeSecret: match[2] };
}

/** Raw 32-byte PBKDF2 key for a passphrase and chain id. */
export async function deriveKeyBytes(passphrase, chainId) {
  if (!passphrase) fail('invalid_passphrase', 'passphrase must not be empty');
  if (!chainId) fail('invalid_chain', 'chain id must not be empty');
  const material = await crypto.subtle.importKey(
    'raw',
    encoder.encode(String(passphrase)),
    'PBKDF2',
    false,
    ['deriveBits'],
  );
  const bits = await crypto.subtle.deriveBits(
    {
      name: 'PBKDF2',
      salt: encoder.encode(String(chainId)),
      iterations: PBKDF2_ITERATIONS,
      hash: 'SHA-256',
    },
    material,
    256,
  );
  return new Uint8Array(bits);
}

/** An AES-256-GCM CryptoKey derived from the passphrase and chain id. */
export async function deriveKey(passphrase, chainId) {
  return crypto.subtle.importKey(
    'raw',
    await deriveKeyBytes(passphrase, chainId),
    { name: 'AES-GCM' },
    false,
    ['encrypt', 'decrypt'],
  );
}

async function toAesKey(key) {
  if (typeof key === 'string' || key instanceof Uint8Array) {
    return crypto.subtle.importKey('raw', key, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
  }
  if (key && key.type === 'secret' && key.algorithm && key.algorithm.name === 'AES-GCM') return key;
  fail('invalid_key', 'expected an AES-GCM key or 32 raw key bytes');
}

function concatBytes(...parts) {
  const length = parts.reduce((total, part) => total + part.length, 0);
  const out = new Uint8Array(length);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

async function deflateRaw(bytes) {
  if (typeof CompressionStream !== 'function') return null;
  try {
    const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream('deflate-raw'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  } catch {
    // A browser without deflate-raw still speaks the protocol: the encoder
    // falls back to the raw tag (0x01), which every relay and CLI accepts.
    return null;
  }
}

async function inflateRaw(bytes) {
  if (typeof DecompressionStream !== 'function') {
    fail('unsupported', 'this browser cannot decompress a deflate payload');
  }
  let out;
  try {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
    out = new Uint8Array(await new Response(stream).arrayBuffer());
  } catch (error) {
    if (error instanceof GistoryCodecError) throw error;
    fail('invalid_plaintext', 'plaintext is not JSON');
  }
  if (out.length > MAX_DECODED_PLAINTEXT_BYTES) {
    fail('too_large', 'ciphertext inflates past the plaintext ceiling');
  }
  return out;
}

export async function encryptPayload(data, key) {
  const aes = await toAesKey(key);
  const body = encoder.encode(JSON.stringify(data));
  const packed = await deflateRaw(body);
  const plain = packed && packed.length < body.length
    ? concatBytes(Uint8Array.of(TAG_DEFLATE), packed)
    : concatBytes(Uint8Array.of(TAG_RAW), body);
  const iv = randomBytes(12);
  const ciphertext = new Uint8Array(
    await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, aes, plain),
  );
  return `${bytesToBase64(iv)}.${bytesToBase64(ciphertext)}`;
}

export async function decryptPayload(payload, key) {
  const aes = await toAesKey(key);
  const text = String(payload ?? '');
  const dot = text.indexOf('.');
  if (dot < 0) fail('malformed_ciphertext', 'malformed ciphertext');
  const iv = base64ToBytes(text.slice(0, dot));
  const ciphertext = base64ToBytes(text.slice(dot + 1));
  if (iv.length !== 12 || ciphertext.length <= 16) fail('malformed_ciphertext', 'malformed ciphertext');
  let plain;
  try {
    plain = new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv }, aes, ciphertext));
  } catch {
    fail('decrypt_failed', 'ciphertext did not authenticate');
  }
  if (!plain.length) fail('invalid_plaintext', 'empty plaintext');
  const tag = plain[0];
  const body = plain.subarray(1);
  let textBytes;
  if (tag === TAG_RAW) textBytes = body;
  else if (tag === TAG_DEFLATE) textBytes = await inflateRaw(body);
  else textBytes = plain;
  try {
    return JSON.parse(decoder.decode(textBytes));
  } catch {
    fail('invalid_plaintext', 'plaintext is not JSON');
  }
}

/** Deterministic JSON with sorted object keys and no whitespace. */
export function canonicalJson(value) {
  if (value === null) return 'null';
  if (Array.isArray(value)) return `[${value.map((item) => canonicalJson(item)).join(',')}]`;
  if (typeof value === 'object') {
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}
