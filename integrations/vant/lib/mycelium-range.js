/**
 * Bounded-range MYCS4 reader for browsers and Node.
 *
 * `RemoteMycs4` fetches the header, directory, manifest, and only the record
 * ranges it needs. It accepts a URL or any source with `size()` and `read()`.
 * The source fails closed when a server ignores Range or the object changes.
 */

const {
    MAGIC4,
    crc32,
    mycs4ContentHash,
    normalizeCodecId,
    validateCodecDescriptor
} = require('./mycelium-snapshot');

const HEADER_SIZE = 64;
const ENTRY_SIZE = 32;
const REQUIRED = [1, 2, 3, 4, 5];
const CONTENT_RANGE = /^bytes\s+(\d+)-(\d+)\/(\d+|\*)$/;

function readUInt32LE(bytes, offset) {
    if (offset + 4 > bytes.length) throw new Error('truncated MYCS4 range');
    return new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(
        offset,
        true
    );
}

function readUInt64LE(bytes, offset) {
    if (offset + 8 > bytes.length) throw new Error('truncated MYCS4 range');
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    if (typeof view.getBigUint64 === 'function') {
        const value = view.getBigUint64(offset, true);
        if (value > BigInt(Number.MAX_SAFE_INTEGER)) {
            throw new Error('MYCS4 offset is too large');
        }
        return Number(value);
    }
    const low = view.getUint32(offset, true);
    const high = view.getUint32(offset + 4, true);
    return low + high * 2 ** 32;
}

class HttpRangeSource {
    constructor(url, options = {}) {
        if (!url) throw new Error('url is required');
        this.url = url;
        this.headers = { 'Accept-Encoding': 'identity', ...(options.headers || {}) };
        this.fetchImpl = options.fetchImpl || globalThis.fetch;
        if (typeof this.fetchImpl !== 'function') {
            throw new Error('fetch is not available; pass fetchImpl');
        }
        this._size = null;
        this._etag = null;
        this.requests = 0;
        this.bytesRead = 0;
        this.ranges = [];
    }

    async size() {
        if (this._size !== null) return this._size;
        const response = await this.fetchImpl(this.url, {
            method: 'HEAD',
            headers: this.headers
        });
        if (response.ok) {
            const length = response.headers.get('content-length');
            const etag = response.headers.get('etag');
            if (length !== null) {
                this._size = Number(length);
                this._etag = etag;
                return this._size;
            }
        } else if (![405, 501].includes(response.status)) {
            throw new Error(`HEAD failed with status ${response.status}`);
        }
        const probe = await this._open('GET', { Range: 'bytes=0-0' });
        const contentRange = probe.headers.get('content-range');
        this._etag = probe.headers.get('etag');
        await probe.arrayBuffer();
        const match = CONTENT_RANGE.exec(contentRange || '');
        if (!match || match[3] === '*') {
            throw new Error('HTTP server did not report the object size');
        }
        this._size = Number(match[3]);
        return this._size;
    }

    async read(offset, length) {
        if (offset < 0 || length < 0) throw new Error('range must not be negative');
        if (length === 0) return new Uint8Array(0);
        const size = await this.size();
        if (offset + length > size) throw new Error('range is outside the snapshot');
        const headers = { Range: `bytes=${offset}-${offset + length - 1}` };
        if (this._etag) headers['If-Match'] = this._etag;
        const response = await this._open('GET', headers);
        const body = new Uint8Array(await response.arrayBuffer());
        const status = response.status;
        const contentRange = response.headers.get('content-range');
        const etag = response.headers.get('etag');
        if (status === 206) {
            const match = CONTENT_RANGE.exec(contentRange || '');
            if (!match) throw new Error('206 response has no valid Content-Range');
            if (match[3] !== '*' && Number(match[3]) !== size) {
                throw new Error('HTTP object size changed while reading');
            }
            if (Number(match[1]) !== offset || Number(match[2]) !== offset + length - 1) {
                throw new Error('HTTP server returned the wrong byte range');
            }
        } else if (!(status === 200 && offset === 0 && length === size)) {
            throw new Error(`HTTP server ignored the Range request (status ${status})`);
        }
        if (body.length !== length) throw new Error('HTTP server returned a short range');
        if (this._etag && etag && etag !== this._etag) {
            throw new Error('HTTP object ETag changed while reading');
        }
        if (!this._etag && etag) this._etag = etag;
        this.requests += 1;
        this.bytesRead += body.length;
        this.ranges.push([offset, length]);
        return body;
    }

    stats() {
        return {
            requests: this.requests,
            bytesRead: this.bytesRead,
            ranges: this.ranges.map(([offset, length]) => ({ offset, length }))
        };
    }

    async _open(method, headers) {
        const response = await this.fetchImpl(this.url, {
            method,
            headers: { ...this.headers, ...headers }
        });
        if (response.status === 416) {
            throw new Error('requested range is not satisfiable');
        }
        return response;
    }
}

function parseHeader(bytes, fileSize) {
    if (bytes.length < HEADER_SIZE) throw new Error('truncated MYCS4 header');
    for (let index = 0; index < MAGIC4.length; index += 1) {
        if (bytes[index] !== MAGIC4[index]) throw new Error('not a MYCS4 snapshot');
    }
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const version = view.getUint16(6, true);
    const flags = view.getUint16(8, true);
    const headerSize = view.getUint16(10, true);
    if (version !== 1) throw new Error(`unsupported MYCS4 header version: ${version}`);
    if (flags !== 0) throw new Error(`unsupported MYCS4 flags: ${flags}`);
    if (headerSize !== HEADER_SIZE) {
        throw new Error(`unsupported MYCS4 header size: ${headerSize}`);
    }
    const sectionCount = view.getUint32(12, true);
    const fileLength = readUInt64LE(bytes, 16);
    const directoryOffset = readUInt64LE(bytes, 24);
    const directoryLength = view.getUint32(32, true);
    const headerCrc = view.getUint32(36, true);
    if (crc32(bytes.subarray(0, 36)) !== headerCrc) {
        throw new Error('MYCS4 header checksum mismatch');
    }
    for (let index = 40; index < HEADER_SIZE; index += 1) {
        if (bytes[index] !== 0) {
            throw new Error('MYCS4 header reserved bytes are not zero');
        }
    }
    if (fileLength !== fileSize) {
        throw new Error('MYCS4 file length does not match the file');
    }
    if (directoryOffset !== HEADER_SIZE) {
        throw new Error('MYCS4 directory must follow the header');
    }
    if (directoryLength !== sectionCount * ENTRY_SIZE) {
        throw new Error('MYCS4 directory length does not match section count');
    }
    return {
        sectionCount,
        fileLength,
        directoryOffset,
        directoryLength
    };
}

function parseDirectory(bytes, header) {
    const sections = new Map();
    let previousId = -1;
    let previousEnd = HEADER_SIZE + header.directoryLength;
    for (let index = 0; index < header.sectionCount; index += 1) {
        const base = index * ENTRY_SIZE;
        const sectionId = readUInt32LE(bytes, base);
        const sectionFlags = readUInt32LE(bytes, base + 4);
        const offset = readUInt64LE(bytes, base + 8);
        const length = readUInt64LE(bytes, base + 16);
        const crc = readUInt32LE(bytes, base + 24);
        const reserved = readUInt32LE(bytes, base + 28);
        if (sectionId <= previousId) throw new Error('MYCS4 sections are not sorted');
        previousId = sectionId;
        if (sectionFlags !== 0 || reserved !== 0) {
            throw new Error('MYCS4 section flags or reserved bytes are not zero');
        }
        if (offset < previousEnd || offset % 8 !== 0) {
            throw new Error('MYCS4 section offset is invalid');
        }
        if (offset + length > header.fileLength) {
            throw new Error('MYCS4 section runs past the end of the file');
        }
        sections.set(sectionId, { offset, length, crc });
        previousEnd = offset + length;
    }
    for (const sectionId of REQUIRED) {
        if (!sections.has(sectionId)) {
            throw new Error(`MYCS4 snapshot is missing required section ${sectionId}`);
        }
    }
    return sections;
}

class RemoteMycs4 {
    constructor(source) {
        this.source = source;
        this.header = null;
        this.sections = null;
        this.manifest = null;
        this.count = 0;
        this.dim = 0;
        this.codeNbytes = 0;
    }

    static async open(url, options = {}) {
        const source = url && typeof url.read === 'function'
            ? url
            : new HttpRangeSource(url, options);
        const snapshot = new RemoteMycs4(source);
        await snapshot._load();
        return snapshot;
    }

    async _load() {
        const size = await this.source.size();
        this.header = parseHeader(await this.source.read(0, HEADER_SIZE), size);
        const directory = await this.source.read(
            this.header.directoryOffset,
            this.header.directoryLength
        );
        this.sections = parseDirectory(directory, this.header);
        const manifestBytes = await this._section(1);
        this.manifest = JSON.parse(new TextDecoder().decode(manifestBytes));
        if (this.manifest.version !== 4) throw new Error('MYCS4 manifest version is not 4');
        if (this.manifest.content_hash !== mycs4ContentHash(this.manifest)) {
            throw new Error('MYCS4 manifest content hash mismatch');
        }
        if (this.manifest.codec !== undefined && this.manifest.codec !== null) {
            normalizeCodecId(this.manifest.codec);
        }
        if (this.manifest.codec_descriptor !== undefined) {
            validateCodecDescriptor(this.manifest);
        }
        this.count = Number(this.manifest.count);
        this.dim = Number(this.manifest.dim);
        this.codeNbytes = Number(this.manifest.code_nbytes);
    }

    async _section(sectionId, verify = true) {
        const entry = this.sections.get(sectionId);
        const bytes = await this.source.read(entry.offset, entry.length);
        if (verify && crc32(bytes) !== entry.crc) {
            throw new Error(`MYCS4 section ${sectionId} checksum mismatch`);
        }
        return bytes;
    }

    async record(index, options = {}) {
        if (!Number.isInteger(index) || index < 0 || index >= this.count) {
            throw new Error(`record index ${index} is outside 0..${this.count - 1}`);
        }
        const indexEntry = this.sections.get(2);
        const entryBytes = await this.source.read(indexEntry.offset + index * 16, 32);
        const keyStart = readUInt64LE(entryBytes, 0);
        const payloadStart = readUInt64LE(entryBytes, 8);
        const keyEnd = readUInt64LE(entryBytes, 16);
        const payloadEnd = readUInt64LE(entryBytes, 24);
        const keyEntry = this.sections.get(3);
        const payloadEntry = this.sections.get(4);
        const codeEntry = this.sections.get(5);
        if (
            keyStart > keyEnd ||
            payloadStart > payloadEnd ||
            keyEnd > keyEntry.length ||
            payloadEnd > payloadEntry.length
        ) {
            throw new Error('MYCS4 record offsets are outside the blobs');
        }
        const key = new TextDecoder().decode(
            await this.source.read(keyEntry.offset + keyStart, keyEnd - keyStart)
        );
        const payloadBytes = await this.source.read(
            payloadEntry.offset + payloadStart,
            payloadEnd - payloadStart
        );
        const code = await this.source.read(
            codeEntry.offset + index * this.codeNbytes,
            this.codeNbytes
        );
        if (options.verify) {
            for (const sectionId of REQUIRED) await this._section(sectionId);
        }
        return {
            key,
            payload: payloadBytes.length
                ? JSON.parse(new TextDecoder().decode(payloadBytes))
                : null,
            code
        };
    }

    stats() {
        const source = typeof this.source.stats === 'function'
            ? this.source.stats()
            : { requests: 0, bytesRead: 0, ranges: [] };
        return {
            ...source,
            format: 'MYCS4',
            count: this.count,
            dim: this.dim,
            codec: this.manifest ? this.manifest.codec : null,
            fileBytes: this.header ? this.header.fileLength : null
        };
    }
}

module.exports = {
    HttpRangeSource,
    RemoteMycs4,
    parseHeader,
    parseDirectory
};
