/**
 * Mycelium snapshot connector for Vant's VectorStorage.
 *
 * No sidecar, no Python. Loads `MYCS1`/`MYCS2`/`MYCS3` snapshots and answers searches
 * locally. Writes are opt-in (`write: true`); otherwise they refuse with
 * MYCELIUM_READ_ONLY instead of pretending a local map is the index.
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
        this.snapshot = null;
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
        return snapshot.search(vector, Math.floor(topK));
    }

    search() {
        throw new MyceliumSnapshotError(
            'vector.search: use searchAsync() for a snapshot connector',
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
        const added = snapshot.add(vector, { id, text, metadata: payloadMetadata });
        const saved = snapshot.save(this.path);
        return { success: true, id, index: added.index, ...saved };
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
        const added = snapshot.addMany(items);
        const saved = snapshot.save(this.path);
        return added.map((result) => ({
            success: true,
            id: result.id,
            index: result.index,
            ...saved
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
        const removed = this.snapshot.delete(id);
        if (!removed) return { success: false, id, error: 'not found' };
        const saved = this.snapshot.save(this.path);
        return { success: true, id, index: removed.index, ...saved };
    }

    async deleteAsync(id) {
        if (!this.write) return _readOnly();
        const snapshot = await this._ensure();
        const removed = snapshot.delete(id);
        if (!removed) return { success: false, id, error: 'not found' };
        const saved = snapshot.save(this.path);
        return { success: true, id, index: removed.index, ...saved };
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
        const removed = snapshot.deleteMany(ids);
        if (removed.length === 0) return [];
        const saved = snapshot.save(this.path);
        return removed.map((item) => ({
            success: true,
            id: item.id,
            index: item.index,
            ...saved
        }));
    }

    async close() {
        if (this.write && this.snapshot && this.snapshot.dirty) {
            return this.snapshot.save(this.path);
        }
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
