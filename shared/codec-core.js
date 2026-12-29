/**
 * Pure lane codec core shared by the Node snapshot layer and the browser.
 *
 * No DOM, no network, no fs. The UMD wrapper lets Node `require` this file and
 * lets an ES module import it for the side effect of installing
 * `globalThis.MyceliumCodec`.
 */

(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MyceliumCodec = api;
    }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const CRC_TABLE = (() => {
        const table = new Uint32Array(256);
        for (let value = 0; value < 256; value += 1) {
            let current = value;
            for (let bit = 0; bit < 8; bit += 1) {
                current = current & 1 ? 0xedb88320 ^ (current >>> 1) : current >>> 1;
            }
            table[value] = current >>> 0;
        }
        return table;
    })();

    function crc32(buffer) {
        let crc = 0xffffffff;
        for (let index = 0; index < buffer.length; index += 1) {
            crc = CRC_TABLE[(crc ^ buffer[index]) & 0xff] ^ (crc >>> 8);
        }
        return (crc ^ 0xffffffff) >>> 0;
    }

    function roundEven(value) {
        const floor = Math.floor(value);
        const fraction = value - floor;
        if (fraction < 0.5) return floor;
        if (fraction > 0.5) return floor + 1;
        return floor % 2 === 0 ? floor : floor + 1;
    }

    function xorshift32(seed) {
        let state = (Number(seed) >>> 0) || 0x9e3779b9;
        return () => {
            state = (state ^ ((state << 13) >>> 0)) >>> 0;
            state = (state ^ (state >>> 17)) >>> 0;
            state = (state ^ ((state << 5) >>> 0)) >>> 0;
            return state >>> 0;
        };
    }

    function hadamardBlockSize(dim) {
        if (!Number.isInteger(dim) || dim <= 0) {
            throw new Error('hadamard transform requires a positive dimension');
        }
        return dim & -dim;
    }

    function hadamardSigns(dim, seed) {
        if (!Number.isInteger(dim) || dim <= 0) {
            throw new Error('hadamard transform requires a positive dimension');
        }
        const next = xorshift32(seed);
        const signs = new Float64Array(dim);
        for (let index = 0; index < dim; index += 1) {
            signs[index] = (next() & 1) ? -1 : 1;
        }
        return signs;
    }

    function fwhtInPlace(values, offset, size) {
        if (!Number.isInteger(size) || size <= 0 || (size & (size - 1)) !== 0) {
            throw new Error('hadamard transform requires a power-of-two block');
        }
        for (let step = 1; step < size; step *= 2) {
            for (let start = 0; start < size; start += step * 2) {
                for (let index = 0; index < step; index += 1) {
                    const left = offset + start + index;
                    const right = offset + start + step + index;
                    const a = values[left];
                    const b = values[right];
                    values[left] = a + b;
                    values[right] = a - b;
                }
            }
        }
        const scale = 1 / Math.sqrt(size);
        for (let index = 0; index < size; index += 1) values[offset + index] *= scale;
    }

    function fwht(values) {
        const n = values.length;
        if (!Number.isInteger(n) || n <= 0 || (n & (n - 1)) !== 0) {
            throw new Error('hadamard transform requires a power-of-two dimension');
        }
        const result = Float64Array.from(values);
        fwhtInPlace(result, 0, n);
        return result;
    }

    function blockFwht(values) {
        const n = values.length;
        const block = hadamardBlockSize(n);
        if (block < 2) throw new Error('hadamard transform requires an even dimension');
        const result = Float64Array.from(values);
        for (let offset = 0; offset < n; offset += block) {
            fwhtInPlace(result, offset, block);
        }
        return result;
    }

    function hadamardForward(values, seed) {
        const signs = hadamardSigns(values.length, seed);
        const signed = new Float64Array(values.length);
        for (let index = 0; index < values.length; index += 1) {
            signed[index] = values[index] * signs[index];
        }
        return blockFwht(signed);
    }

    function hadamardInverse(values, seed) {
        const signs = hadamardSigns(values.length, seed);
        const transformed = blockFwht(values);
        for (let index = 0; index < values.length; index += 1) {
            transformed[index] *= signs[index];
        }
        return transformed;
    }

    function nearestD4(point) {
        const rounded = new Int32Array(4);
        let sum = 0;
        for (let index = 0; index < 4; index += 1) {
            rounded[index] = roundEven(point[index]);
            sum += rounded[index];
        }
        if (sum % 2 !== 0) {
            let selected = 0;
            let deviation = -1;
            for (let index = 0; index < 4; index += 1) {
                const current = Math.abs(point[index] - rounded[index]);
                if (current > deviation) {
                    deviation = current;
                    selected = index;
                }
            }
            rounded[selected] += point[selected] >= rounded[selected] ? 1 : -1;
        }
        return rounded;
    }

    function nearestD8Into(point, rounded) {
        let sum = 0;
        let selected = 0;
        let deviation = -1;
        for (let index = 0; index < 8; index += 1) {
            const value = roundEven(point[index]);
            rounded[index] = value;
            sum += value;
            const current = Math.abs(point[index] - value);
            if (current > deviation) {
                deviation = current;
                selected = index;
            }
        }
        if (sum % 2 !== 0) {
            rounded[selected] += point[selected] - rounded[selected] >= 0 ? 1 : -1;
        }
        return rounded;
    }

    function nearestD8(point) {
        return nearestD8Into(point, new Float64Array(8));
    }

    function nearestE8Into(point, out, scratch) {
        const integer = nearestD8Into(point, scratch.integer);
        const shifted = scratch.shifted;
        for (let index = 0; index < 8; index += 1) {
            shifted[index] = point[index] - 0.5;
        }
        const halfRaw = nearestD8Into(shifted, scratch.halfRaw);
        let integerDistance = 0;
        let halfDistance = 0;
        for (let index = 0; index < 8; index += 1) {
            const halfValue = halfRaw[index] + 0.5;
            out[index] = halfValue;
            const a = point[index] - integer[index];
            const b = point[index] - halfValue;
            integerDistance += a * a;
            halfDistance += b * b;
        }
        if (integerDistance <= halfDistance) {
            for (let index = 0; index < 8; index += 1) out[index] = integer[index];
        }
        return out;
    }

    function nearestE8(point) {
        const scratch = {
            integer: new Float64Array(8),
            shifted: new Float64Array(8),
            halfRaw: new Float64Array(8),
        };
        return nearestE8Into(point, new Float64Array(8), scratch);
    }

    const BIT_MASKS = [
        0, 1, 3, 7, 15, 31, 63, 127, 255, 511, 1023, 2047, 4095, 8191, 16383,
        32767, 65535,
    ];

    function writeBits(buffer, bitOffset, value, count) {
        let byte = bitOffset >> 3;
        let shift = bitOffset & 7;
        let remaining = count;
        let source = value;
        while (remaining > 0) {
            const take = Math.min(8 - shift, remaining);
            const lowMask = (1 << take) - 1;
            const mask = lowMask << shift;
            buffer[byte] = (buffer[byte] & ~mask) | ((source & lowMask) << shift);
            source >>>= take;
            remaining -= take;
            byte += 1;
            shift = 0;
        }
    }

    function readBits(buffer, bitOffset, count) {
        if (count <= 16) {
            const byte = bitOffset >> 3;
            const shift = bitOffset & 7;
            const span = shift + count;
            let value = buffer[byte] >>> shift;
            if (span > 8) {
                value |= (buffer[byte + 1] | 0) << (8 - shift);
                if (span > 16) value |= (buffer[byte + 2] | 0) << (16 - shift);
            }
            return value & BIT_MASKS[count];
        }
        let value = 0;
        for (let index = 0; index < count; index += 1) {
            const bit = bitOffset + index;
            value |= ((buffer[bit >> 3] >> (bit & 7)) & 1) << index;
        }
        return value;
    }

    function fitCommon(dim, train, blockSize) {
        const blocks = dim / blockSize;
        const center = new Float64Array(dim);
        const scale = new Float64Array(blocks);
        for (let block = 0; block < blocks; block += 1) {
            const start = block * blockSize;
            for (let index = 0; index < blockSize; index += 1) {
                let sum = 0;
                for (const vector of train) sum += vector[start + index];
                center[start + index] = sum / train.length;
            }
        }
        declareCenter(center);
        for (let block = 0; block < blocks; block += 1) {
            const start = block * blockSize;
            let maxAbs = 0;
            for (const vector of train) {
                for (let index = 0; index < blockSize; index += 1) {
                    maxAbs = Math.max(maxAbs, Math.abs(vector[start + index] - center[start + index]));
                }
            }
            scale[block] = declareScale(Math.max(maxAbs / ((1 << 8) - 1), 1e-9));
        }
        return { dim, blocks, center, scale };
    }

    // The fit a snapshot declares is float32, so encode from that precision
    // too: a restored codec must produce the same codes as the live one.
    function declareCenter(center) {
        for (let index = 0; index < center.length; index += 1) center[index] = Math.fround(center[index]);
        return center;
    }

    // Round a scale up, so the fit still covers every training vector.
    function declareScale(value) {
        const narrowed = Math.fround(value);
        if (narrowed >= value) return narrowed;
        const view = new Float32Array([narrowed]);
        const bits = new Uint32Array(view.buffer);
        bits[0] += narrowed >= 0 ? 1 : -1;
        return view[0];
    }

    function fitD4(train, dim = 64, bits = 6) {
        if (dim % 4 !== 0) throw new Error('dim must be a multiple of 4');
        if (bits < 2 || bits > 8) throw new Error('bits must be 2..8');
        const base = fitCommon(dim, train, 4);
        const limit = (1 << (bits - 1)) - 1;
        for (let block = 0; block < base.blocks; block += 1) {
            const start = block * 4;
            let maxAbs = 0;
            for (const vector of train) {
                for (let index = 0; index < 4; index += 1) {
                    maxAbs = Math.max(maxAbs, Math.abs(vector[start + index] - base.center[start + index]));
                }
            }
            base.scale[block] = declareScale(Math.max(maxAbs / limit, 1e-9));
        }
        return {
            codec: 'packed-d4', dim, bits, blocks: base.blocks,
            center: base.center, scale: base.scale,
            limit, mask: (1 << bits) - 1, offset: 1 << (bits - 1),
            nbytes: Math.ceil((dim * bits) / 8),
        };
    }

    function fitE8(train, dim = 64, baseBits = 6, residualBits = 5) {
        if (dim % 8 !== 0) throw new Error('dim must be a multiple of 8');
        if (baseBits < 2 || baseBits > 8) throw new Error('baseBits must be 2..8');
        if (residualBits < 2 || residualBits > 8) throw new Error('residualBits must be 2..8');
        const base = fitCommon(dim, train, 8);
        const limit = (1 << (baseBits - 1)) - 1;
        for (let block = 0; block < base.blocks; block += 1) {
            const start = block * 8;
            let maxAbs = 0;
            for (const vector of train) {
                for (let index = 0; index < 8; index += 1) {
                    maxAbs = Math.max(maxAbs, Math.abs(vector[start + index] - base.center[start + index]));
                }
            }
            base.scale[block] = declareScale(Math.max(maxAbs / limit, 1e-9));
        }
        const baseNbytes = Math.ceil((base.blocks * (baseBits * 8 + 1)) / 8);
        const residualNbytes = Math.ceil((dim * residualBits) / 8);
        return {
            codec: 'packed-residual-e8', dim, baseBits, residualBits, blocks: base.blocks,
            baseCenter: base.center, baseScale: base.scale, limit,
            baseOffset: 1 << (baseBits - 1), residualOffset: 1 << (residualBits - 1),
            residualLimit: (1 << (residualBits - 1)) - 1,
            baseMask: (1 << baseBits) - 1, residualMask: (1 << residualBits) - 1,
            baseNbytes, residualNbytes, nbytes: baseNbytes + residualNbytes + 4,
        };
    }

    function fitE8High(train, dim, baseBits, residualBits, residualMode) {
        if (!Number.isInteger(dim) || dim <= 0 || dim % 8 !== 0) {
            throw new Error('dim must be a multiple of 8');
        }
        if (!Number.isInteger(baseBits) || baseBits < 2 || baseBits > 8) {
            throw new Error('baseBits must be 2..8');
        }
        if (!Number.isInteger(residualBits) || residualBits < 2 || residualBits > 16) {
            throw new Error('residualBits must be 2..16');
        }
        const mode = residualMode === 'e8' ? 'e8' : 'scalar';
        const base = fitCommon(dim, train, 8);
        const limit = (1 << (baseBits - 1)) - 1;
        for (let block = 0; block < base.blocks; block += 1) {
            const start = block * 8;
            let maxAbs = 0;
            for (const vector of train) {
                for (let index = 0; index < 8; index += 1) {
                    maxAbs = Math.max(maxAbs, Math.abs(vector[start + index] - base.center[start + index]));
                }
            }
            base.scale[block] = declareScale(Math.max(maxAbs / limit, 1e-9));
        }
        const baseNbytes = Math.ceil((base.blocks * (baseBits * 8 + 1)) / 8);
        const residualNbytes = mode === 'e8'
            ? Math.ceil((base.blocks * (8 * residualBits + 1)) / 8)
            : Math.ceil((dim * residualBits) / 8);
        const baseOffset = 1 << (baseBits - 1);
        const residualOffset = 1 << (residualBits - 1);
        return {
            codec: mode === 'e8' ? 'packed-residual-e8-e8' : 'packed-residual-e8-hp',
            residualMode: mode, dim, blocks: base.blocks, baseBits, residualBits,
            baseNbytes, residualNbytes, nbytes: baseNbytes + residualNbytes + 4,
            baseOffset, residualOffset, limit, residualLimit: residualOffset - 1,
            baseMask: (1 << baseBits) - 1, residualMask: (1 << residualBits) - 1,
            baseCenter: base.center, baseScale: base.scale,
        };
    }

    function fitE8HP(train, dim = 64, baseBits = 6, residualBits = 10) {
        return fitE8High(train, dim, baseBits, residualBits, 'scalar');
    }

    function fitE8E8(train, dim = 64, baseBits = 6, residualBits = 10) {
        return fitE8High(train, dim, baseBits, residualBits, 'e8');
    }

    function encodeD4(codec, vector) {
        if (vector.length !== codec.dim) throw new Error('wrong vector dimension');
        const code = new Uint8Array(codec.nbytes);
        const point = new Float64Array(4);
        const unit = new Int32Array(4);
        const bits = codec.bits;
        const limit = codec.limit;
        const offset = codec.offset;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            const start = block * 4;
            const blockScale = codec.scale[block];
            for (let index = 0; index < 4; index += 1) {
                point[index] = (vector[start + index] - codec.center[start + index]) / blockScale;
            }
            let selected = 0;
            let sum = 0;
            for (let index = 0; index < 4; index += 1) {
                const rounded = roundEven(point[index]);
                unit[index] = rounded;
                sum += rounded;
            }
            if (sum % 2 !== 0) {
                let deviation = -1;
                for (let index = 0; index < 4; index += 1) {
                    const current = Math.abs(point[index] - unit[index]);
                    if (current > deviation) {
                        deviation = current;
                        selected = index;
                    }
                }
                const step = point[selected] >= unit[selected] ? 1 : -1;
                unit[selected] += step;
            }
            sum = 0;
            for (let index = 0; index < 4; index += 1) {
                const clamped = Math.max(-limit, Math.min(limit, unit[index]));
                unit[index] = clamped;
                sum += clamped;
            }
            if (sum % 2 !== 0) {
                selected = 0;
                for (let index = 1; index < 4; index += 1) {
                    if (Math.abs(unit[index]) > Math.abs(unit[selected])) selected = index;
                }
                if (unit[selected] > -limit) unit[selected] -= 1;
                else unit[selected] += 1;
            }
            for (let index = 0; index < 4; index += 1) {
                writeBits(code, bit, unit[index] + offset, bits);
                bit += bits;
            }
        }
        return code;
    }

    function decodeD4Into(codec, code, out, offset = 0) {
        const bits = codec.bits;
        const baseOffset = codec.offset;
        const center = codec.center;
        const scale = codec.scale;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            const start = block * 4;
            const blockScale = scale[block];
            for (let index = 0; index < 4; index += 1) {
                const value = readBits(code, bit, bits) - baseOffset;
                bit += bits;
                out[offset + start + index] = value * blockScale + center[start + index];
            }
        }
        return out;
    }

    function decodeD4(codec, code) {
        return decodeD4Into(codec, code, new Float64Array(codec.dim), 0);
    }

    function adjustParity(units, limit) {
        let selected = 0;
        let bestAbs = Math.abs(units[0]);
        for (let index = 1; index < 8; index += 1) {
            const current = Math.abs(units[index]);
            if (current > bestAbs) {
                bestAbs = current;
                selected = index;
            }
        }
        if (units[selected] < limit) units[selected] += 1;
        else units[selected] -= 1;
    }

    function encodeE8(codec, vector) {
        if (vector.length !== codec.dim) throw new Error('wrong vector dimension');
        const code = new Uint8Array(codec.nbytes);
        const dim = codec.dim;
        const limit = codec.limit;
        const base = new Float64Array(dim);
        const residual = new Float64Array(dim);
        const units = new Int32Array(8);
        const scaled = new Float64Array(8);
        const point = new Float64Array(8);
        const scratch = {
            integer: new Float64Array(8),
            shifted: new Float64Array(8),
            halfRaw: new Float64Array(8),
        };
        const baseCenter = codec.baseCenter;
        const baseScale = codec.baseScale;
        const baseBits = codec.baseBits;
        const baseOffset = codec.baseOffset;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            const start = block * 8;
            const blockScale = baseScale[block];
            for (let index = 0; index < 8; index += 1) {
                scaled[index] = (vector[start + index] - baseCenter[start + index]) / blockScale;
            }
            nearestE8Into(scaled, point, scratch);
            let parity = 0;
            for (let index = 0; index < 8; index += 1) {
                if (Math.abs(point[index] - roundEven(point[index])) > 1e-9) parity = 1;
                units[index] = Math.max(-limit, Math.min(limit, Math.floor(point[index])));
            }
            let sum = 0;
            for (let index = 0; index < 8; index += 1) sum += units[index];
            if (sum % 2 !== 0) adjustParity(units, limit);
            for (let index = 0; index < 8; index += 1) {
                writeBits(code, bit, units[index] + baseOffset, baseBits);
                bit += baseBits;
            }
            writeBits(code, bit, parity, 1);
            bit += 1;
            const half = parity * 0.5;
            for (let index = 0; index < 8; index += 1) {
                base[start + index] =
                    (units[index] + half) * blockScale + baseCenter[start + index];
            }
        }
        if (bit > codec.baseNbytes * 8) throw new Error('E8 base bit packing mismatch');
        let maxAbs = 0;
        for (let index = 0; index < dim; index += 1) {
            const value = vector[index] - base[index];
            residual[index] = value;
            maxAbs = Math.max(maxAbs, Math.abs(value));
        }
        const scale = Math.max(maxAbs / codec.residualLimit, 1e-12);
        const residualBits = codec.residualBits;
        const residualOffset = codec.residualOffset;
        const residualLimit = codec.residualLimit;
        let residualBit = codec.baseNbytes * 8;
        for (let index = 0; index < dim; index += 1) {
            const value = Math.max(
                -residualLimit - 1,
                Math.min(residualLimit, roundEven(residual[index] / scale))
            );
            writeBits(code, residualBit, value + residualOffset, residualBits);
            residualBit += residualBits;
        }
        new DataView(code.buffer).setFloat32(codec.baseNbytes + codec.residualNbytes, scale, true);
        return code;
    }

    function decodeE8Into(codec, code, out, offset = 0) {
        const view = new DataView(code.buffer, code.byteOffset, code.byteLength);
        const scale = assertFiniteScale(
            view.getFloat32(codec.baseNbytes + codec.residualNbytes, true),
            codec
        );
        const units = new Float64Array(8);
        const baseBits = codec.baseBits;
        const baseOffset = codec.baseOffset;
        const baseScale = codec.baseScale;
        const baseCenter = codec.baseCenter;
        const dim = codec.dim;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            for (let index = 0; index < 8; index += 1) {
                units[index] = readBits(code, bit, baseBits) - baseOffset;
                bit += baseBits;
            }
            const parity = readBits(code, bit, 1);
            bit += 1;
            const half = parity * 0.5;
            const blockScale = baseScale[block];
            const start = block * 8;
            for (let index = 0; index < 8; index += 1) {
                out[offset + start + index] =
                    (units[index] + half) * blockScale + baseCenter[start + index];
            }
        }
        let residualBit = codec.baseNbytes * 8;
        const residualBits = codec.residualBits;
        const residualOffset = codec.residualOffset;
        for (let index = 0; index < dim; index += 1) {
            const value = readBits(code, residualBit, residualBits) - residualOffset;
            residualBit += residualBits;
            out[offset + index] += value * scale;
        }
        return assertFiniteDecoded(out, offset, dim, codec);
    }

    function decodeE8(codec, code) {
        return decodeE8Into(codec, code, new Float64Array(codec.dim), 0);
    }

    function assertFiniteScale(scale, codec) {
        if (!Number.isFinite(scale)) {
            throw new Error(`${codec.codec} residual scale must be finite`);
        }
        return scale;
    }

    function assertFiniteDecoded(out, offset, dim, codec) {
        for (let index = 0; index < dim; index += 1) {
            if (!Number.isFinite(out[offset + index])) {
                throw new Error(`${codec.codec} decoded code must be finite`);
            }
        }
        return out;
    }

    function validateFiniteVector(vector, dim, label) {
        if (!vector || vector.length !== dim) {
            throw new Error(`${label} expects a ${dim}D vector`);
        }
        for (let index = 0; index < dim; index += 1) {
            if (!Number.isFinite(Number(vector[index]))) {
                throw new Error(`${label} input must be finite`);
            }
        }
    }

    function encodeE8BaseParts(codec, vector, code, base) {
        const dim = codec.dim;
        const limit = codec.limit;
        const baseBits = codec.baseBits;
        const baseOffset = codec.baseOffset;
        const baseCenter = codec.baseCenter;
        const baseScale = codec.baseScale;
        const units = new Int32Array(8);
        const scaled = new Float64Array(8);
        const point = new Float64Array(8);
        const scratch = {
            integer: new Float64Array(8),
            shifted: new Float64Array(8),
            halfRaw: new Float64Array(8),
        };
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            const start = block * 8;
            const blockScale = baseScale[block];
            for (let index = 0; index < 8; index += 1) {
                scaled[index] = (vector[start + index] - baseCenter[start + index]) / blockScale;
            }
            nearestE8Into(scaled, point, scratch);
            let parity = 0;
            for (let index = 0; index < 8; index += 1) {
                if (Math.abs(point[index] - roundEven(point[index])) > 1e-9) parity = 1;
                units[index] = Math.max(-limit, Math.min(limit, Math.floor(point[index])));
            }
            let sum = 0;
            for (let index = 0; index < 8; index += 1) sum += units[index];
            if (sum % 2 !== 0) adjustParity(units, limit);
            for (let index = 0; index < 8; index += 1) {
                writeBits(code, bit, units[index] + baseOffset, baseBits);
                bit += baseBits;
            }
            writeBits(code, bit, parity, 1);
            bit += 1;
            const half = parity * 0.5;
            for (let index = 0; index < 8; index += 1) {
                base[start + index] =
                    (units[index] + half) * blockScale + baseCenter[start + index];
            }
        }
        if (bit > codec.baseNbytes * 8) throw new Error('E8 base bit packing mismatch');
    }

    function decodeE8BasePartsInto(codec, code, out, offset = 0) {
        const units = new Float64Array(8);
        const baseBits = codec.baseBits;
        const baseOffset = codec.baseOffset;
        const baseScale = codec.baseScale;
        const baseCenter = codec.baseCenter;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            for (let index = 0; index < 8; index += 1) {
                units[index] = readBits(code, bit, baseBits) - baseOffset;
                bit += baseBits;
            }
            const parity = readBits(code, bit, 1);
            bit += 1;
            const half = parity * 0.5;
            const blockScale = baseScale[block];
            const start = block * 8;
            for (let index = 0; index < 8; index += 1) {
                out[offset + start + index] =
                    (units[index] + half) * blockScale + baseCenter[start + index];
            }
        }
        return out;
    }

    function e8HighCodecFromManifest(manifest, expectedId, expectedMode) {
        const dim = manifest.dim;
        const baseBits = manifest.base_bits;
        const residualBits = manifest.residual_bits;
        const baseNbytes = manifest.base_nbytes;
        const residualNbytes = manifest.residual_nbytes;
        if (manifest.residual_mode !== expectedMode) {
            throw new Error(`${expectedId} manifest has an invalid residual_mode`);
        }
        if (!Array.isArray(manifest.base_center) || !Array.isArray(manifest.base_scale)) {
            if (
                !manifest.base_center ||
                typeof manifest.base_center.length !== 'number' ||
                !manifest.base_scale ||
                typeof manifest.base_scale.length !== 'number'
            ) {
                throw new Error(`${expectedId} manifest is missing decode parameters`);
            }
        }
        if (!Number.isInteger(dim) || dim <= 0 || dim % 8 !== 0) {
            throw new Error(`${expectedId} manifest has an invalid dim`);
        }
        if (
            !Number.isInteger(baseBits) || baseBits < 2 || baseBits > 8 ||
            !Number.isInteger(residualBits) || residualBits < 2 || residualBits > 16
        ) {
            throw new Error(`${expectedId} manifest has invalid bits`);
        }
        const blocks = dim / 8;
        if (manifest.n_blocks != null && manifest.n_blocks !== blocks) {
            throw new Error(`${expectedId} manifest n_blocks does not match dim`);
        }
        const expectedBaseNbytes = Math.ceil((blocks * (baseBits * 8 + 1)) / 8);
        const expectedResidualNbytes = expectedMode === 'e8'
            ? Math.ceil((blocks * (8 * residualBits + 1)) / 8)
            : Math.ceil((dim * residualBits) / 8);
        if (
            !Number.isInteger(baseNbytes) || baseNbytes !== expectedBaseNbytes ||
            !Number.isInteger(residualNbytes) || residualNbytes !== expectedResidualNbytes
        ) {
            throw new Error(`${expectedId} manifest has an invalid code width`);
        }
        const baseLimit = (1 << (baseBits - 1)) - 1;
        const residualOffset = 1 << (residualBits - 1);
        const residualLimit = residualOffset - 1;
        const baseOffset = 1 << (baseBits - 1);
        if (
            manifest.base_offset !== baseOffset ||
            manifest.residual_offset !== residualOffset
        ) {
            throw new Error(`${expectedId} manifest has invalid offsets`);
        }
        if (
            (manifest.base_mask != null && manifest.base_mask !== (1 << baseBits) - 1) ||
            (manifest.residual_mask != null && manifest.residual_mask !== (1 << residualBits) - 1)
        ) {
            throw new Error(`${expectedId} manifest has invalid masks`);
        }
        if (
            manifest.base_center.length !== dim ||
            manifest.base_scale.length !== blocks
        ) {
            throw new Error(`${expectedId} manifest has invalid decode parameters`);
        }
        const baseCenter = new Float64Array(dim);
        for (let index = 0; index < dim; index += 1) {
            const value = manifest.base_center[index];
            if (typeof value !== 'number' || !Number.isFinite(value)) {
                throw new Error(`${expectedId} manifest base_center must be finite`);
            }
            baseCenter[index] = value;
        }
        const baseScale = new Float64Array(blocks);
        for (let index = 0; index < blocks; index += 1) {
            const value = manifest.base_scale[index];
            if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) {
                throw new Error(`${expectedId} manifest base_scale is invalid`);
            }
            baseScale[index] = value;
        }
        const nbytes = baseNbytes + residualNbytes + 4;
        if (manifest.code_nbytes != null && manifest.code_nbytes !== nbytes) {
            throw new Error(
                `${expectedId} manifest declares code_nbytes=${manifest.code_nbytes} but encodes ${nbytes}`
            );
        }
        return {
            codec: expectedId, residualMode: expectedMode, dim, blocks,
            baseBits, residualBits, baseNbytes, residualNbytes, nbytes,
            baseOffset, residualOffset, limit: baseLimit, residualLimit,
            baseMask: (1 << baseBits) - 1, residualMask: (1 << residualBits) - 1,
            baseCenter, baseScale,
        };
    }

    function e8HPCodecFromManifest(manifest) {
        return e8HighCodecFromManifest(manifest, 'packed-residual-e8-hp', 'scalar');
    }

    function e8E8CodecFromManifest(manifest) {
        return e8HighCodecFromManifest(manifest, 'packed-residual-e8-e8', 'e8');
    }

    function encodeE8HighBase(codec, vector) {
        validateFiniteVector(vector, codec.dim, codec.codec);
        const code = new Uint8Array(codec.nbytes);
        const base = new Float64Array(codec.dim);
        encodeE8BaseParts(codec, vector, code, base);
        const residual = new Float64Array(codec.dim);
        let maxAbs = 0;
        for (let index = 0; index < codec.dim; index += 1) {
            const value = vector[index] - base[index];
            residual[index] = value;
            maxAbs = Math.max(maxAbs, Math.abs(value));
        }
        const scale = Math.fround(Math.max(maxAbs / codec.residualLimit, 1e-12));
        return { code, residual, scale };
    }

    function encodeE8HP(codec, vector) {
        const state = encodeE8HighBase(codec, vector);
        const code = state.code;
        const residual = state.residual;
        const scale = state.scale;
        const residualBits = codec.residualBits;
        const residualOffset = codec.residualOffset;
        const residualLimit = codec.residualLimit;
        let residualBit = codec.baseNbytes * 8;
        for (let index = 0; index < codec.dim; index += 1) {
            const value = Math.max(
                -residualOffset,
                Math.min(residualLimit, roundEven(residual[index] / scale))
            );
            writeBits(code, residualBit, value + residualOffset, residualBits);
            residualBit += residualBits;
        }
        new DataView(code.buffer, code.byteOffset, code.byteLength).setFloat32(
            codec.baseNbytes + codec.residualNbytes,
            scale,
            true
        );
        return code;
    }

    function decodeE8HPInto(codec, code, out, offset = 0) {
        if (code.length !== codec.nbytes) {
            throw new Error(`${codec.codec} code must be ${codec.nbytes} bytes`);
        }
        const view = new DataView(code.buffer, code.byteOffset, code.byteLength);
        const scale = assertFiniteScale(
            view.getFloat32(codec.baseNbytes + codec.residualNbytes, true),
            codec
        );
        decodeE8BasePartsInto(codec, code, out, offset);
        let residualBit = codec.baseNbytes * 8;
        const residualBits = codec.residualBits;
        const residualOffset = codec.residualOffset;
        for (let index = 0; index < codec.dim; index += 1) {
            const value = readBits(code, residualBit, residualBits) - residualOffset;
            residualBit += residualBits;
            out[offset + index] += value * scale;
        }
        return assertFiniteDecoded(out, offset, codec.dim, codec);
    }

    function decodeE8HP(codec, code) {
        return decodeE8HPInto(codec, code, new Float64Array(codec.dim), 0);
    }

    function encodeE8E8(codec, vector) {
        const state = encodeE8HighBase(codec, vector);
        const code = state.code;
        const residual = state.residual;
        const scale = state.scale;
        const residualBits = codec.residualBits;
        const residualOffset = codec.residualOffset;
        const residualLimit = codec.residualLimit;
        const units = new Int32Array(8);
        const scaled = new Float64Array(8);
        const point = new Float64Array(8);
        const scratch = {
            integer: new Float64Array(8),
            shifted: new Float64Array(8),
            halfRaw: new Float64Array(8),
        };
        let bit = codec.baseNbytes * 8;
        for (let block = 0; block < codec.blocks; block += 1) {
            const start = block * 8;
            for (let index = 0; index < 8; index += 1) {
                scaled[index] = residual[start + index] / scale;
            }
            nearestE8Into(scaled, point, scratch);
            let half = 0;
            for (let index = 0; index < 8; index += 1) {
                if (Math.abs(point[index] - roundEven(point[index])) > 1e-9) half = 1;
                units[index] = Math.max(-residualLimit, Math.min(residualLimit, Math.floor(point[index])));
            }
            let sum = 0;
            for (let index = 0; index < 8; index += 1) sum += units[index];
            if (sum % 2 !== 0) adjustParity(units, residualLimit);
            for (let index = 0; index < 8; index += 1) {
                writeBits(code, bit, units[index] + residualOffset, residualBits);
                bit += residualBits;
            }
            writeBits(code, bit, half, 1);
            bit += 1;
        }
        new DataView(code.buffer, code.byteOffset, code.byteLength).setFloat32(
            codec.baseNbytes + codec.residualNbytes,
            scale,
            true
        );
        return code;
    }

    function decodeE8E8Into(codec, code, out, offset = 0) {
        if (code.length !== codec.nbytes) {
            throw new Error(`${codec.codec} code must be ${codec.nbytes} bytes`);
        }
        const view = new DataView(code.buffer, code.byteOffset, code.byteLength);
        const scale = assertFiniteScale(
            view.getFloat32(codec.baseNbytes + codec.residualNbytes, true),
            codec
        );
        decodeE8BasePartsInto(codec, code, out, offset);
        const units = new Float64Array(8);
        const residualBits = codec.residualBits;
        const residualOffset = codec.residualOffset;
        let bit = codec.baseNbytes * 8;
        for (let block = 0; block < codec.blocks; block += 1) {
            for (let index = 0; index < 8; index += 1) {
                units[index] = readBits(code, bit, residualBits) - residualOffset;
                bit += residualBits;
            }
            const half = readBits(code, bit, 1);
            bit += 1;
            const halfValue = half * 0.5;
            const start = block * 8;
            for (let index = 0; index < 8; index += 1) {
                out[offset + start + index] += (units[index] + halfValue) * scale;
            }
        }
        return assertFiniteDecoded(out, offset, codec.dim, codec);
    }

    function decodeE8E8(codec, code) {
        return decodeE8E8Into(codec, code, new Float64Array(codec.dim), 0);
    }

    function e8BaseCodecFromManifest(manifest) {
        const dim = manifest.dim;
        const bits = manifest.bits;
        const blocks = manifest.n_blocks != null ? manifest.n_blocks : dim / 8;
        if (!Number.isInteger(dim) || dim <= 0 || dim % 8 !== 0) {
            throw new Error('packed-e8 manifest has an invalid dim');
        }
        if (!Number.isInteger(bits) || bits < 2 || bits > 8) {
            throw new Error('packed-e8 manifest has invalid bits');
        }
        if (!Number.isInteger(blocks) || blocks !== dim / 8) {
            throw new Error('packed-e8 manifest n_blocks does not match dim');
        }
        if (
            !manifest.center || manifest.center.length !== dim ||
            !manifest.scale || manifest.scale.length !== blocks
        ) {
            throw new Error('packed-e8 manifest is missing decode parameters');
        }
        const nbytes = Math.ceil((blocks * (bits * 8 + 1)) / 8);
        if (manifest.code_nbytes != null && manifest.code_nbytes !== nbytes) {
            throw new Error(
                `packed-e8 manifest declares code_nbytes=${manifest.code_nbytes} but encodes ${nbytes}`
            );
        }
        return {
            codec: 'packed-e8', dim, bits, blocks,
            center: manifest.center, scale: manifest.scale,
            limit: (1 << (bits - 1)) - 1,
            mask: (1 << bits) - 1,
            offset: manifest.offset != null ? manifest.offset : 1 << (bits - 1),
            nbytes,
        };
    }

    function encodeE8Base(codec, vector) {
        if (vector.length !== codec.dim) throw new Error('wrong vector dimension');
        const code = new Uint8Array(codec.nbytes);
        const units = new Int32Array(8);
        const scaled = new Float64Array(8);
        const point = new Float64Array(8);
        const scratch = {
            integer: new Float64Array(8),
            shifted: new Float64Array(8),
            halfRaw: new Float64Array(8),
        };
        const bits = codec.bits;
        const limit = codec.limit;
        const offset = codec.offset;
        const center = codec.center;
        const scale = codec.scale;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            const start = block * 8;
            const blockScale = scale[block];
            for (let index = 0; index < 8; index += 1) {
                scaled[index] = (vector[start + index] - center[start + index]) / blockScale;
            }
            nearestE8Into(scaled, point, scratch);
            let parity = 0;
            for (let index = 0; index < 8; index += 1) {
                if (Math.abs(point[index] - roundEven(point[index])) > 1e-9) parity = 1;
                units[index] = Math.max(-limit, Math.min(limit, Math.floor(point[index])));
            }
            let sum = 0;
            for (let index = 0; index < 8; index += 1) sum += units[index];
            if (sum % 2 !== 0) adjustParity(units, limit);
            for (let index = 0; index < 8; index += 1) {
                writeBits(code, bit, units[index] + offset, bits);
                bit += bits;
            }
            writeBits(code, bit, parity, 1);
            bit += 1;
        }
        return code;
    }

    function decodeE8BaseInto(codec, code, out, offset = 0) {
        const units = new Float64Array(8);
        const bits = codec.bits;
        const baseOffset = codec.offset;
        const scale = codec.scale;
        const center = codec.center;
        let bit = 0;
        for (let block = 0; block < codec.blocks; block += 1) {
            for (let index = 0; index < 8; index += 1) {
                units[index] = readBits(code, bit, bits) - baseOffset;
                bit += bits;
            }
            const parity = readBits(code, bit, 1);
            bit += 1;
            const half = parity * 0.5;
            const blockScale = scale[block];
            const start = block * 8;
            for (let index = 0; index < 8; index += 1) {
                out[offset + start + index] =
                    (units[index] + half) * blockScale + center[start + index];
            }
        }
        return out;
    }

    function decodeE8Base(codec, code) {
        return decodeE8BaseInto(codec, code, new Float64Array(codec.dim), 0);
    }

    function d4CodecFromManifest(manifest) {
        const dim = manifest.dim;
        const bits = manifest.bits;
        const blocks = manifest.n_blocks != null ? manifest.n_blocks : dim / 4;
        if (!Number.isInteger(dim) || dim <= 0 || dim % 4 !== 0) {
            throw new Error('packed-d4 manifest has an invalid dim');
        }
        if (!Number.isInteger(bits) || bits < 2 || bits > 8) {
            throw new Error('packed-d4 manifest has invalid bits');
        }
        if (!Number.isInteger(blocks) || blocks !== dim / 4) {
            throw new Error('packed-d4 manifest n_blocks does not match dim');
        }
        if (
            !manifest.center || manifest.center.length !== dim ||
            !manifest.scale || manifest.scale.length !== blocks
        ) {
            throw new Error('packed-d4 manifest is missing decode parameters');
        }
        const nbytes = Math.ceil((dim * bits) / 8);
        if (manifest.code_nbytes != null && manifest.code_nbytes !== nbytes) {
            throw new Error(
                `packed-d4 manifest declares code_nbytes=${manifest.code_nbytes} but encodes ${nbytes}`
            );
        }
        return {
            codec: 'packed-d4', dim, bits, blocks,
            center: manifest.center, scale: manifest.scale,
            limit: (1 << (bits - 1)) - 1,
            mask: (1 << bits) - 1,
            offset: manifest.offset != null ? manifest.offset : 1 << (bits - 1),
            nbytes,
        };
    }

    function e8CodecFromManifest(manifest) {
        const dim = manifest.dim;
        const baseBits = manifest.base_bits;
        const residualBits = manifest.residual_bits;
        const baseNbytes = manifest.base_nbytes;
        const residualNbytes = manifest.residual_nbytes;
        if (
            baseBits == null || residualBits == null || baseNbytes == null ||
            residualNbytes == null || manifest.base_offset == null ||
            manifest.residual_offset == null || !manifest.base_center ||
            !manifest.base_scale
        ) {
            throw new Error('packed-residual-e8 manifest is missing decode parameters');
        }
        if (!Number.isInteger(dim) || dim <= 0 || dim % 8 !== 0) {
            throw new Error('packed-residual-e8 manifest has an invalid dim');
        }
        if (!Number.isInteger(baseBits) || baseBits < 2 || baseBits > 8 ||
            !Number.isInteger(residualBits) || residualBits < 2 || residualBits > 8) {
            throw new Error('packed-residual-e8 manifest has invalid bits');
        }
        const blocks = dim / 8;
        if (manifest.n_blocks != null && manifest.n_blocks !== blocks) {
            throw new Error('packed-residual-e8 manifest n_blocks does not match dim');
        }
        const expectedBaseNbytes = Math.ceil((blocks * (baseBits * 8 + 1)) / 8);
        const expectedResidualNbytes = Math.ceil((dim * residualBits) / 8);
        if (baseNbytes !== expectedBaseNbytes || residualNbytes !== expectedResidualNbytes) {
            throw new Error('packed-residual-e8 manifest has an invalid code width');
        }
        if (
            manifest.base_center.length !== dim ||
            manifest.base_scale.length !== blocks
        ) {
            throw new Error('packed-residual-e8 manifest has invalid decode parameters');
        }
        const nbytes = baseNbytes + residualNbytes + 4;
        if (manifest.code_nbytes != null && manifest.code_nbytes !== nbytes) {
            throw new Error(
                `packed-residual-e8 manifest declares code_nbytes=${manifest.code_nbytes} but encodes ${nbytes}`
            );
        }
        return {
            codec: 'packed-residual-e8', dim, blocks, baseBits, residualBits,
            baseNbytes, residualNbytes,
            nbytes,
            baseOffset: manifest.base_offset, residualOffset: manifest.residual_offset,
            limit: (1 << (baseBits - 1)) - 1,
            residualLimit: (1 << (residualBits - 1)) - 1,
            baseMask: (1 << baseBits) - 1, residualMask: (1 << residualBits) - 1,
            baseCenter: manifest.base_center, baseScale: manifest.base_scale,
        };
    }

    function scalarInt8CodecFromManifest(manifest) {
        const dim = Number(manifest.dim);
        if (!Number.isInteger(dim) || dim <= 0) throw new Error('scalar-int8 dim must be positive');
        if (manifest.code_nbytes != null && Number(manifest.code_nbytes) !== dim) {
            throw new Error('scalar-int8 manifest declares the wrong code width');
        }
        const center = Float64Array.from(manifest.center || []);
        const scale = Float64Array.from(manifest.scale || []);
        if (center.length !== dim || scale.length !== dim) {
            throw new Error('scalar-int8 manifest has invalid fit arrays');
        }
        return {
            codec: 'scalar-int8', dim, bits: 8, nbytes: dim,
            limit: 127, offset: 128, center, scale,
        };
    }

    function fitScalarInt8(train, dim) {
        if (!Number.isInteger(dim) || dim <= 0) throw new Error('dim must be positive');
        if (!train.length) throw new Error('cannot fit a codec on an empty corpus');
        const center = new Float64Array(dim);
        const scale = new Float64Array(dim);
        for (const vector of train) {
            if (vector.length !== dim) throw new Error('wrong vector dimension');
            for (let index = 0; index < dim; index += 1) {
                const value = Number(vector[index]);
                if (!Number.isFinite(value)) throw new Error('codec input must be finite');
                center[index] += value / train.length;
            }
        }
        declareCenter(center);
        for (let index = 0; index < dim; index += 1) {
            let maxAbs = 0;
            for (const vector of train) {
                maxAbs = Math.max(maxAbs, Math.abs(Number(vector[index]) - center[index]));
            }
            scale[index] = declareScale(Math.max(maxAbs / 127, 1e-12));
        }
        return {
            codec: 'scalar-int8', dim, bits: 8, nbytes: dim,
            limit: 127, offset: 128, center, scale,
        };
    }

    function encodeScalarInt8(codec, vector) {
        if (vector.length !== codec.dim) throw new Error('wrong vector dimension');
        const code = new Uint8Array(codec.nbytes);
        for (let index = 0; index < codec.dim; index += 1) {
            const value = Number(vector[index]);
            if (!Number.isFinite(value)) throw new Error('codec input must be finite');
            const unit = roundEven((value - codec.center[index]) / codec.scale[index]);
            code[index] = Math.max(-codec.limit, Math.min(codec.limit, unit)) + codec.offset;
        }
        return code;
    }

    function decodeScalarInt8Into(codec, code, out, offset = 0) {
        if (code.length !== codec.nbytes) throw new Error('wrong scalar-int8 code width');
        for (let index = 0; index < codec.dim; index += 1) {
            out[offset + index] =
                (code[index] - codec.offset) * codec.scale[index] + codec.center[index];
        }
        return out;
    }

    function decodeScalarInt8(codec, code) {
        return decodeScalarInt8Into(codec, code, new Float64Array(codec.dim), 0);
    }

    return {
        CRC_TABLE,
        crc32,
        roundEven,
        xorshift32,
        hadamardBlockSize,
        hadamardSigns,
        fwht,
        blockFwht,
        hadamardForward,
        hadamardInverse,
        nearestD4,
        nearestD8,
        nearestE8,
        writeBits,
        readBits,
        fitCommon,
        declareCenter,
        declareScale,
        fitD4,
        fitE8,
        fitE8HP,
        fitE8E8,
        fitScalarInt8,
        encodeD4,
        decodeD4,
        decodeD4Into,
        encodeE8,
        decodeE8,
        decodeE8Into,
        encodeScalarInt8,
        decodeScalarInt8,
        decodeScalarInt8Into,
        d4CodecFromManifest,
        e8BaseCodecFromManifest,
        e8CodecFromManifest,
        scalarInt8CodecFromManifest,
        encodeE8Base,
        decodeE8Base,
        decodeE8BaseInto,
        e8HPCodecFromManifest,
        e8E8CodecFromManifest,
        encodeE8HP,
        decodeE8HP,
        decodeE8HPInto,
        encodeE8E8,
        decodeE8E8,
        decodeE8E8Into,
    };
});
