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
    validateCodecDescriptor,
    compareKeys,
    resolveDecoder
} = require('./mycelium-snapshot');

const TEXT_DECODER = new TextDecoder();

const HEADER_SIZE = 64;
const ENTRY_SIZE = 32;
const REQUIRED = [1, 2, 3, 4, 5];
const CONTENT_RANGE = /^bytes\s+(\d+)-(\d+)\/(\d+|\*)$/;

function requestHeaders(options = {}) {
    const headers = { 'Accept-Encoding': 'identity', ...(options.headers || {}) };
    const hasAuth = Object.keys(headers).some(
        (name) => name.toLowerCase() === 'authorization'
    );
    if (options.token && !hasAuth) {
        headers.Authorization = `Bearer ${options.token}`;
    }
    return headers;
}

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
        this.headers = requestHeaders(options);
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
                const size = Number(length);
                if (!Number.isInteger(size) || size < 0) {
                    throw new Error('HTTP object reported an invalid size');
                }
                this._size = size;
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
        const size = Number(match[3]);
        if (!Number.isInteger(size) || size < 0) {
            throw new Error('HTTP server reported an invalid object size');
        }
        this._size = size;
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

function vectorDistances(spec, vector) {
    const dim = Number(spec.dim);
    if (!Array.isArray(vector) || vector.length !== dim) {
        throw new Error(`vector must be ${dim}D, got ${vector ? vector.length : 0}D`);
    }
    for (const value of vector) {
        if (!Number.isFinite(value)) throw new Error('vector contains a non-finite value');
    }
    const centroids = spec.centroids;
    if (!Array.isArray(centroids) || centroids.length !== Number(spec.shards)) {
        throw new Error('vector shard centroids do not match the shard count');
    }
    const metric = spec.metric || 'l2';
    if (metric !== 'l2' && metric !== 'cosine') {
        throw new Error(`unsupported vector shard metric: ${metric}`);
    }
    let queryNorm = 0;
    if (metric === 'cosine') {
        for (const value of vector) queryNorm += value * value;
        queryNorm = Math.sqrt(queryNorm);
    }
    return centroids.map((centroid) => {
        if (!Array.isArray(centroid) || centroid.length !== dim) {
            throw new Error('vector shard centroid has the wrong dimension');
        }
        let dot = 0;
        let distance = 0;
        let centroidNorm = 0;
        for (let index = 0; index < dim; index += 1) {
            const value = centroid[index];
            if (!Number.isFinite(value)) {
                throw new Error('vector shard centroid is not finite');
            }
            if (metric === 'cosine') {
                dot += value * vector[index];
                centroidNorm += value * value;
            } else {
                const diff = value - vector[index];
                distance += diff * diff;
            }
        }
        if (metric === 'cosine') {
            const denominator = queryNorm * Math.sqrt(centroidNorm);
            return denominator > 0 ? 1 - dot / denominator : 1;
        }
        return distance;
    });
}

function routeVectorShards(spec, vector, nprobe) {
    const distances = vectorDistances(spec, vector);
    const shards = Number(spec.shards);
    const count = nprobe === undefined || nprobe === null ? shards : Number(nprobe);
    if (!Number.isInteger(count) || count < 1 || count > shards) {
        throw new Error(`nprobe must be between 1 and ${shards}`);
    }
    return distances
        .map((distance, index) => ({ distance, index }))
        .sort((left, right) => left.distance - right.distance || left.index - right.index)
        .slice(0, count)
        .map((entry) => entry.index);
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
        this._codes = null;
        this._decoder = null;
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
        this.manifest = JSON.parse(TEXT_DECODER.decode(manifestBytes));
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
        for (const field of ['dim', 'count', 'code_nbytes']) {
            const value = this.manifest[field];
            if (!Number.isInteger(value) || (field === 'count' ? value < 0 : value <= 0)) {
                throw new Error(`MYCS4 manifest ${field} is out of range`);
            }
        }
        this.count = Number(this.manifest.count);
        this.dim = Number(this.manifest.dim);
        this.codeNbytes = Number(this.manifest.code_nbytes);
        const indexEntry = this.sections.get(2);
        if (indexEntry.length !== (this.count + 1) * 16) {
            throw new Error('MYCS4 record index has the wrong length');
        }
        const codeEntry = this.sections.get(5);
        if (codeEntry.length !== this.count * this.codeNbytes) {
            throw new Error('MYCS4 codes length does not match the manifest');
        }
    }

    async _section(sectionId, verify = true) {
        const entry = this.sections.get(sectionId);
        const bytes = await this.source.read(entry.offset, entry.length);
        if (verify && crc32(bytes) !== entry.crc) {
            throw new Error(`MYCS4 section ${sectionId} checksum mismatch`);
        }
        return bytes;
    }

    async keyPayload(index) {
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
        if (
            keyStart > keyEnd ||
            payloadStart > payloadEnd ||
            keyEnd > keyEntry.length ||
            payloadEnd > payloadEntry.length
        ) {
            throw new Error('MYCS4 record offsets are outside the blobs');
        }
        const key = TEXT_DECODER.decode(
            await this.source.read(keyEntry.offset + keyStart, keyEnd - keyStart)
        );
        const payloadBytes = await this.source.read(
            payloadEntry.offset + payloadStart,
            payloadEnd - payloadStart
        );
        return {
            key,
            payload: payloadBytes.length
                ? JSON.parse(TEXT_DECODER.decode(payloadBytes))
                : null
        };
    }

    async record(index, options = {}) {
        const { key, payload } = await this.keyPayload(index);
        const codeEntry = this.sections.get(5);
        const code = await this.source.read(
            codeEntry.offset + index * this.codeNbytes,
            this.codeNbytes
        );
        if (options.verify) {
            for (const sectionId of REQUIRED) await this._section(sectionId);
        }
        return { key, payload, code };
    }

    async codes() {
        if (this._codes === null) this._codes = await this._section(5);
        return this._codes;
    }

    clearCache() {
        this._codes = null;
    }

    async search(vector, k = 10) {
        if (!Number.isInteger(k) || k < 0) throw new Error('k must be a non-negative integer');
        if (!Array.isArray(vector) || vector.length !== this.dim) {
            throw new Error(`vector must be ${this.dim}D, got ${vector ? vector.length : 0}D`);
        }
        for (const value of vector) {
            if (!Number.isFinite(value)) throw new Error('vector contains a non-finite value');
        }
        if (k === 0 || this.count === 0) return [];
        if (this._decoder === null) this._decoder = resolveDecoder(this.manifest);
        const decoder = this._decoder;
        const codes = await this.codes();
        const decoded = new Float64Array(this.dim);
        const best = [];
        const dim = this.dim;
        const codeNbytes = this.codeNbytes;
        const total = this.count;
        for (let index = 0; index < total; index += 1) {
            const start = index * codeNbytes;
            decoder.decode(
                decoder.codec,
                codes.subarray(start, start + codeNbytes),
                decoded,
                0
            );
            let distance = 0;
            for (let coord = 0; coord < dim; coord += 1) {
                const diff = decoded[coord] - vector[coord];
                distance += diff * diff;
            }
            if (best.length < k || distance < best[best.length - 1].distance) {
                let position = best.length;
                while (position > 0 && best[position - 1].distance > distance) position -= 1;
                best.splice(position, 0, { index, distance });
                if (best.length > k) best.pop();
            }
        }
        const results = [];
        for (const hit of best) {
            const { key, payload } = await this.keyPayload(hit.index);
            results.push({ key, distance: hit.distance, payload, index: hit.index });
        }
        return results;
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

class VectorShardedRemote {
    constructor(manifest, snapshots) {
        this.manifest = manifest;
        this.spec = manifest.spec;
        this.snapshots = snapshots;
        this.lastSearch = null;
    }

    static async open(baseUrl, options = {}) {
        if (!baseUrl) throw new Error('baseUrl is required');
        const fetchImpl = options.fetchImpl || globalThis.fetch;
        if (typeof fetchImpl !== 'function') {
            throw new Error('fetch is not available; pass fetchImpl');
        }
        const base = String(baseUrl).replace(/\/+$/, '');
        const response = await fetchImpl(`${base}/manifest.json`, {
            headers: requestHeaders(options)
        });
        if (!response.ok) {
            throw new Error(`vector shard manifest failed with status ${response.status}`);
        }
        const manifest = await response.json();
        if (!manifest || typeof manifest !== 'object') {
            throw new Error('vector shard manifest must be an object');
        }
        if (manifest.schema !== 'mycelium-vector-shard-portable@1') {
            throw new Error('unsupported vector shard portable schema');
        }
        if (Number(manifest.version) !== 1) {
            throw new Error('unsupported vector shard portable version');
        }
        if (manifest.format !== 'mycs4') {
            throw new Error('vector shard portable export must be MYCS4');
        }
        const spec = manifest.spec;
        if (!spec || spec.schema !== 'mycelium-vector-shard@1') {
            throw new Error('unsupported vector shard spec');
        }
        const dim = Number(manifest.dim);
        const shards = Number(manifest.shard_count);
        if (Number(spec.dim) !== dim || Number(spec.shards) !== shards) {
            throw new Error('vector shard dimension or count does not match the spec');
        }
        if (!Array.isArray(manifest.shards) || manifest.shards.length !== shards) {
            throw new Error('vector shard manifest has the wrong shard count');
        }
        if (typeof manifest.spec_hash !== 'string' || manifest.spec_hash.length !== 64) {
            throw new Error('vector shard spec hash is missing');
        }
        const seen = new Set();
        const snapshots = [];
        for (let number = 0; number < manifest.shards.length; number += 1) {
            const entry = manifest.shards[number];
            if (!entry || typeof entry.file !== 'string') {
                throw new Error('corrupt vector shard entry');
            }
            if (Number(entry.id) !== number) {
                throw new Error('vector shard ids must be contiguous');
            }
            if (
                entry.file === '' ||
                entry.file === '.' ||
                entry.file === '..' ||
                entry.file.includes('/') ||
                entry.file.includes('\\')
            ) {
                throw new Error(`unsafe vector shard file: ${entry.file}`);
            }
            if (seen.has(entry.file)) {
                throw new Error(`duplicate vector shard file: ${entry.file}`);
            }
            seen.add(entry.file);
            const snapshot = await RemoteMycs4.open(`${base}/${entry.file}`, options);
            if (snapshot.dim !== dim) {
                throw new Error(`vector shard dimension mismatch: ${entry.file}`);
            }
            if (entry.count !== undefined && Number(entry.count) !== snapshot.count) {
                throw new Error(`vector shard count mismatch: ${entry.file}`);
            }
            snapshots.push(snapshot);
        }
        return new VectorShardedRemote(manifest, snapshots);
    }

    route(vector, nprobe) {
        return routeVectorShards(this.spec, vector, nprobe);
    }

    async search(vector, k = 10, nprobe) {
        const routed = routeVectorShards(this.spec, vector, nprobe);
        const before = routed.map((number) => {
            const stats = this.snapshots[number].stats();
            return { bytesRead: stats.bytesRead, requests: stats.requests };
        });
        const matches = [];
        for (const number of routed) {
            const hits = await this.snapshots[number].search(vector, k);
            for (const hit of hits) matches.push({ ...hit, shard: number });
        }
        const after = routed.map((number) => this.snapshots[number].stats());
        this.lastSearch = {
            shards: routed,
            bytesRead: after.reduce(
                (total, stats, index) => total + stats.bytesRead - before[index].bytesRead,
                0
            ),
            requests: after.reduce(
                (total, stats, index) => total + stats.requests - before[index].requests,
                0
            )
        };
        matches.sort((left, right) => {
            if (left.distance !== right.distance) return left.distance - right.distance;
            return compareKeys(left.key, right.key);
        });
        return matches.slice(0, k);
    }

    stats() {
        const totalBytes = this.snapshots.reduce(
            (total, snapshot) => total + (snapshot.header ? snapshot.header.fileLength : 0),
            0
        );
        const last = this.lastSearch || {};
        return {
            schema: 'mycelium-vector-shard-portable@1',
            dim: Number(this.spec.dim),
            shards: Number(this.spec.shards),
            count: this.snapshots.reduce((total, snapshot) => total + snapshot.count, 0),
            totalBytes,
            format: this.manifest.format,
            lane: this.manifest.lane || null,
            space: this.manifest.space || null,
            lastSearch: { ...last },
            bytesFraction: Number(
                ((last.bytesRead || 0) / Math.max(totalBytes, 1)).toFixed(6)
            )
        };
    }

    clearCache() {
        for (const snapshot of this.snapshots) snapshot.clearCache();
    }
}

module.exports = {
    HttpRangeSource,
    RemoteMycs4,
    VectorShardedRemote,
    routeVectorShards,
    parseHeader,
    parseDirectory
};
