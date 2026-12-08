/**
 * Portable Mycelium snapshot reader for Node.
 *
 * Reads the `MYCS1` manifest + raw packed-residual-E8 codes written by
 * `python -m mycelium.portable`, decodes every vector, and searches without a
 * Python process or a sidecar.
 */

const fs = require('fs/promises');

const MAGIC = Buffer.from('MYCS1\n');

function readBits(buffer, bitOffset, count) {
    let value = 0;
    let bit = bitOffset;
    for (let index = 0; index < count; index += 1) {
        value |= ((buffer[bit >> 3] >> (bit & 7)) & 1) << index;
        bit += 1;
    }
    return value;
}

function decodeInto(code, out, offset, manifest) {
    const {
        dim,
        base_bits: baseBits,
        residual_bits: residualBits,
        base_nbytes: baseNbytes,
        residual_nbytes: residualNbytes,
        base_offset: baseOffset,
        residual_offset: residualOffset,
        base_center: baseCenter,
        base_scale: baseScale
    } = manifest;
    const blocks = dim / 8;
    const units = new Int32Array(8);
    let bit = 0;

    for (let block = 0; block < blocks; block += 1) {
        for (let coord = 0; coord < 8; coord += 1) {
            units[coord] = readBits(code, bit, baseBits) - baseOffset;
            bit += baseBits;
        }
        const parity = readBits(code, bit, 1);
        bit += 1;
        const scale = baseScale[block];
        const centerBase = block * 8;
        for (let coord = 0; coord < 8; coord += 1) {
            out[offset + centerBase + coord] =
                (units[coord] + parity * 0.5) * scale + baseCenter[centerBase + coord];
        }
    }

    const scale = code.readFloatLE(baseNbytes + residualNbytes);
    let residualBit = 0;
    for (let index = 0; index < dim; index += 1) {
        const value = readBits(code, residualBit, residualBits) - residualOffset;
        residualBit += residualBits;
        out[offset + index] += value * scale;
    }
}

class MyceliumSnapshot {
    constructor(buffer, manifest, codes) {
        this.manifest = manifest;
        this.keys = manifest.keys;
        this.payloads = manifest.payloads || [];
        this.dim = manifest.dim;
        this.count = manifest.count;
        this.codeNbytes = manifest.code_nbytes;
        const expected = this.count * this.codeNbytes;
        if (codes.length !== expected) {
            throw new Error(
                `codes length ${codes.length} does not match ${this.count} x ${this.codeNbytes}`
            );
        }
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

    static async load(file) {
        const raw = await fs.readFile(file);
        if (!raw.subarray(0, MAGIC.length).equals(MAGIC)) {
            throw new Error('not a mycelium portable snapshot');
        }
        let offset = MAGIC.length;
        const manifestLength = raw.readUInt32LE(offset);
        offset += 4;
        const manifest = JSON.parse(
            raw.subarray(offset, offset + manifestLength).toString('utf8')
        );
        offset += manifestLength;
        const codesLength = raw.readUInt32LE(offset);
        offset += 4;
        const codes = raw.subarray(offset, offset + codesLength);
        return new MyceliumSnapshot(raw, manifest, codes);
    }

    record(index) {
        return this.records[index] || null;
    }

    search(vector, topK = 5) {
        const limit = Math.max(0, Math.min(Math.floor(Number(topK) || 5), this.count));
        if (limit === 0) return [];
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
        for (let index = 0; index < this.count; index += 1) {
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

module.exports = { MAGIC, MyceliumSnapshot, decodeInto, readBits };
