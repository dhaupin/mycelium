/**
 * Read-only Mycelium snapshot connector for Vant's VectorStorage.
 *
 * No sidecar, no Python. Loads a `MYCS1` file exported by
 * `python -m mycelium.portable` and answers searches locally. Writes refuse
 * with MYCELIUM_READ_ONLY instead of pretending a local map is the index.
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
        'the Mycelium snapshot connector is read-only; write through the sidecar connector',
        'MYCELIUM_READ_ONLY'
    );
}

class MyceliumSnapshotConnector {
    constructor(config = {}) {
        this.type = 'mycelium-snapshot';
        this.path = config.path;
        this.embed = config.embed || null;
        this.dim = config.dim || null;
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

    add() {
        return _readOnly();
    }

    async addAsync() {
        return _readOnly();
    }

    async addBulk() {
        return _readOnly();
    }

    delete() {
        return _readOnly();
    }

    async deleteAsync() {
        return _readOnly();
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
