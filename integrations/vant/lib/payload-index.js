'use strict';

/**
 * Read-only payload index for Node filter searches.
 *
 * Mirrors `mycelium/payload_index.py` for the scalar and ordered operators the
 * Node CLI accepts. The index only supplies a conservative candidate set; the
 * compiled predicate still runs before a result is returned.
 */

const COMPARISONS = new Set(['$gt', '$gte', '$lt', '$lte']);
const UTF8_DECODER = new TextDecoder('utf-8', { fatal: true });

function isObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function canonical(value) {
    if (value === null) return 'n';
    if (typeof value === 'boolean') return value ? 'b:1' : 'b:0';
    if (typeof value === 'number') {
        if (Object.is(value, -0)) return 'd:0';
        return `d:${String(value)}`;
    }
    if (typeof value === 'string') return `s:${JSON.stringify(value)}`;
    if (Array.isArray(value)) {
        return `l:[${value.map((item) => canonical(item)).join(',')}]`;
    }
    if (isObject(value)) {
        return `o:{${Object.keys(value)
            .sort()
            .map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`)
            .join(',')}}`;
    }
    return `x:${String(value)}`;
}

function compareEntries(left, right) {
    if (left[0] < right[0]) return -1;
    if (left[0] > right[0]) return 1;
    return left[1] < right[1] ? -1 : left[1] > right[1] ? 1 : 0;
}

function lowerBound(values, operand) {
    let low = 0;
    let high = values.length;
    while (low < high) {
        const middle = (low + high) >> 1;
        if (values[middle] < operand) low = middle + 1;
        else high = middle;
    }
    return low;
}

function upperBound(values, operand) {
    let low = 0;
    let high = values.length;
    while (low < high) {
        const middle = (low + high) >> 1;
        if (values[middle] <= operand) low = middle + 1;
        else high = middle;
    }
    return low;
}

function orderedKind(value) {
    if (typeof value === 'number') return 'number';
    if (typeof value === 'string') return 'string';
    return null;
}

class PayloadIndex {
    constructor(keys, payloads) {
        this.keys = new Set(keys);
        this.values = new Map();
        this.existsFields = new Map();
        this.orderedFields = new Map();
        keys.forEach((key, index) => {
            const payload = payloads[index];
            if (!isObject(payload)) return;
            for (const [field, value] of Object.entries(payload)) {
                if (!this.values.has(field)) this.values.set(field, new Map());
                const postings = this.values.get(field);
                const encoded = canonical(value);
                if (!postings.has(encoded)) postings.set(encoded, new Set());
                postings.get(encoded).add(key);
                if (!this.existsFields.has(field)) this.existsFields.set(field, new Set());
                this.existsFields.get(field).add(key);
                const kind = orderedKind(value);
                if (kind === null) continue;
                if (!this.orderedFields.has(field)) this.orderedFields.set(field, new Map());
                const kinds = this.orderedFields.get(field);
                if (!kinds.has(kind)) kinds.set(kind, []);
                kinds.get(kind).push([value, key]);
            }
        });
        for (const kinds of this.orderedFields.values()) {
            for (const entries of kinds.values()) entries.sort(compareEntries);
        }
    }

    allKeys() {
        return new Set(this.keys);
    }

    lookup(field, value) {
        const postings = this.values.get(field);
        return new Set(postings ? postings.get(canonical(value)) || [] : []);
    }

    exists(field) {
        return new Set(this.existsFields.get(field) || []);
    }

    ordered(field, operator, operand) {
        if (
            typeof operand === 'boolean' ||
            (typeof operand !== 'number' && typeof operand !== 'string')
        ) {
            return null;
        }
        if (typeof operand === 'number' && !Number.isFinite(operand)) return null;
        const kind = orderedKind(operand);
        const kinds = this.orderedFields.get(field);
        const entries = kinds ? kinds.get(kind) || [] : [];
        const values = entries.map((entry) => entry[0]);
        let start;
        let end;
        if (operator === '$gt') {
            start = upperBound(values, operand);
            end = values.length;
        } else if (operator === '$gte') {
            start = lowerBound(values, operand);
            end = values.length;
        } else if (operator === '$lt') {
            start = 0;
            end = lowerBound(values, operand);
        } else if (operator === '$lte') {
            start = 0;
            end = upperBound(values, operand);
        } else {
            return null;
        }
        return new Set(entries.slice(start, end).map((entry) => entry[1]));
    }

    stats() {
        let values = 0;
        let postings = 0;
        for (const field of this.values.values()) {
            values += field.size;
            for (const posting of field.values()) postings += posting.size;
        }
        return {
            keys: this.keys.size,
            fields: this.values.size,
            values,
            postings
        };
    }
}

function intersect(sets) {
    if (!sets.length) return null;
    let result = new Set(sets[0]);
    for (let index = 1; index < sets.length; index += 1) {
        result = new Set([...result].filter((key) => sets[index].has(key)));
    }
    return result;
}

function fieldCandidates(index, field, expected) {
    if (isObject(expected)) {
        const operators = Object.keys(expected).filter((key) => key.startsWith('$'));
        if (operators.length) {
            const checks = [];
            for (const [operator, operand] of Object.entries(expected)) {
                if (operator === '$eq') {
                    checks.push(index.lookup(field, operand));
                } else if (operator === '$in') {
                    if (!Array.isArray(operand)) return null;
                    const union = new Set();
                    for (const item of operand) {
                        for (const key of index.lookup(field, item)) union.add(key);
                    }
                    checks.push(union);
                } else if (operator === '$exists') {
                    if (typeof operand !== 'boolean') return null;
                    checks.push(
                        operand
                            ? index.exists(field)
                            : new Set([...index.allKeys()].filter((key) => !index.exists(field).has(key)))
                    );
                } else if (operator === '$ne') {
                    checks.push(
                        new Set([...index.exists(field)].filter((key) => !index.lookup(field, operand).has(key)))
                    );
                } else if (operator === '$nin') {
                    if (!Array.isArray(operand)) return null;
                    const excluded = new Set();
                    for (const item of operand) {
                        for (const key of index.lookup(field, item)) excluded.add(key);
                    }
                    checks.push(
                        new Set([...index.exists(field)].filter((key) => !excluded.has(key)))
                    );
                } else if (COMPARISONS.has(operator)) {
                    const candidates = index.ordered(field, operator, operand);
                    if (candidates === null) return null;
                    checks.push(candidates);
                } else {
                    return null;
                }
            }
            return intersect(checks);
        }
    }
    return index.lookup(field, expected);
}

function nodeCandidates(index, where) {
    const checks = [];
    for (const [key, value] of Object.entries(where)) {
        if (key === '$and') {
            if (!Array.isArray(value)) return null;
            let candidates = index.allKeys();
            let restricted = false;
            for (const child of value) {
                if (!isObject(child)) return null;
                const childCandidates = nodeCandidates(index, child);
                if (childCandidates !== null) {
                    candidates = new Set([...candidates].filter((item) => childCandidates.has(item)));
                    restricted = true;
                }
            }
            if (!restricted) return null;
            checks.push(candidates);
        } else if (key === '$or') {
            if (!Array.isArray(value)) return null;
            const union = new Set();
            for (const child of value) {
                if (!isObject(child)) return null;
                const childCandidates = nodeCandidates(index, child);
                if (childCandidates === null) return null;
                for (const item of childCandidates) union.add(item);
            }
            checks.push(union);
        } else if (!key.startsWith('$')) {
            const candidates = fieldCandidates(index, key, value);
            if (candidates !== null) checks.push(candidates);
        } else {
            return null;
        }
    }
    return intersect(checks);
}

function candidateKeys(where, index) {
    if (!isObject(where)) return null;
    return nodeCandidates(index, where);
}


function readBigVarint(data, offset) {
    let value = 0n;
    let shift = 0n;
    while (offset < data.length) {
        const byte = data[offset];
        offset += 1;
        value |= BigInt(byte & 0x7f) << shift;
        if (!(byte & 0x80)) return [value, offset];
        shift += 7n;
        if (shift > 1024n) break;
    }
    throw new Error('truncated payload index varint');
}

function readVarint(data, offset) {
    let value;
    [value, offset] = readBigVarint(data, offset);
    if (value > BigInt(Number.MAX_SAFE_INTEGER)) {
        throw new Error('payload index varint is too large');
    }
    return [Number(value), offset];
}

function readText(data, offset) {
    let length;
    [length, offset] = readVarint(data, offset);
    const end = offset + length;
    if (end > data.length) throw new Error('truncated payload index text');
    let text;
    try {
        text = UTF8_DECODER.decode(data.subarray(offset, end));
    } catch {
        throw new Error('payload index text is not UTF-8');
    }
    return [text, end];
}

function decodeCanonical(data, offset) {
    if (offset >= data.length) throw new Error('truncated payload index value');
    const kind = data[offset];
    offset += 1;
    if (kind === 0) return [null, offset];
    if (kind === 1) return [false, offset];
    if (kind === 2) return [true, offset];
    if (kind === 3) {
        let encoded;
        [encoded, offset] = readBigVarint(data, offset);
        const decoded = (encoded >> 1n) ^ -(encoded & 1n);
        return [Number(decoded), offset];
    }
    if (kind === 4) {
        const end = offset + 8;
        if (end > data.length) throw new Error('truncated payload index float');
        const value = data.readDoubleLE ? data.readDoubleLE(offset) : new DataView(
            data.buffer, data.byteOffset + offset, 8
        ).getFloat64(0, true);
        return [value, end];
    }
    if (kind === 5) {
        let text;
        [text, offset] = readText(data, offset);
        const value = Number(text);
        return [Number.isFinite(value) ? value : text, offset];
    }
    if (kind === 6) {
        let text;
        [text, offset] = readText(data, offset);
        return [text, offset];
    }
    if (kind === 7) {
        let count;
        [count, offset] = readVarint(data, offset);
        if (count > data.length) throw new Error('payload index list is too large');
        const values = [];
        for (let index = 0; index < count; index += 1) {
            let value;
            [value, offset] = decodeCanonical(data, offset);
            values.push(value);
        }
        return [values, offset];
    }
    if (kind === 8) {
        let count;
        [count, offset] = readVarint(data, offset);
        if (count > data.length) throw new Error('payload index object is too large');
        const value = {};
        for (let index = 0; index < count; index += 1) {
            let key;
            [key, offset] = readText(data, offset);
            let item;
            [item, offset] = decodeCanonical(data, offset);
            if (key === '__proto__') {
                Object.defineProperty(value, key, {
                    value: item,
                    enumerable: true,
                    configurable: true,
                    writable: true
                });
            } else {
                value[key] = item;
            }
        }
        return [value, offset];
    }
    if (kind === 9) {
        let text;
        [text, offset] = readText(data, offset);
        return [text, offset];
    }
    throw new Error(`unknown payload index value kind: ${kind}`);
}

PayloadIndex.fromBinary = function fromBinary(keys, data) {
    if (!Buffer.isBuffer(data)) data = Buffer.from(data);
    if (data.subarray(0, 4).toString('utf8') !== 'MYPI') {
        throw new Error('not a binary payload index state');
    }
    let offset = 4;
    if (offset >= data.length) throw new Error('truncated payload index version');
    if (data[offset] !== 1) {
        throw new Error(`unsupported payload index version: ${data[offset]}`);
    }
    offset += 1;
    if (offset + 32 > data.length) throw new Error('truncated payload index digest');
    offset += 32;
    if (new Set(keys).size !== keys.length) {
        throw new Error('payload index keys must be unique');
    }
    let fieldCount;
    [fieldCount, offset] = readVarint(data, offset);
    if (fieldCount > data.length) throw new Error('payload index field count is too large');
    const index = new PayloadIndex(keys, []);
    const seenFields = new Set();
    for (let fieldIndex = 0; fieldIndex < fieldCount; fieldIndex += 1) {
        let field;
        [field, offset] = readText(data, offset);
        if (seenFields.has(field)) {
            throw new Error('duplicate payload index field');
        }
        seenFields.add(field);
        let valueCount;
        [valueCount, offset] = readVarint(data, offset);
        if (valueCount > data.length) throw new Error('payload index value count is too large');
        const seenValues = new Set();
        for (let valueIndex = 0; valueIndex < valueCount; valueIndex += 1) {
            let value;
            [value, offset] = decodeCanonical(data, offset);
            let keyCount;
            [keyCount, offset] = readVarint(data, offset);
            if (keyCount > data.length) throw new Error('payload index key count is too large');
            const posting = new Set();
            for (let keyIndex = 0; keyIndex < keyCount; keyIndex += 1) {
                let position;
                [position, offset] = readVarint(data, offset);
                if (position >= keys.length) {
                    throw new Error('payload index key index is out of range');
                }
                posting.add(keys[position]);
            }
            if (!posting.size) continue;
            const encoded = canonical(value);
            if (seenValues.has(encoded)) {
                throw new Error('duplicate payload index value');
            }
            seenValues.add(encoded);
            index._insert(field, value, posting);
        }
    }
    if (offset !== data.length) throw new Error('payload index has trailing bytes');
    for (const kinds of index.orderedFields.values()) {
        for (const entries of kinds.values()) entries.sort(compareEntries);
    }
    return index;
};

PayloadIndex.prototype._insert = function insert(field, value, posting) {
    if (!this.values.has(field)) this.values.set(field, new Map());
    const values = this.values.get(field);
    const encoded = canonical(value);
    if (!values.has(encoded)) values.set(encoded, new Set());
    const target = values.get(encoded);
    for (const key of posting) target.add(key);
    if (!this.existsFields.has(field)) this.existsFields.set(field, new Set());
    const exists = this.existsFields.get(field);
    for (const key of posting) exists.add(key);
    const kind = orderedKind(value);
    if (kind === null) return;
    if (!this.orderedFields.has(field)) this.orderedFields.set(field, new Map());
    const kinds = this.orderedFields.get(field);
    if (!kinds.has(kind)) kinds.set(kind, []);
    for (const key of posting) kinds.get(kind).push([value, key]);
};

module.exports = {
    PayloadIndex,
    candidateKeys,
    canonical
};
