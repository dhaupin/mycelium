/**
 * Portable Mycelium snapshot reader for Node.
 *
 * Reads `MYCS1`/`MYCS2`/`MYCS3`/`MYCS4` snapshots and writes checksummed
 * `MYCS3` snapshots. Node decodes the packed E8 base/residual, searches,
 * appends vectors, and saves without a Python process or a sidecar.
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const codecCore = require('../../../shared/codec-core');

const MAGIC = Buffer.from('MYCS3\n');
const MAGIC_V2 = Buffer.from('MYCS2\n');
const MAGIC_V1 = Buffer.from('MYCS1\n');
const MAGIC4 = Buffer.from('MYCS4\n');
const DELTA_MAGIC = Buffer.from('MYCD3\n');
const DELTA_MAGIC_V2 = Buffer.from('MYCD2\n');
const DELTA_MAGIC_V1 = Buffer.from('MYCD1\n');

const LANE_VISIBILITIES = new Set(['public', 'private']);
const CODEC_ALIASES = new Map([['e8_residual', 'packed-residual-e8']]);
const CODEC_IDS = new Set([
    'packed-residual-e8',
    'packed-e8',
    'packed-d4',
    'scalar-int8'
]);

function normalizeLaneVisibility(value) {
    if (value === undefined || value === null) return 'public';
    const scope = String(value).trim().toLowerCase();
    if (!LANE_VISIBILITIES.has(scope)) {
        throw new Error(
            `lane visibility must be one of ['private', 'public'], not ${JSON.stringify(value)}`
        );
    }
    return scope;
}

function readUInt32(buffer, offset) {
    if (offset + 4 > buffer.length) {
        throw new Error('truncated mycelium portable snapshot');
    }
    return buffer.readUInt32LE(offset);
}

const MYCS4_HEADER_SIZE = 64;
const MYCS4_ENTRY_SIZE = 32;
const MYCS4_REQUIRED = [1, 2, 3, 4, 5];

function readUInt64(buffer, offset) {
    if (offset + 8 > buffer.length) {
        throw new Error('truncated mycelium portable snapshot');
    }
    const value = buffer.readBigUInt64LE(offset);
    if (value > BigInt(Number.MAX_SAFE_INTEGER)) {
        throw new Error('mycelium portable snapshot offset is too large');
    }
    return Number(value);
}

function canonicalNumber(value) {
    if (value === 0) return '0';
    if (!Number.isFinite(value)) {
        throw new Error('canonical JSON cannot hold a non-finite number');
    }
    const [mantissa, exponent] = Number(value).toExponential(17).split('e');
    const trimmed = mantissa.replace(/0+$/, '').replace(/\.$/, '');
    const power = Number(exponent);
    return `${trimmed}e${power >= 0 ? '+' : ''}${power}`;
}

function canonicalJson(value) {
    if (value === null) return 'null';
    if (value === true) return 'true';
    if (value === false) return 'false';
    if (typeof value === 'number') return canonicalNumber(value);
    if (typeof value === 'string') return JSON.stringify(value);
    if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
    if (typeof value === 'object') {
        return `{${Object.keys(value)
            .sort()
            .map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`)
            .join(',')}}`;
    }
    throw new Error(`unsupported canonical JSON value: ${typeof value}`);
}

function mycs4ContentHash(manifest) {
    const body = {};
    for (const [key, value] of Object.entries(manifest)) {
        if (key !== 'content_hash' && key !== 'created' && key !== 'updated') {
            body[key] = value;
        }
    }
    return crypto.createHash('sha256').update(canonicalJson(body), 'utf8').digest('hex');
}

function normalizeCodecId(value) {
    if (typeof value !== 'string' || value.length === 0) {
        throw new Error('mycelium codec id must be a non-empty string');
    }
    const id = CODEC_ALIASES.get(value) || value;
    if (!CODEC_IDS.has(id)) {
        throw new Error(`unknown mycelium codec: ${value}`);
    }
    return id;
}

function validateCodecDescriptor(manifest) {
    const descriptor = manifest.codec_descriptor;
    if (!descriptor || typeof descriptor !== 'object' || Array.isArray(descriptor)) {
        throw new Error('codec descriptor must be an object');
    }
    for (const key of ['id', 'version', 'params', 'digest']) {
        if (!(key in descriptor)) {
            throw new Error(`codec descriptor is missing ${key}`);
        }
    }
    const id = normalizeCodecId(descriptor.id);
    if (descriptor.version !== 1) {
        throw new Error(`unsupported codec descriptor version: ${descriptor.version}`);
    }
    const params = descriptor.params;
    if (!params || typeof params !== 'object' || Array.isArray(params)) {
        throw new Error('codec descriptor params must be an object');
    }
    if (
        typeof descriptor.digest !== 'string' ||
        !/^[0-9a-f]{64}$/.test(descriptor.digest)
    ) {
        throw new Error(
            'codec descriptor digest must be 64 lowercase hex characters'
        );
    }
    const actual = crypto
        .createHash('sha256')
        .update(canonicalJson(params), 'utf8')
        .digest('hex');
    if (actual !== descriptor.digest) {
        throw new Error('codec descriptor digest mismatch');
    }
    if (manifest.codec !== undefined && manifest.codec !== null) {
        if (normalizeCodecId(manifest.codec) !== id) {
            throw new Error('codec descriptor id disagrees with manifest codec');
        }
    }
    for (const field of [
        'dim',
        'code_nbytes',
        'n_blocks',
        'bits',
        'base_bits',
        'residual_bits'
    ]) {
        if (
            params[field] !== undefined &&
            params[field] !== null &&
            manifest[field] !== undefined &&
            manifest[field] !== null &&
            Number(params[field]) !== Number(manifest[field])
        ) {
            throw new Error(`codec descriptor ${field} disagrees with manifest`);
        }
    }
    return descriptor;
}

function parseMycs4(raw) {
    if (raw.length < MYCS4_HEADER_SIZE) {
        throw new Error('truncated MYCS4 snapshot header');
    }
    if (!raw.subarray(0, MAGIC4.length).equals(MAGIC4)) {
        throw new Error('not a MYCS4 snapshot');
    }
    const version = raw.readUInt16LE(6);
    const flags = raw.readUInt16LE(8);
    const headerSize = raw.readUInt16LE(10);
    if (version !== 1) throw new Error(`unsupported MYCS4 header version: ${version}`);
    if (flags !== 0) throw new Error(`unsupported MYCS4 flags: ${flags}`);
    if (headerSize !== MYCS4_HEADER_SIZE) {
        throw new Error(`unsupported MYCS4 header size: ${headerSize}`);
    }
    const sectionCount = raw.readUInt32LE(12);
    const fileLength = readUInt64(raw, 16);
    const directoryOffset = readUInt64(raw, 24);
    const directoryLength = raw.readUInt32LE(32);
    const headerCrc = raw.readUInt32LE(36);
    if (crc32(raw.subarray(0, 36)) !== headerCrc) {
        throw new Error('MYCS4 header checksum mismatch');
    }
    for (let index = 40; index < MYCS4_HEADER_SIZE; index += 1) {
        if (raw[index] !== 0) {
            throw new Error('MYCS4 header reserved bytes are not zero');
        }
    }
    if (fileLength !== raw.length) {
        throw new Error('MYCS4 file length does not match the file');
    }
    if (directoryOffset !== MYCS4_HEADER_SIZE) {
        throw new Error('MYCS4 directory must follow the header');
    }
    if (directoryLength !== sectionCount * MYCS4_ENTRY_SIZE) {
        throw new Error('MYCS4 directory length does not match section count');
    }
    const sections = new Map();
    let previousId = -1;
    let previousEnd = MYCS4_HEADER_SIZE + directoryLength;
    for (let index = 0; index < sectionCount; index += 1) {
        const base = directoryOffset + index * MYCS4_ENTRY_SIZE;
        const sectionId = raw.readUInt32LE(base);
        const sectionFlags = raw.readUInt32LE(base + 4);
        const offset = readUInt64(raw, base + 8);
        const length = readUInt64(raw, base + 16);
        const sectionCrc = raw.readUInt32LE(base + 24);
        const reserved = raw.readUInt32LE(base + 28);
        if (sectionId <= previousId) {
            throw new Error('MYCS4 sections are not sorted by id');
        }
        previousId = sectionId;
        if (sectionFlags !== 0 || reserved !== 0) {
            throw new Error('MYCS4 section flags or reserved bytes are not zero');
        }
        if (offset < previousEnd || offset % 8 !== 0) {
            throw new Error('MYCS4 section offset is invalid');
        }
        if (offset + length > fileLength) {
            throw new Error('MYCS4 section runs past the end of the file');
        }
        sections.set(sectionId, { offset, length, crc: sectionCrc });
        previousEnd = offset + length;
    }
    for (const sectionId of MYCS4_REQUIRED) {
        if (!sections.has(sectionId)) {
            throw new Error(`MYCS4 snapshot is missing required section ${sectionId}`);
        }
    }
    const section = (sectionId) => {
        const entry = sections.get(sectionId);
        const bytes = raw.subarray(entry.offset, entry.offset + entry.length);
        if (crc32(bytes) !== entry.crc) {
            throw new Error(`MYCS4 section ${sectionId} checksum mismatch`);
        }
        return bytes;
    };
    const manifest = JSON.parse(section(1).toString('utf8'));
    if (manifest.version !== 4) throw new Error('MYCS4 manifest version is not 4');
    if (manifest.content_hash !== mycs4ContentHash(manifest)) {
        throw new Error('MYCS4 manifest content hash mismatch');
    }
    if (manifest.codec !== undefined && manifest.codec !== null) {
        normalizeCodecId(manifest.codec);
    }
    if (manifest.codec_descriptor !== undefined) {
        validateCodecDescriptor(manifest);
    }
    for (const field of ['dim', 'count', 'code_nbytes']) {
        const value = manifest[field];
        const invalid =
            !Number.isInteger(value) ||
            (field === 'count' ? value < 0 : value <= 0);
        if (invalid) {
            throw new Error(`MYCS4 manifest ${field} is out of range`);
        }
    }
    const count = Number(manifest.count);
    const indexBytes = section(2);
    if (indexBytes.length !== (count + 1) * 16) {
        throw new Error('MYCS4 record index has the wrong length');
    }
    const keyBlob = section(3);
    const payloadBlob = section(4);
    if (readUInt64(indexBytes, 0) !== 0 || readUInt64(indexBytes, 8) !== 0) {
        throw new Error('MYCS4 record index must start at zero');
    }
    if (
        readUInt64(indexBytes, count * 16) !== keyBlob.length ||
        readUInt64(indexBytes, count * 16 + 8) !== payloadBlob.length
    ) {
        throw new Error('MYCS4 record index does not cover the blobs');
    }
    const keys = [];
    const payloads = [];
    for (let item = 0; item < count; item += 1) {
        const keyStart = readUInt64(indexBytes, item * 16);
        const payloadStart = readUInt64(indexBytes, item * 16 + 8);
        const keyEnd = readUInt64(indexBytes, (item + 1) * 16);
        const payloadEnd = readUInt64(indexBytes, (item + 1) * 16 + 8);
        if (keyStart > keyEnd || keyEnd > keyBlob.length) {
            throw new Error('MYCS4 key offsets are invalid');
        }
        if (payloadStart > payloadEnd || payloadEnd > payloadBlob.length) {
            throw new Error('MYCS4 payload offsets are invalid');
        }
        keys.push(keyBlob.subarray(keyStart, keyEnd).toString('utf8'));
        const payloadBytes = payloadBlob.subarray(payloadStart, payloadEnd);
        payloads.push(payloadBytes.length ? JSON.parse(payloadBytes.toString('utf8')) : null);
    }
    if (new Set(keys).size !== keys.length) {
        throw new Error('MYCS4 keys must be unique');
    }
    const codes = section(5);
    const codeNbytes = Number(manifest.code_nbytes);
    if (codes.length !== count * codeNbytes) {
        throw new Error('MYCS4 codes length does not match the manifest');
    }
    manifest.keys = keys;
    manifest.payloads = payloads;
    const payloadIndex = sections.has(256) ? section(256) : null;
    return { manifest, codes, sections, payloadIndex };
}

function readMycs4Record(raw, index) {
    const { manifest, sections } = parseMycs4(raw);
    const count = Number(manifest.count);
    if (!Number.isInteger(index)) {
        throw new Error('record index must be an integer');
    }
    if (index < 0 || index >= count) {
        throw new Error(`record index ${index} is outside 0..${count - 1}`);
    }
    const indexEntry = sections.get(2);
    const keyStart = readUInt64(raw, indexEntry.offset + index * 16);
    const payloadStart = readUInt64(raw, indexEntry.offset + index * 16 + 8);
    const keyEnd = readUInt64(raw, indexEntry.offset + (index + 1) * 16);
    const payloadEnd = readUInt64(raw, indexEntry.offset + (index + 1) * 16 + 8);
    const keyEntry = sections.get(3);
    const payloadEntry = sections.get(4);
    const codeEntry = sections.get(5);
    const key = raw
        .subarray(keyEntry.offset + keyStart, keyEntry.offset + keyEnd)
        .toString('utf8');
    const payloadBytes = raw.subarray(
        payloadEntry.offset + payloadStart,
        payloadEntry.offset + payloadEnd
    );
    const codeNbytes = Number(manifest.code_nbytes);
    const code = raw.subarray(
        codeEntry.offset + index * codeNbytes,
        codeEntry.offset + (index + 1) * codeNbytes
    );
    return {
        key,
        payload: payloadBytes.length ? JSON.parse(payloadBytes.toString('utf8')) : null,
        code
    };
}

function writeDurable(file, contents, durable) {
    const temporary = `${file}.tmp-${process.pid}-${Date.now()}`;
    try {
        if (durable) {
            const descriptor = fs.openSync(temporary, 'w');
            try {
                let written = 0;
                while (written < contents.length) {
                    const chunk = fs.writeSync(
                        descriptor,
                        contents,
                        written,
                        contents.length - written
                    );
                    if (chunk <= 0) throw new Error('snapshot write made no progress');
                    written += chunk;
                }
                fs.fsyncSync(descriptor);
            } finally {
                fs.closeSync(descriptor);
            }
        } else {
            fs.writeFileSync(temporary, contents);
        }
        fs.renameSync(temporary, file);
    } finally {
        if (fs.existsSync(temporary)) fs.unlinkSync(temporary);
    }
    if (durable) {
        try {
            const descriptor = fs.openSync(path.dirname(file), 'r');
            try {
                fs.fsyncSync(descriptor);
            } finally {
                fs.closeSync(descriptor);
            }
        } catch (error) {
            if (!['EINVAL', 'ENOTSUP', 'EISDIR', 'EPERM', 'EBADF'].includes(error.code)) throw error;
        }
    }
}

function fsyncDirectory(file) {
    try {
        const descriptor = fs.openSync(path.dirname(file), 'r');
        try {
            fs.fsyncSync(descriptor);
        } finally {
            fs.closeSync(descriptor);
        }
    } catch (error) {
        if (!['EINVAL', 'ENOTSUP', 'EISDIR', 'EPERM', 'EBADF'].includes(error.code)) throw error;
    }
}

function writeAll(descriptor, buffer) {
    let written = 0;
    while (written < buffer.length) {
        const chunk = fs.writeSync(descriptor, buffer, written, buffer.length - written);
        if (chunk <= 0) throw new Error('journal write made no progress');
        written += chunk;
    }
}

function appendDelta(file, items, durable) {
    const created = !fs.existsSync(file);
    const size = created ? 0 : fs.statSync(file).size;
    if (size > 0) {
        const header = Buffer.alloc(6);
        const headerFd = fs.openSync(file, 'r');
        try {
            fs.readSync(headerFd, header, 0, 6, 0);
        } finally {
            fs.closeSync(headerFd);
        }
        if (header.equals(DELTA_MAGIC_V1) || header.equals(DELTA_MAGIC_V2)) {
            throw new Error('legacy delta journal: run save() to compact before appending');
        }
        if (!header.equals(DELTA_MAGIC)) {
            throw new Error('not a mycelium delta journal');
        }
    }
    const descriptor = fs.openSync(file, 'a');
    try {
        if (size === 0) {
            writeAll(descriptor, DELTA_MAGIC);
        }
        for (const item of items) {
            const op = item.op || 1;
            if (op !== 1 && op !== 2) {
                throw new Error(`unknown delta operation: ${op}`);
            }
            const key = Buffer.from(item.id, 'utf8');
            const payload = op === 2
                ? Buffer.alloc(0)
                : Buffer.from(JSON.stringify(item.payload || {}), 'utf8');
            const vector = op === 2
                ? new Float32Array(0)
                : (item.vector instanceof Float32Array
                    ? item.vector
                    : Float32Array.from(item.vector));
            const header = Buffer.alloc(11);
            header.writeUInt8(op, 0);
            header.writeUInt16LE(key.length, 1);
            header.writeUInt32LE(payload.length, 3);
            header.writeUInt32LE(vector.length, 7);
            const body = Buffer.alloc(vector.length * 4);
            for (let index = 0; index < vector.length; index += 1) {
                body.writeFloatLE(vector[index], index * 4);
            }
            const record = Buffer.concat([header, key, payload, body]);
            const checksum = Buffer.alloc(4);
            checksum.writeUInt32LE(crc32(record), 0);
            writeAll(descriptor, record);
            writeAll(descriptor, checksum);
        }
        if (durable) fs.fsyncSync(descriptor);
    } finally {
        fs.closeSync(descriptor);
    }
    if (durable && created) fsyncDirectory(file);
}

function readDelta(file) {
    const raw = fs.readFileSync(file);
    if (raw.length === 0) {
        const empty = [];
        empty.version = 3;
        empty.bytes = 0;
        empty.deletes = 0;
        empty.duplicates = 0;
        empty.duplicate_records = 0;
        return empty;
    }
    let version;
    if (raw.length >= DELTA_MAGIC.length && raw.subarray(0, DELTA_MAGIC.length).equals(DELTA_MAGIC)) {
        version = 3;
    } else if (raw.length >= DELTA_MAGIC_V2.length && raw.subarray(0, DELTA_MAGIC_V2.length).equals(DELTA_MAGIC_V2)) {
        version = 2;
    } else if (raw.length >= DELTA_MAGIC_V1.length && raw.subarray(0, DELTA_MAGIC_V1.length).equals(DELTA_MAGIC_V1)) {
        version = 1;
    } else {
        throw new Error('not a mycelium delta journal');
    }
    const records = [];
    let offset = 6;
    while (offset < raw.length) {
        const recordStart = offset;
        let op = 1;
        let headerLength = 10;
        let keyLength;
        let payloadLength;
        let dim;
        if (version === 3) {
            if (offset + 11 > raw.length) {
                throw new Error('truncated mycelium delta journal');
            }
            op = raw.readUInt8(offset);
            if (op !== 1 && op !== 2) {
                throw new Error(`unknown delta operation: ${op}`);
            }
            keyLength = raw.readUInt16LE(offset + 1);
            payloadLength = raw.readUInt32LE(offset + 3);
            dim = raw.readUInt32LE(offset + 7);
            headerLength = 11;
        } else {
            if (offset + 10 > raw.length) {
                throw new Error('truncated mycelium delta journal');
            }
            keyLength = raw.readUInt16LE(offset);
            payloadLength = raw.readUInt32LE(offset + 2);
            dim = raw.readUInt32LE(offset + 6);
        }
        const recordEnd = offset + headerLength + keyLength + payloadLength + dim * 4;
        if (recordEnd > raw.length) {
            throw new Error('truncated mycelium delta journal');
        }
        if (version >= 2) {
            if (recordEnd + 4 > raw.length) {
                throw new Error('truncated mycelium delta journal');
            }
            const expected = raw.readUInt32LE(recordEnd);
            const actual = crc32(raw.subarray(recordStart, recordEnd));
            if (expected !== actual) {
                throw new Error('mycelium delta checksum mismatch');
            }
        }
        offset += headerLength;
        const id = raw.subarray(offset, offset + keyLength).toString('utf8');
        offset += keyLength;
        const payload = payloadLength
            ? JSON.parse(raw.subarray(offset, offset + payloadLength).toString('utf8'))
            : null;
        offset += payloadLength;
        let vector = null;
        if (dim > 0) {
            vector = new Float32Array(dim);
            for (let index = 0; index < dim; index += 1) {
                vector[index] = raw.readFloatLE(offset + index * 4);
            }
        }
        offset = recordEnd + (version >= 2 ? 4 : 0);
        records.push({ op, id, vector, payload });
    }
    records.version = version;
    records.bytes = raw.length;
    records.deletes = records.filter((record) => record.op === 2).length;
    const counts = new Map();
    for (const record of records) {
        counts.set(record.id, (counts.get(record.id) || 0) + 1);
    }
    const repeated = Array.from(counts.values()).filter((count) => count > 1);
    records.duplicates = repeated.length;
    records.duplicate_records = repeated.reduce(
        (total, count) => total + count - 1,
        0
    );
    return records;
}

const {
    CRC_TABLE,
    crc32,
    roundEven,
    nearestE8,
    readBits,
    writeBits,
    encodeE8,
    d4CodecFromManifest,
    e8BaseCodecFromManifest,
    e8CodecFromManifest
} = codecCore;

function validateVector(vector, dim) {
    if (!vector || vector.length !== dim) {
        throw new Error(`vector must be ${dim}D, got ${vector ? vector.length : 0}D`);
    }
    for (let index = 0; index < dim; index += 1) {
        if (!Number.isFinite(vector[index])) {
            throw new Error(`vector contains a non-finite value at ${index}`);
        }
    }
}

function encodeVector(vector, manifest) {
    validateVector(vector, manifest.dim);
    return Buffer.from(encodeE8(e8CodecFromManifest(manifest), vector));
}

function encodeE8BaseVector(vector, manifest) {
    validateVector(vector, manifest.dim);
    return Buffer.from(codecCore.encodeE8Base(e8BaseCodecFromManifest(manifest), vector));
}

const WRITABLE_CODECS = new Set(['packed-residual-e8', 'packed-e8']);

function writableCodec(codec) {
    return WRITABLE_CODECS.has(codec || 'packed-residual-e8');
}

function requireWritableCodec(codec) {
    if (!writableCodec(codec)) {
        throw new Error(
            `Node writes only packed-residual-e8 or packed-e8, not ${codec || 'unknown'}`
        );
    }
}

function encodeForManifest(vector, manifest) {
    if (manifest.codec === 'packed-e8') return encodeE8BaseVector(vector, manifest);
    return encodeVector(vector, manifest);
}

function decodeD4Into(code, out, offset, manifest) {
    return codecCore.decodeD4Into(d4CodecFromManifest(manifest), code, out, offset);
}

function decodeE8Into(code, out, offset, manifest) {
    return codecCore.decodeE8Into(e8CodecFromManifest(manifest), code, out, offset);
}

function decodeE8BaseInto(code, out, offset, manifest) {
    return codecCore.decodeE8BaseInto(e8BaseCodecFromManifest(manifest), code, out, offset);
}

function decodeInto(code, out, offset, manifest) {
    if (manifest.codec === 'packed-d4') {
        return decodeD4Into(code, out, offset, manifest);
    }
    if (manifest.codec === 'packed-e8') {
        return decodeE8BaseInto(code, out, offset, manifest);
    }
    if (manifest.codec && manifest.codec !== 'packed-residual-e8') {
        throw new Error(`unsupported mycelium codec: ${manifest.codec}`);
    }
    return decodeE8Into(code, out, offset, manifest);
}

class MyceliumSnapshot {
    constructor(buffer, manifest, codes, compressed = false, payloadIndex = null) {
        this.manifest = manifest;
        this.compressed = compressed;
        this.payload_index_bytes = payloadIndex;
        this.keys = [...manifest.keys];
        this.payloads = [...(manifest.payloads || [])];
        this.dim = manifest.dim;
        this.lane_visibility = normalizeLaneVisibility(manifest.lane_visibility);
        manifest.lane_visibility = this.lane_visibility;
        this.codec = manifest.codec || 'packed-residual-e8';
        this.delta_compact_records = 256;
        this.delta_compact_bytes = 1000000;
        this.delta_deletes = 0;
        this.delta_duplicates = 0;
        this.delta_duplicate_records = 0;
        this.delta_version = null;
        this.count = manifest.count;
        this.codeNbytes = manifest.code_nbytes;
        const expected = this.count * this.codeNbytes;
        if (codes.length !== expected) {
            throw new Error(
                `codes length ${codes.length} does not match ${this.count} x ${this.codeNbytes}`
            );
        }
        this.codes = Buffer.from(codes);
        this.manifest.keys = this.keys;
        this.manifest.payloads = this.payloads;
        const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
        this.matrix = new Float32Array(this.count * this.dim);
        for (let index = 0; index < this.count; index += 1) {
            decodeInto(
                codes.subarray(index * this.codeNbytes, (index + 1) * this.codeNbytes),
                this.matrix,
                index * this.dim,
                manifest
            );
        }
        this.norms = new Float32Array(this.count);
        for (let index = 0; index < this.count; index += 1) {
            let norm = 0;
            const base = index * this.dim;
            for (let coord = 0; coord < this.dim; coord += 1) {
                const value = this.matrix[base + coord];
                norm += value * value;
            }
            this.norms[index] = Math.sqrt(norm);
        }
        this.records = this.keys.map((id, index) => {
            const payload = this.payloads[index] || {};
            return {
                id,
                text: payload.text || '',
                metadata: payload.metadata || {}
            };
        });
        this.load_ms = Number(
            ((typeof performance !== 'undefined' ? performance.now() : Date.now()) - start).toFixed(1)
        );
    }

    static create(dim, records = []) {
        if (!Number.isInteger(dim) || dim < 8 || dim % 8 !== 0) {
            throw new Error(`dim must be a positive multiple of 8, got ${dim}`);
        }
        if (!Array.isArray(records)) throw new Error('records must be an array');
        const blocks = dim / 8;
        const baseBits = 6;
        const residualBits = 5;
        const baseNbytes = Math.ceil((dim * baseBits + blocks) / 8);
        const residualNbytes = Math.ceil((dim * residualBits) / 8);
        const codeNbytes = baseNbytes + residualNbytes + 4;
        const center = new Float64Array(dim);
        const scale = new Float64Array(blocks).fill(1);
        if (records.length > 0) {
            for (const record of records) {
                if (!record || !record.vector || record.vector.length !== dim) {
                    throw new Error(`every record needs a ${dim}D vector`);
                }
                for (let index = 0; index < dim; index += 1) {
                    if (!Number.isFinite(record.vector[index])) {
                        throw new Error(`vector contains a non-finite value at ${index}`);
                    }
                    center[index] += record.vector[index];
                }
            }
            for (let index = 0; index < dim; index += 1) center[index] /= records.length;
            const maxAbs = new Float64Array(blocks);
            for (const record of records) {
                for (let index = 0; index < dim; index += 1) {
                    maxAbs[Math.floor(index / 8)] = Math.max(
                        maxAbs[Math.floor(index / 8)],
                        Math.abs(record.vector[index] - center[index])
                    );
                }
            }
            for (let block = 0; block < blocks; block += 1) {
                scale[block] =
                    maxAbs[block] > 0
                        ? maxAbs[block] / ((1 << (baseBits - 1)) - 1)
                        : 1;
            }
        }
        const manifest = {
            format: 'mycelium-snapshot',
            version: 2,
            created: new Date().toISOString(),
            dim,
            count: records.length,
            metric: 'l2',
            codec: 'packed-residual-e8',
            lane_visibility: 'public',
            keys: records.map((record) => record.key),
            payloads: records.map((record) => record.payload === undefined ? {} : record.payload),
            base_bits: baseBits,
            residual_bits: residualBits,
            base_nbytes: baseNbytes,
            residual_nbytes: residualNbytes,
            code_nbytes: codeNbytes,
            base_offset: 1 << (baseBits - 1),
            residual_offset: 1 << (residualBits - 1),
            base_mask: (1 << baseBits) - 1,
            residual_mask: (1 << residualBits) - 1,
            base_center: Array.from(center),
            base_scale: Array.from(scale)
        };
        const codes = Buffer.alloc(records.length * codeNbytes);
        records.forEach((record, index) => {
            encodeVector(record.vector, manifest).copy(codes, index * codeNbytes);
        });
        return new MyceliumSnapshot(Buffer.alloc(0), manifest, codes);
    }

    static async load(file) {
        const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
        const raw = fs.readFileSync(file);
        if (raw.length >= MAGIC4.length && raw.subarray(0, MAGIC4.length).equals(MAGIC4)) {
            const parsed = parseMycs4(raw);
            const snapshot = new MyceliumSnapshot(
                raw,
                parsed.manifest,
                parsed.codes,
                false,
                parsed.payloadIndex
            );
            snapshot.format = 'MYCS4';
            snapshot.checksum = 'crc32+sha256';
            return MyceliumSnapshot._finishLoad(snapshot, file, start);
        }
        let magic;
        let compressed = false;
        let checksum = false;
        if (raw.subarray(0, MAGIC.length).equals(MAGIC)) {
            magic = MAGIC;
            compressed = true;
            checksum = true;
        } else if (raw.subarray(0, MAGIC_V2.length).equals(MAGIC_V2)) {
            magic = MAGIC_V2;
            compressed = true;
        } else if (raw.subarray(0, MAGIC_V1.length).equals(MAGIC_V1)) {
            magic = MAGIC_V1;
        } else {
            throw new Error('not a mycelium portable snapshot');
        }
        let offset = magic.length;
        const manifestLength = readUInt32(raw, offset);
        offset += 4;
        if (offset + manifestLength > raw.length) {
            throw new Error('truncated mycelium portable snapshot');
        }
        const manifestBytes = raw.subarray(offset, offset + manifestLength);
        offset += manifestLength;
        const manifest = JSON.parse(
            (compressed ? zlib.inflateSync(manifestBytes) : manifestBytes).toString('utf8')
        );
        const codesLength = readUInt32(raw, offset);
        offset += 4;
        const codesEnd = offset + codesLength;
        if (codesEnd > raw.length) {
            throw new Error('truncated mycelium portable snapshot');
        }
        if (checksum) {
            if (codesEnd + 32 > raw.length) {
                throw new Error('truncated mycelium portable snapshot');
            }
            if (raw.length !== codesEnd + 32) {
                throw new Error('trailing bytes in mycelium portable snapshot');
            }
            const actual = raw.subarray(codesEnd, codesEnd + 32);
            const expected = crypto
                .createHash('sha256')
                .update(raw.subarray(magic.length, codesEnd))
                .digest();
            if (!crypto.timingSafeEqual(actual, expected)) {
                throw new Error('mycelium portable snapshot checksum mismatch');
            }
        } else if (raw.length !== codesEnd) {
            throw new Error('trailing bytes in mycelium portable snapshot');
        }
        const codes = raw.subarray(offset, codesEnd);
        const snapshot = new MyceliumSnapshot(raw, manifest, codes, compressed);
        snapshot.format = 'MYCS3';
        snapshot.checksum = checksum ? 'sha256' : null;
        return MyceliumSnapshot._finishLoad(snapshot, file, start);
    }

    static _finishLoad(snapshot, file, start) {
        snapshot.delta_path = `${file}.delta`;
        snapshot.delta_records = 0;
        snapshot.delta_deletes = 0;
        snapshot.delta_duplicates = 0;
        snapshot.delta_duplicate_records = 0;
        snapshot.delta_version = null;
        snapshot._captureBase();
        if (fs.existsSync(snapshot.delta_path)) {
            const records = readDelta(snapshot.delta_path);
            snapshot._applyDelta(records);
            snapshot.delta_records = records.length;
            snapshot.delta_deletes = records.deletes;
            snapshot.delta_duplicates = records.duplicates;
            snapshot.delta_duplicate_records = records.duplicate_records;
            snapshot.delta_version = records.version;
            snapshot.payload_index_bytes = null;
        }
        snapshot.load_ms = Number(
            ((typeof performance !== 'undefined' ? performance.now() : Date.now()) - start).toFixed(1)
        );
        return snapshot;
    }

    _captureBase() {
        this._baseKeys = this.keys.slice();
        this._baseCodes = Buffer.from(this.codes);
        this._baseMatrix = new Float32Array(this.matrix);
        this._baseNorms = new Float32Array(this.norms);
        this._basePayloads = this.payloads.slice();
    }

    _installState(state, order) {
        this.payload_index_bytes = null;
        const nextCount = order.length;
        const nextCodes = Buffer.alloc(nextCount * this.codeNbytes);
        const nextMatrix = new Float32Array(nextCount * this.dim);
        const nextNorms = new Float32Array(nextCount);
        const nextPayloads = [];
        for (let index = 0; index < nextCount; index += 1) {
            const entry = state.get(order[index]);
            entry.code.copy(nextCodes, index * this.codeNbytes);
            nextMatrix.set(entry.vector, index * this.dim);
            nextNorms[index] = entry.norm;
            nextPayloads.push(entry.payload);
        }

        this.codes = nextCodes;
        this.matrix = nextMatrix;
        this.norms = nextNorms;
        this.keys = order;
        this.payloads = nextPayloads;
        this.count = nextCount;
        this.manifest.count = nextCount;
        this.manifest.keys = order;
        this.manifest.payloads = nextPayloads;
        this.records = order.map((id, index) => {
            const payload = nextPayloads[index] || {};
            return {
                id,
                text: payload.text || '',
                metadata: payload.metadata || {}
            };
        });
    }

    _replay(state, order, records) {
        for (const record of records) {
            if (record.op === 2) {
                if (state.has(record.id)) {
                    state.delete(record.id);
                    const at = order.indexOf(record.id);
                    if (at >= 0) order.splice(at, 1);
                }
                continue;
            }
            const code = encodeForManifest(record.vector, this.manifest);
            const vector = new Float32Array(this.dim);
            decodeInto(code, vector, 0, this.manifest);
            let norm = 0;
            for (let coord = 0; coord < this.dim; coord += 1) {
                norm += vector[coord] * vector[coord];
            }
            if (!state.has(record.id)) order.push(record.id);
            state.set(record.id, {
                code,
                vector,
                norm: Math.sqrt(norm),
                payload: record.payload || {}
            });
        }
    }

    _applyDelta(records) {
        requireWritableCodec(this.codec);
        const baseKeys = this._baseKeys || this.keys;
        const baseCodes = this._baseCodes || this.codes;
        const baseMatrix = this._baseMatrix || this.matrix;
        const baseNorms = this._baseNorms || this.norms;
        const basePayloads = this._basePayloads || this.payloads;
        const state = new Map();
        const order = [];
        for (let index = 0; index < baseKeys.length; index += 1) {
            const codeStart = index * this.codeNbytes;
            const vectorStart = index * this.dim;
            state.set(baseKeys[index], {
                code: baseCodes.subarray(codeStart, codeStart + this.codeNbytes),
                vector: baseMatrix.subarray(vectorStart, vectorStart + this.dim),
                norm: baseNorms[index],
                payload: basePayloads[index] || {}
            });
            order.push(baseKeys[index]);
        }
        this._replay(state, order, records);
        this._installState(state, order);
        this.dirty = false;
    }

    _applyRecords(records) {
        requireWritableCodec(this.codec);
        const state = new Map();
        const order = [];
        for (let index = 0; index < this.count; index += 1) {
            const codeStart = index * this.codeNbytes;
            const vectorStart = index * this.dim;
            state.set(this.keys[index], {
                code: this.codes.subarray(codeStart, codeStart + this.codeNbytes),
                vector: this.matrix.subarray(vectorStart, vectorStart + this.dim),
                norm: this.norms[index],
                payload: this.payloads[index] || {}
            });
            order.push(this.keys[index]);
        }
        this._replay(state, order, records);
        this._installState(state, order);
    }

    record(index) {
        return this.records[index] || null;
    }

    add(vector, record = {}) {
        return this.addMany([{ ...record, vector }])[0];
    }

    addMany(items) {
        if (!Array.isArray(items)) {
            throw new Error('snapshot.addMany needs an array');
        }
        requireWritableCodec(this.codec);
        if (items.length === 0) return [];
        const prepared = items.map((item) => {
            const id = item.id;
            if (typeof id !== 'string' || !id) {
                throw new Error('snapshot.addMany needs a string id for every item');
            }
            const values = item.vector instanceof Float32Array
                ? item.vector
                : Float32Array.from(item.vector);
            return {
                id,
                code: encodeForManifest(values, this.manifest),
                payload: item.payload || {
                    text: item.text || '',
                    metadata: item.metadata || {}
                }
            };
        });

        const startIndex = this.count;
        const count = prepared.length;
        const nextCodes = Buffer.alloc(this.codes.length + count * this.codeNbytes);
        this.codes.copy(nextCodes);
        const nextMatrix = new Float32Array((this.count + count) * this.dim);
        nextMatrix.set(this.matrix);
        const nextNorms = new Float32Array(this.count + count);
        nextNorms.set(this.norms);

        for (let offset = 0; offset < count; offset += 1) {
            const index = startIndex + offset;
            const { id, code, payload } = prepared[offset];
            code.copy(nextCodes, this.codes.length + offset * this.codeNbytes);
            decodeInto(code, nextMatrix, index * this.dim, this.manifest);
            let norm = 0;
            const base = index * this.dim;
            for (let coord = 0; coord < this.dim; coord += 1) {
                const value = nextMatrix[base + coord];
                norm += value * value;
            }
            nextNorms[index] = Math.sqrt(norm);
            this.keys.push(id);
            this.payloads.push(payload);
            this.records.push({
                id,
                text: payload.text || '',
                metadata: payload.metadata || {}
            });
        }

        this.codes = nextCodes;
        this.matrix = nextMatrix;
        this.norms = nextNorms;
        this.count += count;
        this.manifest.count = this.count;
        this.manifest.keys = this.keys;
        this.manifest.payloads = this.payloads;
        this.dirty = true;
        return prepared.map((item, offset) => ({
            id: item.id,
            index: startIndex + offset,
            code_nbytes: item.code.length
        }));
    }

    setPayloadAt(index, payload) {
        if (!Number.isInteger(index) || index < 0 || index >= this.count) {
            throw new Error(`payload index out of range: ${index}`);
        }
        this.payloads[index] = payload;
        const value = payload || {};
        this.records[index] = {
            id: this.keys[index],
            text: value.text || '',
            metadata: value.metadata || {}
        };
        this.manifest.payloads = this.payloads;
        this.dirty = true;
    }

    delete(id) {
        return this.deleteMany([id])[0] || null;
    }

    deleteMany(ids) {
        if (!Array.isArray(ids)) {
            throw new Error('snapshot.deleteMany needs an array');
        }
        const wanted = new Set(ids);
        const keep = [];
        const removed = [];
        for (let index = 0; index < this.count; index += 1) {
            if (wanted.has(this.keys[index])) {
                removed.push({ id: this.keys[index], index });
            } else {
                keep.push(index);
            }
        }
        if (removed.length === 0) return [];

        const nextCount = keep.length;
        const nextCodes = Buffer.alloc(nextCount * this.codeNbytes);
        const nextMatrix = new Float32Array(nextCount * this.dim);
        const nextNorms = new Float32Array(nextCount);
        const nextKeys = [];
        const nextPayloads = [];
        const nextRecords = [];
        for (let nextIndex = 0; nextIndex < nextCount; nextIndex += 1) {
            const oldIndex = keep[nextIndex];
            const codeStart = oldIndex * this.codeNbytes;
            this.codes.copy(
                nextCodes,
                nextIndex * this.codeNbytes,
                codeStart,
                codeStart + this.codeNbytes
            );
            nextMatrix.set(
                this.matrix.subarray(oldIndex * this.dim, (oldIndex + 1) * this.dim),
                nextIndex * this.dim
            );
            nextNorms[nextIndex] = this.norms[oldIndex];
            nextKeys.push(this.keys[oldIndex]);
            nextPayloads.push(this.payloads[oldIndex]);
            nextRecords.push(this.records[oldIndex]);
        }

        this.codes = nextCodes;
        this.matrix = nextMatrix;
        this.norms = nextNorms;
        this.keys = nextKeys;
        this.payloads = nextPayloads;
        this.records = nextRecords;
        this.count = nextCount;
        this.manifest.count = this.count;
        this.manifest.keys = this.keys;
        this.manifest.payloads = this.payloads;
        this.dirty = true;
        return removed;
    }

    append(file, items, options = {}) {
        if (!Array.isArray(items)) {
            throw new Error('snapshot.append needs an array');
        }
        if (items.length === 0) return { count: this.count, appended: 0 };
        if (!fs.existsSync(file)) {
            throw new Error('snapshot.append needs an existing base snapshot');
        }
        requireWritableCodec(this.codec);
        const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
        const normalized = items.map((item) => {
            if (typeof item.id !== 'string' || !item.id) {
                throw new Error('snapshot.append needs a string id for every item');
            }
            return {
                op: 1,
                id: item.id,
                vector: item.vector instanceof Float32Array
                    ? item.vector
                    : Float32Array.from(item.vector),
                payload: item.payload || {
                    text: item.text || '',
                    metadata: item.metadata || {}
                }
            };
        });
        const deltaPath = `${file}.delta`;
        appendDelta(deltaPath, normalized, options.fsync !== false);
        this._applyRecords(normalized);
        const records = readDelta(deltaPath);
        this.delta_path = deltaPath;
        this.delta_records = records.length;
        this.delta_deletes = records.deletes;
        this.delta_duplicates = records.duplicates;
        this.delta_duplicate_records = records.duplicate_records;
        this.delta_version = records.version;
        const deltaBytes = records.bytes;
        const result = {
            path: file,
            delta_path: deltaPath,
            mode: 'delta',
            appended: normalized.length,
            delta_records: this.delta_records,
            delta_deletes: this.delta_deletes,
            delta_duplicates: this.delta_duplicates,
            delta_duplicate_records: this.delta_duplicate_records,
            delta_version: this.delta_version,
            delta_mb: Number((deltaBytes / 1e6).toFixed(3)),
            count: this.count,
            append_ms: Number(
                ((typeof performance !== 'undefined' ? performance.now() : Date.now()) - start).toFixed(1)
            )
        };
        return this._compactIfNeeded(file, options, result, deltaBytes);
    }

    deleteBulk(file, ids, options = {}) {
        if (!Array.isArray(ids)) {
            throw new Error('snapshot.deleteBulk needs an array of ids');
        }
        if (ids.length === 0) return { count: this.count, tombstoned: 0 };
        if (!fs.existsSync(file)) {
            throw new Error('snapshot.deleteBulk needs an existing base snapshot');
        }
        requireWritableCodec(this.codec);
        const normalized = ids.map((id) => {
            if (typeof id !== 'string' || !id) {
                throw new Error('snapshot.deleteBulk needs a string id for every item');
            }
            return { op: 2, id };
        });
        const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
        const beforeCount = this.count;
        const deltaPath = `${file}.delta`;
        appendDelta(deltaPath, normalized, options.fsync !== false);
        this._applyRecords(normalized);
        const records = readDelta(deltaPath);
        this.delta_path = deltaPath;
        this.delta_records = records.length;
        this.delta_deletes = records.deletes;
        this.delta_duplicates = records.duplicates;
        this.delta_duplicate_records = records.duplicate_records;
        this.delta_version = records.version;
        const deltaBytes = records.bytes;
        const result = {
            path: file,
            delta_path: deltaPath,
            mode: 'delta',
            tombstoned: normalized.length,
            removed: beforeCount - this.count,
            delta_records: this.delta_records,
            delta_deletes: this.delta_deletes,
            delta_duplicates: this.delta_duplicates,
            delta_duplicate_records: this.delta_duplicate_records,
            delta_version: this.delta_version,
            delta_mb: Number((deltaBytes / 1e6).toFixed(3)),
            count: this.count,
            delete_ms: Number(
                ((typeof performance !== 'undefined' ? performance.now() : Date.now()) - start).toFixed(1)
            )
        };
        return this._compactIfNeeded(file, options, result, deltaBytes);
    }

    _compactIfNeeded(file, options, result, deltaBytes) {
        const compactRecords = options.compact_records ?? this.delta_compact_records;
        const compactBytes = options.compact_bytes ?? this.delta_compact_bytes;
        if (
            options.auto_compact !== false &&
            ((compactRecords > 0 && this.delta_records >= compactRecords) ||
                (compactBytes > 0 && deltaBytes >= compactBytes))
        ) {
            const recordsBefore = this.delta_records;
            const full = this.save(file);
            return {
                ...result,
                mode: 'compacted',
                compacted: true,
                delta_records_before: recordsBefore,
                delta_removed: full.delta_removed,
                save_ms: full.save_ms,
                file_mb: full.file_mb
            };
        }
        return result;
    }

    save(file, options = {}) {
        if (!file) throw new Error('snapshot.save needs a file path');
        requireWritableCodec(this.codec);
        const durable = options.fsync !== false;
        const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
        const manifest = {
            ...this.manifest,
            count: this.count,
            keys: this.keys,
            payloads: this.payloads,
            updated: new Date().toISOString()
        };
        const raw = Buffer.from(JSON.stringify(manifest), 'utf8');
        const compressed = zlib.deflateSync(raw, { level: 9 });
        const header = Buffer.alloc(MAGIC.length + 4);
        MAGIC.copy(header);
        header.writeUInt32LE(compressed.length, MAGIC.length);
        const length = Buffer.alloc(4);
        length.writeUInt32LE(this.codes.length, 0);
        const digest = crypto
            .createHash('sha256')
            .update(header.subarray(MAGIC.length))
            .update(compressed)
            .update(length)
            .update(this.codes)
            .digest();
        const contents = Buffer.concat([header, compressed, length, this.codes, digest]);
        writeDurable(file, contents, durable);
        const deltaPath = `${file}.delta`;
        let deltaRemoved = false;
        if (fs.existsSync(deltaPath)) {
            fs.unlinkSync(deltaPath);
            deltaRemoved = true;
            if (durable) fsyncDirectory(file);
        }
        this.delta_path = deltaPath;
        this.delta_records = 0;
        this.delta_deletes = 0;
        this.delta_duplicates = 0;
        this.delta_duplicate_records = 0;
        this.delta_version = null;
        this.manifest = manifest;
        this.compressed = true;
        this.dirty = false;
        this._captureBase();
        return {
            path: file,
            format: 'MYCS3',
            checksum: 'sha256',
            durable,
            mode: 'full',
            delta_removed: deltaRemoved,
            count: this.count,
            dim: this.dim,
            file_mb: Number((contents.length / 1e6).toFixed(3)),
            manifest_mb: Number((compressed.length / 1e6).toFixed(3)),
            codes_mb: Number((this.codes.length / 1e6).toFixed(3)),
            save_ms: Number(
                ((typeof performance !== 'undefined' ? performance.now() : Date.now()) - start).toFixed(1)
            )
        };
    }

    search(vector, topK = 5, indices = null) {
        const limit = Math.max(0, Math.min(Math.floor(Number(topK) || 5), this.count));
        if (limit === 0) return [];
        const rows = indices === null ? null : Array.from(indices);
        if (rows !== null && rows.length === 0) return [];
        if (!vector || vector.length !== this.dim) {
            throw new Error(
                `query must be ${this.dim}D, got ${vector ? vector.length : 0}D`
            );
        }
        const query = vector instanceof Float32Array ? vector : Float32Array.from(vector);
        let queryNorm = 0;
        for (let coord = 0; coord < this.dim; coord += 1) {
            queryNorm += query[coord] * query[coord];
        }
        queryNorm = Math.sqrt(queryNorm);

        const best = [];
        const rowCount = rows === null ? this.count : rows.length;
        for (let position = 0; position < rowCount; position += 1) {
            const index = rows === null ? position : rows[position];
            if (!Number.isInteger(index) || index < 0 || index >= this.count) {
                throw new Error(`search row is out of range: ${index}`);
            }
            const base = index * this.dim;
            let distance = 0;
            for (let coord = 0; coord < this.dim; coord += 1) {
                const diff = query[coord] - this.matrix[base + coord];
                distance += diff * diff;
            }
            if (best.length < limit || distance < best[best.length - 1].distance) {
                let position = best.length;
                while (position > 0 && best[position - 1].distance > distance) {
                    position -= 1;
                }
                best.splice(position, 0, { index, distance });
                if (best.length > limit) best.pop();
            }
        }

        return best.map(({ index, distance }) => {
            const base = index * this.dim;
            let dot = 0;
            for (let coord = 0; coord < this.dim; coord += 1) {
                dot += query[coord] * this.matrix[base + coord];
            }
            const denominator = queryNorm * this.norms[index];
            const record = this.records[index];
            return {
                id: record.id,
                text: record.text,
                metadata: record.metadata,
                score: denominator ? Number((dot / denominator).toFixed(6)) : 0,
                distance: Number(distance.toFixed(6)),
                index
            };
        });
    }
}

module.exports = {
    MAGIC,
    MAGIC_V2,
    MAGIC_V1,
    MAGIC4,
    canonicalJson,
    canonicalNumber,
    mycs4ContentHash,
    normalizeCodecId,
    validateCodecDescriptor,
    parseMycs4,
    readMycs4Record,
    MyceliumSnapshot,
    CRC_TABLE,
    DELTA_MAGIC,
    DELTA_MAGIC_V1,
    DELTA_MAGIC_V2,
    appendDelta,
    crc32,
    decodeD4Into,
    decodeE8BaseInto,
    decodeE8Into,
    decodeInto,
    encodeVector,
    encodeE8BaseVector,
    LANE_VISIBILITIES,
    normalizeLaneVisibility,
    readDelta,
    nearestE8,
    roundEven,
    readBits,
    writeBits,
    writableCodec
};
