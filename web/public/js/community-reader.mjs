/* Read-only MYCS3 reader for the static community page.
 *
 * The page fetches the pointer first, then the snapshot. A stale pointer (wrong
 * hash, byte size, or record count), a tampered byte, an unknown schema, or a
 * missing or invalid lane_visibility fails closed. The generator rejects a
 * non-public snapshot before publishing;
 * the published community snapshot is public. This module never writes and
 * never uploads.
 */

const MAGIC = new Uint8Array([77, 89, 67, 83, 51, 10]); // "MYCS3\n"
const POINTER_SCHEMA = 'mycelium-community-pointer@1';
const RECORD_SCHEMA = 'mycelium-community-record@1';
const SNAPSHOT_FORMAT = 'mycelium-snapshot';
const SNAPSHOT_VERSION = 2;

export class CommunitySnapshotError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'CommunitySnapshotError';
    this.code = code;
  }
}

function fail(code, message) {
  throw new CommunitySnapshotError(code, message);
}

function readUint32(bytes, offset) {
  if (offset < 0 || offset + 4 > bytes.length) {
    fail('truncated', 'truncated MYCS3 header');
  }
  return (
    (bytes[offset] |
      (bytes[offset + 1] << 8) |
      (bytes[offset + 2] << 16) |
      (bytes[offset + 3] << 24)) >>>
    0
  );
}

function startsWithMagic(bytes) {
  if (bytes.length < MAGIC.length) return false;
  for (let index = 0; index < MAGIC.length; index += 1) {
    if (bytes[index] !== MAGIC[index]) return false;
  }
  return true;
}

function toHex(bytes) {
  let out = '';
  for (const value of bytes) out += value.toString(16).padStart(2, '0');
  return out;
}

async function sha256Hex(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return toHex(new Uint8Array(digest));
}

function equalHex(left, right) {
  if (typeof left !== 'string' || typeof right !== 'string') return false;
  if (left.length !== right.length) return false;
  let diff = 0;
  for (let index = 0; index < left.length; index += 1) {
    diff |= left.charCodeAt(index) ^ right.charCodeAt(index);
  }
  return diff === 0;
}

async function inflateZlib(bytes) {
  if (typeof DecompressionStream !== 'function') {
    fail('unsupported', 'this browser cannot decompress MYCS3 manifests');
  }
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'));
  const inflated = await new Response(stream).arrayBuffer();
  return new Uint8Array(inflated);
}

function validateRecord(key, payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    fail('invalid_record', `${key}: payload is not an object`);
  }
  if (payload.schema !== RECORD_SCHEMA) {
    fail('invalid_record', `${key}: unknown record schema`);
  }
  if (typeof payload.type !== 'string' || !payload.type) {
    fail('invalid_record', `${key}: missing record type`);
  }
  if (typeof payload.id !== 'string' || !payload.id) {
    fail('invalid_record', `${key}: missing record id`);
  }
}

export async function parseCommunitySnapshot(input, options = {}) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  if (!startsWithMagic(bytes)) {
    fail('bad_magic', 'not a MYCS3 snapshot');
  }

  const actualSha256 = await sha256Hex(bytes);
  if (options.expectedSha256 && !equalHex(actualSha256, String(options.expectedSha256).toLowerCase())) {
    fail('stale_pointer', 'snapshot hash does not match its pointer');
  }
  if (options.expectedBytes !== undefined && bytes.length !== Number(options.expectedBytes)) {
    fail('stale_pointer', 'snapshot size does not match its pointer');
  }

  let offset = MAGIC.length;
  const manifestLength = readUint32(bytes, offset);
  offset += 4;
  if (offset + manifestLength > bytes.length) {
    fail('truncated', 'truncated MYCS3 manifest');
  }
  const manifestBytes = bytes.subarray(offset, offset + manifestLength);
  offset += manifestLength;
  const codesLength = readUint32(bytes, offset);
  offset += 4;
  if (offset + codesLength + 32 !== bytes.length) {
    fail('truncated', 'MYCS3 length does not match its checksum');
  }
  const bodyEnd = offset + codesLength;
  const expectedBodyHash = await sha256Hex(bytes.subarray(MAGIC.length, bodyEnd));
  const storedBodyHash = toHex(bytes.subarray(bodyEnd, bodyEnd + 32));
  if (!equalHex(expectedBodyHash, storedBodyHash)) {
    fail('checksum_mismatch', 'MYCS3 checksum mismatch');
  }

  let manifest;
  try {
    manifest = JSON.parse(new TextDecoder().decode(await inflateZlib(manifestBytes)));
  } catch (error) {
    if (error instanceof CommunitySnapshotError) throw error;
    fail('bad_manifest', `cannot read MYCS3 manifest: ${error.message || error}`);
  }
  if (manifest.format !== SNAPSHOT_FORMAT || Number(manifest.version) !== SNAPSHOT_VERSION) {
    fail('unsupported', 'unsupported snapshot format');
  }
  if (manifest.lane_visibility !== 'public' && manifest.lane_visibility !== 'private') {
    fail('invalid_visibility', 'snapshot has an invalid lane_visibility');
  }
  if (!Array.isArray(manifest.keys) || !Array.isArray(manifest.payloads)) {
    fail('bad_manifest', 'snapshot manifest is missing keys or payloads');
  }
  if (manifest.keys.length !== manifest.payloads.length) {
    fail('bad_manifest', 'snapshot keys and payloads disagree');
  }
  if (!Number.isInteger(manifest.count) || manifest.count !== manifest.keys.length) {
    fail('bad_manifest', 'snapshot count does not match its records');
  }
  if (options.expectedCount !== undefined && Number(options.expectedCount) !== manifest.count) {
    fail('stale_pointer', 'snapshot count does not match its pointer');
  }

  const records = manifest.keys.map((key, index) => {
    const payload = manifest.payloads[index];
    validateRecord(key, payload);
    return { key, payload };
  });
  return {
    manifest,
    records,
    sha256: actualSha256,
    bytes: bytes.length,
    lane_visibility: manifest.lane_visibility,
  };
}

export async function loadCommunitySnapshot(pointerUrl, options = {}) {
  const pointerResponse = await fetch(pointerUrl, { cache: 'no-store' });
  if (!pointerResponse.ok) {
    fail('pointer_fetch_failed', `community pointer returned ${pointerResponse.status}`);
  }
  let pointer;
  try {
    pointer = await pointerResponse.json();
  } catch (error) {
    fail('bad_pointer', `community pointer is not JSON: ${error.message || error}`);
  }
  if (pointer.schema !== POINTER_SCHEMA) {
    fail('bad_pointer', 'unknown community pointer schema');
  }
  if (typeof pointer.snapshot !== 'string' || !pointer.snapshot) {
    fail('bad_pointer', 'community pointer is missing a snapshot path');
  }
  if (!Number.isInteger(pointer.snapshot_bytes) || pointer.snapshot_bytes <= 0) {
    fail('bad_pointer', 'community pointer is missing a valid snapshot size');
  }
  const snapshotUrl = new URL(pointer.snapshot, new URL(pointerUrl, document.baseURI));
  const snapshotResponse = await fetch(snapshotUrl, { cache: 'no-store' });
  if (!snapshotResponse.ok) {
    fail('snapshot_fetch_failed', `community snapshot returned ${snapshotResponse.status}`);
  }
  const bytes = new Uint8Array(await snapshotResponse.arrayBuffer());
  return parseCommunitySnapshot(bytes, {
    ...options,
    expectedSha256: pointer.snapshot_sha256,
    expectedBytes: pointer.snapshot_bytes,
    expectedCount: pointer.record_count,
  });
}
