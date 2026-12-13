import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(import.meta.dirname, '..');
const { PayloadIndex, candidateKeys } = require(
    path.join(ROOT, 'integrations/vant/lib/payload-index.js')
);
const { compileWhere } = require(
    path.join(ROOT, 'integrations/vant/lib/payload-filter.js')
);

const KEYS = ['a', 'b', 'c', 'd', 'e', 'f'];
const PAYLOADS = [
    { bucket: 1, i: 0, source: 'a', nested: { x: [1, true] } },
    { bucket: 1, i: 1, source: 'b', nested: { x: [1, true] } },
    { bucket: 2, i: 2, source: 'a' },
    { bucket: 2, i: 3, source: 'b', nested: { x: [2, false] } },
    { bucket: 3, i: 4, source: 'a' },
    { bucket: 3, i: 5, source: 'b' }
];

test('candidate sets cover every matching record', () => {
    const index = new PayloadIndex(KEYS, PAYLOADS);
    const cases = [
        { bucket: 1 },
        { bucket: 1.0 },
        { bucket: true },
        { bucket: { $ne: 1 } },
        { bucket: { $in: [1, 3] } },
        { bucket: { $nin: [1, 3] } },
        { i: { $gt: 2 } },
        { i: { $gte: 2 } },
        { i: { $lt: 3 } },
        { i: { $lte: 3 } },
        { source: { $gte: 'b' } },
        { bucket: { $exists: false } },
        { nested: { x: [1, true] } },
        { $and: [{ bucket: 1 }, { i: { $gte: 1 } }] },
        { $or: [{ bucket: 1 }, { i: { $gte: 4 } }] }
    ];
    for (const where of cases) {
        const predicate = compileWhere(where);
        const expected = new Set(KEYS.filter((key, position) => predicate(PAYLOADS[position])));
        const candidates = candidateKeys(where, index);
        assert.notEqual(candidates, null, JSON.stringify(where));
        for (const key of expected) {
            assert.ok(candidates.has(key), `${JSON.stringify(where)} missed ${key}`);
        }
        for (const key of candidates) {
            assert.ok(KEYS.includes(key));
        }
    }
});

test('candidate sets stay exact for duplicate ordered values', () => {
    const index = new PayloadIndex(KEYS, PAYLOADS);
    assert.deepEqual(
        [...candidateKeys({ bucket: 1 }, index)].sort(),
        ['a', 'b']
    );
    assert.deepEqual(
        [...candidateKeys({ i: { $gt: 4 } }, index)].sort(),
        ['f']
    );
    assert.deepEqual(
        [...candidateKeys({ bucket: { $exists: false } }, index)].sort(),
        []
    );
});

test('unsupported and empty combinators fall back or stay empty', () => {
    const index = new PayloadIndex(KEYS, PAYLOADS);
    assert.equal(candidateKeys({ i: { $gt: true } }, index), null);
    assert.equal(candidateKeys({ $and: [] }, index), null);
    assert.deepEqual([...candidateKeys({ $or: [] }, index)], []);
    assert.equal(candidateKeys({ $or: [{ bucket: 1 }, { i: { $gt: true } }] }, index), null);
});

test('canonical equality matches JSON filter equality', () => {
    const index = new PayloadIndex(KEYS, PAYLOADS);
    assert.deepEqual([...candidateKeys({ bucket: 1.0 }, index)].sort(), ['a', 'b']);
    assert.deepEqual([...candidateKeys({ bucket: true }, index)].sort(), []);
    assert.deepEqual(
        [...candidateKeys({ nested: { x: [1, true] } }, index)].sort(),
        ['a', 'b']
    );
});
