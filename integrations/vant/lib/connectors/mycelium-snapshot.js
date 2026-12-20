/**
 * Mycelium snapshot connector for Vant's VectorStorage.
 *
 * No sidecar, no Python. Loads `MYCS1`/`MYCS2`/`MYCS3`/`MYCS4` snapshots and
 * answers searches locally. Writes are opt-in (`write: true`); otherwise they
 * refuse with MYCELIUM_READ_ONLY instead of pretending a local map is the index.
 */

const { MyceliumSnapshot } = require('../mycelium-snapshot');

class MyceliumSnapshotError extends Error {
    constructor(message, code = 'MYCELIUM_SNAPSHOT_ERROR') {
        super(message);
        this.name = 'MyceliumSnapshotError';
        this.code = code;
    }
}

function _readOnly() {
    throw new MyceliumSnapshotError(
        'the Mycelium snapshot connector is read-only; set write: true or use the sidecar connector',
        'MYCELIUM_READ_ONLY'
    );
}

class MyceliumSnapshotConnector {
    constructor(config = {}) {
        this.type = 'mycelium-snapshot';
        this.path = config.path;
        this.embed = config.embed || null;
        this.dim = config.dim || null;
        this.write = Boolean(config.write);
        this.compactMode = config.compact === 'auto' ? 'auto' : 'never';
        this.snapshot = null;
    }

    _deltaOptions() {
        return { auto_compact: this.compactMode === 'auto' };
    }

    getType() {
        return this.type;
    }

    async connect() {
        if (!this.path) {
            return { connected: false, error: 'mycelium snapshot path is required' };
        }
        try {
            this.snapshot = await MyceliumSnapshot.load(this.path);
            this.dim = this.snapshot.dim;
            return {
                connected: true,
                count: this.snapshot.count,
                dim: this.snapshot.dim,
                load_ms: this.snapshot.load_ms,
                path: this.path
            };
        } catch (error) {
            return { connected: false, error: error.message, path: this.path };
        }
    }

    async _ensure() {
        if (!this.snapshot) {
            const health = await this.connect();
            if (!health.connected) {
                throw new MyceliumSnapshotError(health.error, 'MYCELIUM_SNAPSHOT_UNAVAILABLE');
            }
        }
        return this.snapshot;
    }

    async searchAsync(query, options = {}) {
        const snapshot = await this._ensure();
        const topK = options.topK === undefined ? 5 : Number(options.topK);
        if (!Number.isFinite(topK) || topK < 0) {
            throw new MyceliumSnapshotError(
                'vector.searchAsync: topK must be a non-negative number',
                'MYCELIUM_BAD_TOP_K'
            );
        }
        let vector = options.vector;
        if (!vector) {
            if (typeof this.embed !== 'function') {
                throw new MyceliumSnapshotError(
                    'snapshot connector needs config.embed(text) or options.vector',
                    'MYCELIUM_NO_EMBEDDER'
                );
            }
            vector = await this.embed(query);
        }
        const settings = {};
        if (options.where !== undefined) settings.where = options.where;
        if (options.indices !== undefined) settings.indices = options.indices;
        return snapshot.search(
            vector,
            Math.floor(topK),
            Object.keys(settings).length > 0 ? settings : null
        );
    }

    async searchBatchAsync(queries, options = {}) {
        if (!Array.isArray(queries)) {
            throw new MyceliumSnapshotError(
                'snapshot.searchBatchAsync needs an array of queries',
                'MYCELIUM_BAD_QUERIES'
            );
        }
        const topK = options.topK === undefined ? 5 : Number(options.topK);
        if (!Number.isFinite(topK) || topK < 0) {
            throw new MyceliumSnapshotError(
                'vector.searchBatchAsync: topK must be a non-negative number',
                'MYCELIUM_BAD_TOP_K'
            );
        }
        if (queries.length === 0) return [];
        if (topK === 0) return queries.map(() => []);
        const snapshot = await this._ensure();
        const vectors = [];
        for (const query of queries) {
            if (Array.isArray(query)) {
                vectors.push(query);
            } else if (
                query &&
                typeof query === 'object' &&
                Array.isArray(query.vector)
            ) {
                vectors.push(query.vector);
            } else {
                const text =
                    query && typeof query === 'object'
                        ? typeof query.query === 'string'
                            ? query.query
                            : query.text
                        : query;
                if (typeof text !== 'string') {
                    throw new MyceliumSnapshotError(
                        'snapshot.searchBatchAsync entries must be vectors or text queries',
                        'MYCELIUM_BAD_VECTOR'
                    );
                }
                if (typeof this.embed !== 'function') {
                    throw new MyceliumSnapshotError(
                        'snapshot connector needs config.embed(text) or vector queries',
                        'MYCELIUM_NO_EMBEDDER'
                    );
                }
                vectors.push(await this.embed(text));
            }
        }
        const settings = {};
        if (options.where !== undefined) settings.where = options.where;
        if (options.indices !== undefined) settings.indices = options.indices;
        if (typeof snapshot.searchBatch === 'function') {
            return snapshot.searchBatch(vectors, Math.floor(topK), settings);
        }
        const searchArg =
            Object.keys(settings).length > 0 ? settings : null;
        return vectors.map((vector) =>
            snapshot.search(vector, Math.floor(topK), searchArg)
        );
    }

    search() {
        throw new MyceliumSnapshotError(
            'vector.search: use searchAsync() for a snapshot connector',
            'MYCELIUM_ASYNC_ONLY'
        );
    }

    searchBatch() {
        throw new MyceliumSnapshotError(
            'vector.searchBatch: use searchBatchAsync() for a snapshot connector',
            'MYCELIUM_ASYNC_ONLY'
        );
    }

    async _write(id, text, metadata = {}) {
        if (!this.write) return _readOnly();
        if (typeof id !== 'string' || !id) {
            throw new MyceliumSnapshotError(
                'snapshot.addAsync needs a string id',
                'MYCELIUM_BAD_ID'
            );
        }
        const snapshot = await this._ensure();
        const payloadMetadata = { ...(metadata || {}) };
        let vector = payloadMetadata.vector;
        delete payloadMetadata.vector;
        if (!vector) {
            if (typeof this.embed !== 'function') {
                throw new MyceliumSnapshotError(
                    'snapshot connector needs config.embed(text) or metadata.vector',
                    'MYCELIUM_NO_EMBEDDER'
                );
            }
            vector = await this.embed(text);
        }
        const result = snapshot.append(
            this.path,
            [{ id, vector, payload: { text, metadata: payloadMetadata } }],
            this._deltaOptions()
        );
        return { success: true, id, index: snapshot.count - 1, ...result };
    }

    add() {
        return _readOnly();
    }

    async addAsync(id, text, metadata = {}) {
        return this._write(id, text, metadata);
    }

    async addBulk(documents) {
        if (!this.write) return _readOnly();
        if (!Array.isArray(documents)) {
            throw new MyceliumSnapshotError(
                'snapshot.addBulk needs an array',
                'MYCELIUM_BAD_BATCH'
            );
        }
        if (documents.length === 0) return [];
        const snapshot = await this._ensure();
        const items = await Promise.all(
            documents.map(async (document) => {
                if (typeof document.id !== 'string' || !document.id) {
                    throw new MyceliumSnapshotError(
                        'snapshot.addBulk needs a string id for every document',
                        'MYCELIUM_BAD_ID'
                    );
                }
                const metadata = { ...(document.metadata || {}) };
                let vector = metadata.vector;
                delete metadata.vector;
                if (!vector) {
                    if (typeof this.embed !== 'function') {
                        throw new MyceliumSnapshotError(
                            'snapshot connector needs config.embed(text) or metadata.vector',
                            'MYCELIUM_NO_EMBEDDER'
                        );
                    }
                    vector = await this.embed(document.text);
                }
                return { id: document.id, vector, text: document.text, metadata };
            })
        );
        const start = snapshot.count;
        const result = snapshot.append(this.path, items, this._deltaOptions());
        return items.map((item, offset) => ({
            success: true,
            id: item.id,
            index: start + offset,
            ...result
        }));
    }

    delete(id) {
        if (!this.write) return _readOnly();
        if (!this.snapshot) {
            throw new MyceliumSnapshotError(
                'connect the snapshot connector before deleting',
                'MYCELIUM_NOT_CONNECTED'
            );
        }
        const index = this.snapshot.keys.indexOf(id);
        if (index < 0) return { success: false, id, error: 'not found' };
        const result = this.snapshot.deleteBulk(
            this.path,
            [id],
            this._deltaOptions()
        );
        return { success: true, id, index, ...result };
    }

    async deleteAsync(id) {
        if (!this.write) return _readOnly();
        const snapshot = await this._ensure();
        const index = snapshot.keys.indexOf(id);
        if (index < 0) return { success: false, id, error: 'not found' };
        const result = snapshot.deleteBulk(this.path, [id], this._deltaOptions());
        return { success: true, id, index, ...result };
    }

    async deleteBulk(ids) {
        if (!this.write) return _readOnly();
        if (!Array.isArray(ids)) {
            throw new MyceliumSnapshotError(
                'snapshot.deleteBulk needs an array',
                'MYCELIUM_BAD_BATCH'
            );
        }
        if (ids.length === 0) return [];
        const snapshot = await this._ensure();
        const indexes = new Map();
        for (const id of ids) {
            if (!indexes.has(id)) {
                const index = snapshot.keys.indexOf(id);
                if (index >= 0) indexes.set(id, index);
            }
        }
        if (indexes.size === 0) return [];
        const result = snapshot.deleteBulk(
            this.path,
            Array.from(indexes.keys()),
            this._deltaOptions()
        );
        return Array.from(indexes, ([id, index]) => ({
            success: true,
            id,
            index,
            ...result
        }));
    }

    async compact() {
        if (!this.write) return _readOnly();
        const snapshot = await this._ensure();
        return { success: true, ...snapshot.save(this.path) };
    }

    async close() {
        return { ok: true };
    }
}

function myceliumSnapshot(config = {}) {
    return new MyceliumSnapshotConnector(config);
}

module.exports = {
    MyceliumSnapshotConnector,
    MyceliumSnapshotError,
    myceliumSnapshot
};
