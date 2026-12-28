#!/usr/bin/env node
/**
 * Mycelium DB CLI for Node.
 *
 * Reads `MYCS1`/`MYCS2`/`MYCS3`/`MYCS4` portable snapshots and writes `MYCS3`
 * snapshots through the existing `mycelium-snapshot` reader/writer, and reads
 * portable shard exports through `sharded-snapshot`. Writes are single-snapshot
 * only and use a full save.
 *
 *   mycelium-db init FILE --dim N [--codec CODEC] [--file BATCH] [--json]
 *   mycelium-db compact FILE [--json]
 *   mycelium-db inspect FILE [--json]
 *   mycelium-db get FILE --key KEY [--json]
 *   mycelium-db get-many FILE --keys JSON [--json]
 *   mycelium-db search FILE|DIR --vector JSON [--k N] [--where JSON] [--json]
 *   mycelium-db scan FILE|DIR [--prefix P] [--where JSON] [--limit N]
 *       [--start KEY] [--end KEY] [--after KEY] [--before KEY]
 *       [--reverse] [--vectors] [--json]
 *   mycelium-db count FILE [--where JSON] [--prefix P]
 *       [--start KEY] [--end KEY] [--after KEY] [--before KEY] [--json]
 *   mycelium-db update-where FILE --where JSON (--payload JSON | --merge-payload JSON)
 *       [--json]
 *   mycelium-db update-range FILE [--start KEY] [--end KEY]
 *       (--payload JSON | --merge-payload JSON) [--json]
 *   mycelium-db delete-where FILE --where JSON [--json]
 *   mycelium-db delete-range FILE [--start KEY] [--end KEY] [--json]
 *   mycelium-db put FILE --key KEY --vector JSON [--payload JSON] [--json]
 *   mycelium-db put-many FILE --file BATCH [--json]
 *   mycelium-db batch FILE --file OPS [--json]
 *   mycelium-db update FILE --key KEY [--vector JSON] [--payload JSON]
 *       [--merge-payload JSON] [--create] [--json]
 *   mycelium-db delete FILE --key KEY [--json]
 *   mycelium-db delete-many FILE --keys JSON [--json]
 *   mycelium-db delete-prefix FILE --prefix P [--limit N] [--json]
 *   mycelium-db clear FILE [--json]
 *   mycelium-db compare-and-set FILE --key KEY --vector JSON [--payload JSON]
 *       [--expected-payload JSON] [--expected-vector JSON] [--create] [--json]
 *   mycelium-db delete-if FILE --key KEY [--expected-payload JSON]
 *       [--expected-vector JSON] [--json]
 *   mycelium-db verify FILE [--json]
 *   mycelium-db inspect-shards DIR [--json]
 *   mycelium-db doctor [--url URL] [--token TOKEN] [--collection NAME] [--json]
 *   mycelium-db --help
 *   mycelium-db --version
 *
 * `search --k` defaults to 5. Exit codes: 0 ok, 2 usage/validation,
 * 3 missing/not found, 5 integrity or unexpected failure.
 */
'use strict';

const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot, writableCodec, compareKeys } = require('../lib/mycelium-snapshot');
const { ShardedSnapshot } = require('../lib/sharded-snapshot');
const { compileWhere, deepEqual } = require('../lib/payload-filter');
const { PayloadIndex, candidateKeys } = require('../lib/payload-index');
const { version: PACKAGE_VERSION } = require('../../../package.json');

const EXIT_OK = 0;
const EXIT_USAGE = 2;
const EXIT_MISSING = 3;
const EXIT_INTEGRITY = 5;

const CODECS = new Set([
    'packed-residual-e8',
    'packed-e8',
    'packed-d4',
    'scalar-int8',
    'packed-residual-e8-hp',
    'packed-residual-e8-e8'
]);
const USAGE = `mycelium-db - portable MYCS snapshot CLI

usage:
  mycelium-db init FILE --dim N [--codec CODEC] [--file BATCH] [--json]
  mycelium-db compact FILE [--json]
  mycelium-db inspect FILE [--json]
  mycelium-db get FILE --key KEY [--json]
  mycelium-db get-many FILE --keys JSON [--json]
  mycelium-db search FILE|DIR --vector JSON [--k N] [--where JSON] [--json]
  mycelium-db scan FILE|DIR [--prefix P] [--where JSON] [--limit N]
      [--start KEY] [--end KEY] [--after KEY] [--before KEY]
      [--reverse] [--vectors] [--json]
  mycelium-db count FILE [--where JSON] [--prefix P]
      [--start KEY] [--end KEY] [--after KEY] [--before KEY] [--json]
  mycelium-db update-where FILE --where JSON (--payload JSON | --merge-payload JSON)
      [--json]
  mycelium-db update-range FILE [--start KEY] [--end KEY]
      (--payload JSON | --merge-payload JSON) [--json]
  mycelium-db delete-where FILE --where JSON [--json]
  mycelium-db delete-range FILE [--start KEY] [--end KEY] [--json]
  mycelium-db put FILE --key KEY --vector JSON [--payload JSON] [--json]
  mycelium-db put-many FILE --file BATCH [--json]
  mycelium-db batch FILE --file OPS [--json]
  mycelium-db update FILE --key KEY [--vector JSON] [--payload JSON]
      [--merge-payload JSON] [--create] [--json]
  mycelium-db delete FILE --key KEY [--json]
  mycelium-db delete-many FILE --keys JSON [--json]
  mycelium-db delete-prefix FILE --prefix P [--limit N] [--json]
  mycelium-db clear FILE [--json]
  mycelium-db compare-and-set FILE --key KEY --vector JSON [--payload JSON]
      [--expected-payload JSON] [--expected-vector JSON] [--create] [--json]
  mycelium-db delete-if FILE --key KEY [--expected-payload JSON]
      [--expected-vector JSON] [--json]
  mycelium-db verify FILE [--json]
  mycelium-db inspect-shards DIR [--json]
  mycelium-db doctor [--url URL] [--token TOKEN] [--collection NAME] [--json]
  mycelium-db --help
  mycelium-db --version

search --k defaults to 5. Exit codes: 0 ok, 2 usage/validation,
3 missing/not found, 5 integrity or unexpected failure.
Docs: https://docs.creadev.org/mycelium/cli`;

class CliError extends Error {
    constructor(exitCode, message) {
        super(message);
        this.exitCode = exitCode;
    }
}

function usageError(message) {
    return new CliError(EXIT_USAGE, message);
}

function parseArgs(argv) {
    const options = {
        json: false,
        help: false,
        version: false,
        vector: undefined,
        k: undefined,
        where: undefined,
        prefix: undefined,
        limit: undefined,
        after: undefined,
        before: undefined,
        start: undefined,
        end: undefined,
        key: undefined,
        keys: undefined,
        payload: undefined,
        file: undefined,
        dim: undefined,
        codec: undefined,
        expectedPayload: undefined,
        expectedVector: undefined,
        mergePayload: undefined,
        url: undefined,
        token: undefined,
        collection: undefined,
        reverse: false,
        vectors: false,
        create: false,
        positional: []
    };
    for (let index = 0; index < argv.length; index += 1) {
        const arg = argv[index];
        if (arg === '--json') {
            options.json = true;
        } else if (arg === '--help' || arg === '-h') {
            options.help = true;
        } else if (arg === '--version') {
            options.version = true;
        } else if (arg === '--reverse' || arg === '--vectors' || arg === '--create') {
            options[arg.slice(2)] = true;
        } else if (
            arg === '--vector' ||
            arg === '--k' ||
            arg === '--where' ||
            arg === '--prefix' ||
            arg === '--limit' ||
            arg === '--after' ||
            arg === '--before' ||
            arg === '--start' ||
            arg === '--end' ||
            arg === '--key' ||
            arg === '--keys' ||
            arg === '--payload' ||
            arg === '--file' ||
            arg === '--dim' ||
            arg === '--codec' ||
            arg === '--expected-payload' ||
            arg === '--expected-vector' ||
            arg === '--merge-payload' ||
            arg === '--url' ||
            arg === '--token' ||
            arg === '--collection'
        ) {
            const value = argv[index + 1];
            if (value === undefined || value.startsWith('--')) {
                throw usageError(`${arg} needs a value`);
            }
            const name = arg
                .slice(2)
                .replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
            options[name] = value;
            index += 1;
        } else if (arg.startsWith('--vector=')) {
            options.vector = arg.slice('--vector='.length);
        } else if (arg.startsWith('--k=')) {
            options.k = arg.slice('--k='.length);
        } else if (arg.startsWith('--where=')) {
            options.where = arg.slice('--where='.length);
        } else if (arg.startsWith('--prefix=')) {
            options.prefix = arg.slice('--prefix='.length);
        } else if (arg.startsWith('--limit=')) {
            options.limit = arg.slice('--limit='.length);
        } else if (arg.startsWith('--after=')) {
            options.after = arg.slice('--after='.length);
        } else if (arg.startsWith('--before=')) {
            options.before = arg.slice('--before='.length);
        } else if (arg.startsWith('--start=')) {
            options.start = arg.slice('--start='.length);
        } else if (arg.startsWith('--end=')) {
            options.end = arg.slice('--end='.length);
        } else if (arg.startsWith('--key=')) {
            options.key = arg.slice('--key='.length);
        } else if (arg.startsWith('--keys=')) {
            options.keys = arg.slice('--keys='.length);
        } else if (arg.startsWith('--payload=')) {
            options.payload = arg.slice('--payload='.length);
        } else if (arg.startsWith('--file=')) {
            options.file = arg.slice('--file='.length);
        } else if (arg.startsWith('--dim=')) {
            options.dim = arg.slice('--dim='.length);
        } else if (arg.startsWith('--codec=')) {
            options.codec = arg.slice('--codec='.length);
        } else if (arg.startsWith('--expected-payload=')) {
            options.expectedPayload = arg.slice('--expected-payload='.length);
        } else if (arg.startsWith('--expected-vector=')) {
            options.expectedVector = arg.slice('--expected-vector='.length);
        } else if (arg.startsWith('--merge-payload=')) {
            options.mergePayload = arg.slice('--merge-payload='.length);
        } else if (arg.startsWith('--')) {
            throw usageError(`unknown option: ${arg}`);
        } else {
            options.positional.push(arg);
        }
    }
    return options;
}

function parseVector(raw) {
    if (raw === undefined) throw usageError('search needs --vector JSON');
    let value;
    try {
        value = JSON.parse(raw);
    } catch (error) {
        throw usageError(`--vector is not valid JSON: ${error.message}`);
    }
    if (!Array.isArray(value) || value.length === 0) {
        throw usageError('--vector must be a non-empty JSON array');
    }
    if (!value.every((entry) => typeof entry === 'number' && Number.isFinite(entry))) {
        throw usageError('--vector must contain only finite numbers');
    }
    return value;
}

function parseTopK(raw) {
    if (raw === undefined) return 5;
    const value = Number(raw);
    if (!Number.isInteger(value) || value < 1) {
        throw usageError(`--k must be a positive integer, got ${raw}`);
    }
    return value;
}

function parseLimit(raw) {
    if (raw === undefined) return 100;
    const value = Number(raw);
    if (!Number.isInteger(value) || value < 1) {
        throw usageError(`--limit must be a positive integer, got ${raw}`);
    }
    return value;
}

function parseOptionalLimit(raw) {
    if (raw === undefined) return undefined;
    const value = Number(raw);
    if (!Number.isInteger(value) || value < 1) {
        throw usageError(`--limit must be a positive integer, got ${raw}`);
    }
    return value;
}

function scanOptions(options) {
    return {
        prefix: options.prefix,
        where: parseWhere(options.where),
        limit: parseLimit(options.limit),
        after: options.after,
        before: options.before,
        start: options.start,
        end: options.end,
        reverse: Boolean(options.reverse),
        vectors: Boolean(options.vectors)
    };
}

function parseDim(raw) {
    if (raw === undefined) throw usageError('init needs --dim N');
    const dim = Number(raw);
    if (!Number.isInteger(dim) || dim < 1) {
        throw usageError('--dim must be a positive integer');
    }
    return dim;
}

function parseWhere(raw) {
    if (raw === undefined) return { spec: null, predicate: null };
    let spec;
    try {
        spec = JSON.parse(raw);
    } catch (error) {
        throw usageError(`--where is not valid JSON: ${error.message}`);
    }
    let predicate;
    try {
        predicate = compileWhere(spec);
    } catch (error) {
        throw usageError(`--where: ${error.message}`);
    }
    return { spec, predicate };
}

function loadFailure(error, target) {
    if (error instanceof CliError) return error;
    if (error && (error.code === 'ENOENT' || error.code === 'ENOTDIR')) {
        return new CliError(EXIT_MISSING, `not found: ${error.path || target}`);
    }
    if (error && error.code === 'EISDIR') {
        return new CliError(EXIT_USAGE, `not a file: ${target}`);
    }
    if (error && error.code === 'EACCES') {
        return new CliError(EXIT_USAGE, `permission denied: ${target}`);
    }
    return new CliError(EXIT_INTEGRITY, `${target}: ${error.message}`);
}

async function loadSnapshot(file) {
    try {
        return await MyceliumSnapshot.load(file);
    } catch (error) {
        throw loadFailure(error, file);
    }
}

function validateSnapshotMetadata(snapshot, file) {
    const problems = [];
    if (!Number.isInteger(snapshot.count) || snapshot.count < 0) {
        problems.push(`count is not a non-negative integer: ${snapshot.count}`);
    }
    if (!Number.isInteger(snapshot.dim) || snapshot.dim < 1) {
        problems.push(`dim is not a positive integer: ${snapshot.dim}`);
    }
    if (!CODECS.has(snapshot.codec)) {
        problems.push(`unsupported codec: ${snapshot.codec}`);
    }
    if (!Number.isInteger(snapshot.codeNbytes) || snapshot.codeNbytes < 1) {
        problems.push(`code_nbytes is not a positive integer: ${snapshot.codeNbytes}`);
    }
    if (!Array.isArray(snapshot.keys) || snapshot.keys.length !== snapshot.count) {
        problems.push(
            `keys length ${Array.isArray(snapshot.keys) ? snapshot.keys.length : '?'} ` +
                `does not match count ${snapshot.count}`
        );
    }
    if (!Array.isArray(snapshot.payloads) || snapshot.payloads.length !== snapshot.count) {
        problems.push(
            `payloads length ${Array.isArray(snapshot.payloads) ? snapshot.payloads.length : '?'} ` +
                `does not match count ${snapshot.count}`
        );
    }
    if (snapshot.codes && snapshot.codes.length !== snapshot.count * snapshot.codeNbytes) {
        problems.push(
            `codes length ${snapshot.codes.length} does not match ` +
                `${snapshot.count} x ${snapshot.codeNbytes}`
        );
    }
    const seen = new Set();
    for (const key of snapshot.keys || []) {
        if (seen.has(key)) problems.push(`duplicate key: ${key}`);
        seen.add(key);
    }
    if (problems.length > 0) {
        throw new CliError(EXIT_INTEGRITY, `${file}: ${problems.join('; ')}`);
    }
}

function snapshotSummary(snapshot, file) {
    const summary = {
        path: file,
        count: snapshot.count,
        dim: snapshot.dim,
        codec: snapshot.codec,
        checksum: snapshot.checksum,
        lane_visibility: snapshot.lane_visibility,
        bytes: fs.statSync(file).size,
        code_nbytes: snapshot.codeNbytes
    };
    for (const field of ['bits', 'base_bits', 'residual_bits']) {
        if (snapshot.manifest[field] !== undefined) summary[field] = snapshot.manifest[field];
    }
    if (snapshot.delta_records > 0) {
        summary.delta_records = snapshot.delta_records;
        summary.delta_bytes = fs.existsSync(`${file}.delta`) ? fs.statSync(`${file}.delta`).size : 0;
    }
    return summary;
}

async function getFile(file, key) {
    let stat;
    try {
        stat = fs.statSync(file);
    } catch (error) {
        throw loadFailure(error, file);
    }
    if (stat.isDirectory()) {
        throw usageError('get needs a single snapshot file, not a shard directory');
    }
    const snapshot = await loadSnapshot(file);
    validateSnapshotMetadata(snapshot, file);
    const item = snapshotItem(snapshot, key);
    if (!item.found) throw new CliError(EXIT_MISSING, `key not found: ${key}`);
    return {
        path: file,
        dim: snapshot.dim,
        count: snapshot.count,
        ...item
    };
}

async function getManyFile(file, keys) {
    let stat;
    try {
        stat = fs.statSync(file);
    } catch (error) {
        throw loadFailure(error, file);
    }
    if (stat.isDirectory()) {
        throw usageError('get-many needs a single snapshot file, not a shard directory');
    }
    const snapshot = await loadSnapshot(file);
    validateSnapshotMetadata(snapshot, file);
    const results = keys.map((key) => snapshotItem(snapshot, key));
    return {
        path: file,
        dim: snapshot.dim,
        count: snapshot.count,
        requested: keys.length,
        found: results.filter((item) => item.found).length,
        results
    };
}

async function compactFile(file) {
    return writeSnapshot(file, (snapshot) => ({
        count: snapshot.count,
        dim: snapshot.dim,
        changed: true
    }));
}

async function initFile(file, dim, records, codec) {
    if (fs.existsSync(file)) throw usageError(`already exists: ${file}`);
    let snapshot;
    try {
        snapshot = MyceliumSnapshot.create(dim, records, codec === undefined ? {} : { codec });
    } catch (error) {
        throw usageError(error.message);
    }
    const saved = snapshot.save(file);
    return { snapshot, saved };
}

async function inspectFile(file) {
    const snapshot = await loadSnapshot(file);
    return snapshotSummary(snapshot, file);
}

function payloadCandidates(snapshot, where) {
    if (!where.spec) return null;
    if (!snapshot.payloadIndex) {
        snapshot.payloadIndex = snapshot.payload_index_bytes
            ? PayloadIndex.fromBinary(snapshot.keys, snapshot.payload_index_bytes)
            : new PayloadIndex(snapshot.keys, snapshot.payloads);
    }
    return candidateKeys(where.spec, snapshot.payloadIndex);
}

function candidateIndices(snapshot, where) {
    const candidates = payloadCandidates(snapshot, where);
    if (candidates === null) return null;
    const positions = new Map(snapshot.keys.map((key, position) => [key, position]));
    return [...candidates]
        .map((key) => positions.get(key))
        .filter((position) => position !== undefined);
}

async function searchFile(file, vector, k, where = { spec: null, predicate: null }) {
    let stat;
    try {
        stat = fs.statSync(file);
    } catch (error) {
        throw loadFailure(error, file);
    }
    if (stat.isDirectory()) {
        return searchShards(file, vector, k, where);
    }
    const snapshot = await loadSnapshot(file);
    if (vector.length !== snapshot.dim) {
        throw usageError(`--vector must be ${snapshot.dim}D, got ${vector.length}D`);
    }
    let subset = candidateIndices(snapshot, where);
    if (where.predicate) {
        if (subset === null) {
            subset = [];
            for (let index = 0; index < snapshot.count; index += 1) {
                if (where.predicate(snapshot.payloadAt(index))) subset.push(index);
            }
        } else {
            subset = subset.filter((index) =>
                where.predicate(snapshot.payloadAt(index))
            );
        }
    }
    const candidates = snapshot.search(vector, k, subset);
    const results = candidates.map((hit) => ({
        key: hit.id,
        distance: hit.distance,
        score: hit.score,
        payload: snapshot.payloadAt(hit.index)
    }));
    return {
        path: file,
        kind: 'single',
        count: snapshot.count,
        dim: snapshot.dim,
        k,
        where: where.spec,
        results
    };
}

async function searchShards(directory, vector, k, where = { spec: null, predicate: null }) {
    const info = await inspectShards(directory);
    const sharded = info._sharded || (await ShardedSnapshot.load(directory));
    if (vector.length !== info.dim) {
        throw usageError(`--vector must be ${info.dim}D, got ${vector.length}D`);
    }
    const matches = [];
    sharded.snapshots.forEach((snapshot, shard) => {
        let subset = candidateIndices(snapshot, where);
        if (where.predicate) {
            if (subset === null) {
                subset = [];
                for (let index = 0; index < snapshot.count; index += 1) {
                    if (where.predicate(snapshot.payloadAt(index))) subset.push(index);
                }
            } else {
                subset = subset.filter((index) =>
                    where.predicate(snapshot.payloadAt(index))
                );
            }
        }
        const candidates = snapshot.search(vector, k, subset);
        for (const hit of candidates) {
            matches.push({ ...hit, shard, payload: snapshot.payloadAt(hit.index) });
        }
    });
    matches.sort(
        (left, right) => left.distance - right.distance || compareKeys(left.id, right.id)
    );
    return {
        path: directory,
        kind: 'sharded',
        count: info.count,
        dim: info.dim,
        k,
        where: where.spec,
        results: matches.slice(0, k).map((hit) => ({
            key: hit.id,
            distance: hit.distance,
            score: hit.score,
            shard: hit.shard,
            payload: hit.payload
        }))
    };
}

function snapshotScanItems(snapshot, shard = null) {
    return snapshot.keys.map((key, index) => {
        const item = {
            key,
            payload: snapshot.payloads[index] ?? null,
            index
        };
        if (shard !== null) item.shard = shard;
        return item;
    });
}

function applyScanWindow(items, options) {
    const page = [];
    const limit = options.limit;
    const reverse = options.reverse;
    const prefix = options.prefix;
    const start = options.start;
    const end = options.end;
    const after = options.after;
    const before = options.before;
    const predicate = options.where.predicate;
    let hasMore = false;
    for (let index = 0; index < items.length; index += 1) {
        const item = items[index];
        const key = item.key;
        if (prefix !== undefined && !key.startsWith(prefix)) continue;
        if (start !== undefined && compareKeys(key, start) < 0) continue;
        if (end !== undefined && compareKeys(key, end) >= 0) continue;
        if (after !== undefined) {
            const order = compareKeys(key, after);
            if (reverse ? order >= 0 : order <= 0) continue;
        }
        if (before !== undefined && compareKeys(key, before) >= 0) continue;
        if (predicate && !predicate(item.payload)) continue;
        if (page.length < limit) {
            page.push(item);
        } else {
            hasMore = true;
            break;
        }
    }
    return {
        page,
        has_more: hasMore,
        next_after: hasMore && page.length ? page[page.length - 1].key : null
    };
}

function scanResult(items, options, snapshot, pathValue, kind, shardCount) {
    const ordered = [...items].sort((left, right) => {
        const byKey = compareKeys(left.key, right.key);
        return options.reverse ? -byKey : byKey;
    });
    const window = applyScanWindow(ordered, options);
    return {
        path: pathValue,
        kind,
        count: snapshot.count,
        dim: snapshot.dim,
        ...(shardCount === undefined ? {} : { shard_count: shardCount }),
        prefix: options.prefix === undefined ? null : options.prefix,
        where: options.where.spec,
        limit: options.limit,
        after: options.after === undefined ? null : options.after,
        before: options.before === undefined ? null : options.before,
        start: options.start === undefined ? null : options.start,
        end: options.end === undefined ? null : options.end,
        reverse: options.reverse,
        has_more: window.has_more,
        next_after: window.next_after,
        results: window.page.map((item) => {
            const result = { key: item.key, payload: item.payload };
            if (item.shard !== undefined) result.shard = item.shard;
            if (options.vectors && snapshot.matrix) {
                const start = item.index * snapshot.dim;
                result.vector = Array.from(snapshot.matrix.subarray(start, start + snapshot.dim));
            }
            return result;
        })
    };
}

async function scanFile(file, options) {
    let stat;
    try {
        stat = fs.statSync(file);
    } catch (error) {
        throw loadFailure(error, file);
    }
    if (stat.isDirectory()) {
        return scanShards(file, options);
    }
    const snapshot = await loadSnapshot(file);
    validateSnapshotMetadata(snapshot, file);
    const candidates = payloadCandidates(snapshot, options.where);
    const items = snapshotScanItems(snapshot).filter(
        (item) => candidates === null || candidates.has(item.key)
    );
    return scanResult(items, options, snapshot, file, 'single');
}

async function scanShards(directory, options) {
    const info = await inspectShards(directory);
    const sharded = info._sharded || (await ShardedSnapshot.load(directory));
    const items = [];
    const seen = new Set();
    sharded.snapshots.forEach((snapshot, shard) => {
        const candidates = payloadCandidates(snapshot, options.where);
        for (const item of snapshotScanItems(snapshot, shard)) {
            if (candidates !== null && !candidates.has(item.key)) continue;
            if (seen.has(item.key)) continue;
            seen.add(item.key);
            items.push(item);
        }
    });
    const result = scanResult(items, options, sharded, directory, 'sharded', info.shard_count);
    result.dim = info.dim;
    result.count = info.count;
    // Vectors are per-shard; attach the owning snapshot for vector extraction.
    if (options.vectors) {
        const byKey = new Map();
        sharded.snapshots.forEach((snapshot) => {
            for (const item of snapshotScanItems(snapshot)) {
                if (!byKey.has(item.key)) byKey.set(item.key, { snapshot, index: item.index });
            }
        });
        for (const item of result.results) {
            const source = byKey.get(item.key);
            if (!source) continue;
            const start = source.index * source.snapshot.dim;
            item.vector = Array.from(source.snapshot.matrix.subarray(start, start + source.snapshot.dim));
        }
    }
    return result;
}

function parsePayload(raw, label = '--payload') {
    if (raw === undefined) return undefined;
    try {
        return JSON.parse(raw);
    } catch (error) {
        throw usageError(`${label} is not valid JSON: ${error.message}`);
    }
}

function parseKeys(raw) {
    if (raw === undefined) throw usageError('--keys JSON is required');
    let value;
    try {
        value = JSON.parse(raw);
    } catch (error) {
        throw usageError(`--keys is not valid JSON: ${error.message}`);
    }
    if (!Array.isArray(value) || value.some((key) => typeof key !== 'string')) {
        throw usageError('--keys must be a JSON array of strings');
    }
    return value;
}

function snapshotItem(snapshot, key) {
    const index = snapshot.keys.indexOf(key);
    if (index < 0) {
        return { key, found: false, vector: null, payload: null };
    }
    const start = index * snapshot.dim;
    return {
        key,
        found: true,
        vector: Array.from(snapshot.matrix.subarray(start, start + snapshot.dim)),
        payload: snapshot.payloads[index] === undefined ? null : snapshot.payloads[index]
    };
}

function isPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function requireKey(raw) {
    if (typeof raw !== 'string' || raw.length === 0) {
        throw usageError('--key must be a non-empty string');
    }
    return raw;
}

function requireVectorLength(vector, snapshot) {
    if (vector.length !== snapshot.dim) {
        throw usageError(`--vector must be ${snapshot.dim}D, got ${vector.length}D`);
    }
    return vector;
}

function writePayload(raw) {
    const value = parsePayload(raw);
    return value === undefined ? {} : value;
}

function expectedPayload(raw) {
    return parsePayload(raw);
}

function expectedVector(raw, snapshot) {
    if (raw === undefined) return undefined;
    return requireVectorLength(parseVector(raw), snapshot);
}

function sameVector(left, right) {
    if (!left || !right || left.length !== right.length) return false;
    for (let index = 0; index < left.length; index += 1) {
        if (left[index] !== right[index]) return false;
    }
    return true;
}

function upsert(snapshot, key, vector, payload) {
    const index = snapshot.keys.indexOf(key);
    if (index >= 0) snapshot.delete(key);
    snapshot.add(vector, { id: key, payload });
    return index >= 0;
}

async function writeSnapshot(file, mutate) {
    let stat;
    try {
        stat = fs.statSync(file);
    } catch (error) {
        throw loadFailure(error, file);
    }
    if (stat.isDirectory()) {
        throw usageError('writes need a single MYCS3 file, not a shard directory');
    }
    const snapshot = await loadSnapshot(file);
    validateSnapshotMetadata(snapshot, file);
    if (!writableCodec(snapshot.codec)) {
        throw usageError(
            'Node writes only packed-residual-e8, packed-e8, packed-d4, scalar-int8, ' +
                `packed-residual-e8-hp, or packed-residual-e8-e8, not ${snapshot.codec}`
        );
    }
    const result = mutate(snapshot);
    if (result.changed === false) {
        return { snapshot, result, saved: null };
    }
    try {
        const saved = snapshot.save(file);
        return { snapshot, result, saved };
    } catch (error) {
        if (error instanceof CliError) throw error;
        throw loadFailure(error, file);
    }
}

async function putFile(file, key, vector, payload) {
    return writeSnapshot(file, (snapshot) => {
        requireVectorLength(vector, snapshot);
        const replaced = upsert(snapshot, key, vector, payload);
        return {
            key,
            created: !replaced,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: true
        };
    });
}

function parseBatchFile(file) {
    if (typeof file !== 'string' || file.length === 0) {
        throw usageError('put-many needs --file BATCH');
    }
    let text;
    try {
        text = fs.readFileSync(file, 'utf8');
    } catch (error) {
        throw loadFailure(error, file);
    }
    if (!text.trim()) throw usageError(`batch file is empty: ${file}`);
    let data;
    try {
        data = JSON.parse(text);
    } catch {
        data = null;
    }
    if (data !== null) {
        if (data && !Array.isArray(data) && typeof data === 'object') {
            if (Array.isArray(data.items)) data = data.items;
            else if (data.key !== undefined || data.id !== undefined) data = [data];
            else throw usageError('batch JSON object needs an items list or one record');
        }
        if (!Array.isArray(data)) {
            throw usageError('batch JSON must be a list of records or an object with items');
        }
        return normalizeBatch(data);
    }
    const records = [];
    for (const [index, line] of text.split(/\r?\n/).entries()) {
        if (!line.trim()) continue;
        let record;
        try {
            record = JSON.parse(line);
        } catch (error) {
            throw usageError(`batch line ${index + 1} is not valid JSON: ${error.message}`);
        }
        records.push(record);
    }
    if (records.length === 0) throw usageError(`batch file has no records: ${file}`);
    return normalizeBatch(records);
}

function normalizeBatch(items) {
    if (items.length === 0) throw usageError('batch contains no records');
    const seen = new Set();
    return items.map((item, index) => {
        if (!item || typeof item !== 'object' || Array.isArray(item)) {
            throw usageError(`batch record ${index + 1} must be a JSON object`);
        }
        const extra = Object.keys(item).filter(
            (field) => !['key', 'id', 'vector', 'payload'].includes(field)
        );
        if (extra.length > 0) {
            throw usageError(
                `batch record ${index + 1} has unknown fields: ${extra.sort().join(', ')}`
            );
        }
        const key = item.key === undefined ? item.id : item.key;
        if (typeof key !== 'string' || key.length === 0) {
            throw usageError(`batch record ${index + 1} needs a non-empty string key`);
        }
        if (seen.has(key)) {
            throw usageError(`batch record ${index + 1} repeats key ${key}`);
        }
        if (item.vector === undefined) {
            throw usageError(`batch record ${index + 1} needs a vector`);
        }
        if (!Array.isArray(item.vector) && !(item.vector instanceof Float32Array)) {
            throw usageError(`batch record ${index + 1} vector must be an array`);
        }
        if (
            item.vector.length === 0 ||
            !Array.from(item.vector).every(
                (value) => typeof value === 'number' && Number.isFinite(value)
            )
        ) {
            throw usageError(`batch record ${index + 1} vector must contain finite numbers`);
        }
        seen.add(key);
        return {
            key,
            vector: item.vector instanceof Float32Array ? item.vector : Float32Array.from(item.vector),
            payload: item.payload === undefined ? {} : item.payload
        };
    });
}

function normalizeOperations(items) {
    return items.map((item, index) => {
        if (!item || typeof item !== 'object' || Array.isArray(item)) {
            throw usageError(`operation ${index + 1} must be a JSON object`);
        }
        const extra = Object.keys(item).filter(
            (field) => !['op', 'key', 'vector', 'payload'].includes(field)
        );
        if (extra.length > 0) {
            throw usageError(
                `operation ${index + 1} has unknown fields: ${extra.sort().join(', ')}`
            );
        }
        if (item.op !== 'put' && item.op !== 'delete') {
            throw usageError(`operation ${index + 1} op must be put or delete`);
        }
        if (typeof item.key !== 'string' || item.key.length === 0) {
            throw usageError(`operation ${index + 1} needs a non-empty string key`);
        }
        if (item.op === 'delete') {
            return { op: 'delete', key: item.key };
        }
        if (!Array.isArray(item.vector) && !(item.vector instanceof Float32Array)) {
            throw usageError(`operation ${index + 1} vector must be an array`);
        }
        if (
            item.vector.length === 0 ||
            !Array.from(item.vector).every(
                (value) => typeof value === 'number' && Number.isFinite(value)
            )
        ) {
            throw usageError(`operation ${index + 1} vector must contain finite numbers`);
        }
        return {
            op: 'put',
            key: item.key,
            vector:
                item.vector instanceof Float32Array
                    ? item.vector
                    : Float32Array.from(item.vector),
            payload: item.payload === undefined ? null : item.payload
        };
    });
}

function parseOperationsFile(file) {
    if (typeof file !== 'string' || file.length === 0) {
        throw usageError('batch needs --file OPS');
    }
    let text;
    try {
        text = fs.readFileSync(file, 'utf8');
    } catch (error) {
        throw loadFailure(error, file);
    }
    let data;
    try {
        data = JSON.parse(text);
    } catch (error) {
        throw usageError(`--file is not valid JSON: ${error.message}`);
    }
    if (data && !Array.isArray(data) && typeof data === 'object') {
        if (!Array.isArray(data.items)) {
            throw usageError('batch JSON object needs an items list');
        }
        data = data.items;
    }
    if (!Array.isArray(data)) {
        throw usageError('batch JSON must be a list of operations');
    }
    return normalizeOperations(data);
}

async function batchFile(file, operations) {
    return writeSnapshot(file, (snapshot) => {
        let written = 0;
        let deleted = 0;
        for (const operation of operations) {
            if (operation.op === 'put') {
                requireVectorLength(operation.vector, snapshot);
                upsert(snapshot, operation.key, operation.vector, operation.payload);
                written += 1;
            } else {
                deleted += snapshot.deleteMany([operation.key]).length;
            }
        }
        return {
            written,
            deleted,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: written > 0 || deleted > 0
        };
    });
}

async function putManyFile(file, records) {
    return writeSnapshot(file, (snapshot) => {
        for (const record of records) {
            requireVectorLength(record.vector, snapshot);
            upsert(snapshot, record.key, record.vector, record.payload);
        }
        return {
            written: records.length,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: true
        };
    });
}

async function updateFile(file, key, changes) {
    return writeSnapshot(file, (snapshot) => {
        if (changes.vector !== undefined) {
            requireVectorLength(changes.vector, snapshot);
        }
        const index = snapshot.keys.indexOf(key);
        if (index < 0) {
            if (!changes.create) {
                return {
                    key,
                    updated: false,
                    created: false,
                    count: snapshot.count,
                    dim: snapshot.dim,
                    changed: false
                };
            }
            if (changes.vector === undefined) {
                throw usageError('creating an update needs --vector');
            }
            const initial =
                changes.mergePayload !== undefined
                    ? { ...changes.mergePayload }
                    : changes.payload === undefined
                      ? null
                      : changes.payload;
            snapshot.add(changes.vector, { id: key, payload: initial });
            return {
                key,
                updated: true,
                created: true,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: true
            };
        }
        const currentPayload = snapshot.payloads[index];
        let nextPayload = currentPayload;
        if (changes.mergePayload !== undefined) {
            if (!isPlainObject(currentPayload)) {
                throw usageError('cannot merge payload into a non-object payload');
            }
            nextPayload = { ...currentPayload, ...changes.mergePayload };
        } else if (changes.payload !== undefined) {
            nextPayload = changes.payload;
        }
        const currentVector = Array.from(
            snapshot.matrix.subarray(index * snapshot.dim, (index + 1) * snapshot.dim)
        );
        const nextVector = changes.vector === undefined ? currentVector : changes.vector;
        upsert(snapshot, key, nextVector, nextPayload);
        return {
            key,
            updated: true,
            created: false,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: true
        };
    });
}

async function deleteFile(file, key) {
    return writeSnapshot(file, (snapshot) => {
        const removed = snapshot.deleteMany([key]);
        return {
            key,
            deleted: removed.length > 0,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: removed.length > 0
        };
    });
}

async function deletePrefixFile(file, prefix, limit) {
    return writeSnapshot(file, (snapshot) => {
        const keys = snapshot.keys
            .filter((key) => key.startsWith(prefix))
            .sort(compareKeys);
        const selected = limit === undefined ? keys : keys.slice(0, limit);
        const removed = snapshot.deleteMany(selected);
        return {
            prefix,
            deleted: removed.length,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: removed.length > 0
        };
    });
}

async function updateWhereFile(file, where, changes) {
    return writeSnapshot(file, (snapshot) => {
        const candidates = payloadCandidates(snapshot, where);
        const indices = [];
        for (let index = 0; index < snapshot.count; index += 1) {
            if (candidates !== null && !candidates.has(snapshot.keys[index])) continue;
            if (where.predicate(snapshot.payloads[index])) indices.push(index);
        }
        if (changes.mergePayload !== undefined) {
            for (const index of indices) {
                if (!isPlainObject(snapshot.payloads[index])) {
                    throw usageError('cannot merge payload into a non-object payload');
                }
            }
        }
        const updates = indices.map((index) => ({
            index,
            payload:
                changes.mergePayload !== undefined
                    ? { ...snapshot.payloads[index], ...changes.mergePayload }
                    : changes.payload
        }));
        for (const update of updates) {
            snapshot.setPayloadAt(update.index, update.payload);
        }
        return {
            where: where.spec,
            updated: indices.length,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: indices.length > 0
        };
    });
}

async function updateRangeFile(file, start, end, changes) {
    return writeSnapshot(file, (snapshot) => {
        const indices = [];
        snapshot.keys.forEach((key, index) => {
            if (
                (start === undefined || compareKeys(key, start) >= 0) &&
                (end === undefined || compareKeys(key, end) < 0)
            ) {
                indices.push(index);
            }
        });
        if (changes.mergePayload !== undefined) {
            for (const index of indices) {
                if (!isPlainObject(snapshot.payloads[index])) {
                    throw usageError('cannot merge payload into a non-object payload');
                }
            }
        }
        for (const index of indices) {
            const payload =
                changes.mergePayload !== undefined
                    ? { ...snapshot.payloads[index], ...changes.mergePayload }
                    : changes.payload;
            snapshot.setPayloadAt(index, payload);
        }
        return {
            start: start === undefined ? null : start,
            end: end === undefined ? null : end,
            updated: indices.length,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: indices.length > 0
        };
    });
}

async function countShards(directory, where, bounds = {}) {
    const sharded = await ShardedSnapshot.load(directory);
    let count = 0;
    for (const snapshot of sharded.snapshots) {
        const candidates = payloadCandidates(snapshot, where);
        for (let index = 0; index < snapshot.count; index += 1) {
            const key = snapshot.keys[index];
            if (candidates !== null && !candidates.has(key)) continue;
            if (
                (bounds.prefix === undefined || key.startsWith(bounds.prefix)) &&
                (bounds.start === undefined || compareKeys(key, bounds.start) >= 0) &&
                (bounds.end === undefined || compareKeys(key, bounds.end) < 0) &&
                (bounds.after === undefined || compareKeys(key, bounds.after) > 0) &&
                (bounds.before === undefined || compareKeys(key, bounds.before) < 0) &&
                (!where.predicate || where.predicate(snapshot.payloads[index]))
            ) {
                count += 1;
            }
        }
    }
    return {
        path: directory,
        kind: 'sharded',
        count,
        dim: sharded.dim,
        shard_count: sharded.shard_count,
        where: where.spec,
        prefix: bounds.prefix === undefined ? null : bounds.prefix,
        start: bounds.start === undefined ? null : bounds.start,
        end: bounds.end === undefined ? null : bounds.end,
        after: bounds.after === undefined ? null : bounds.after,
        before: bounds.before === undefined ? null : bounds.before
    };
}

async function countFile(file, where, bounds = {}) {
    if (fs.statSync(file).isDirectory()) {
        return countShards(file, where, bounds);
    }
    const snapshot = await loadSnapshot(file);
    const candidates = payloadCandidates(snapshot, where);
    const indices = [];
    for (let index = 0; index < snapshot.count; index += 1) {
        const key = snapshot.keys[index];
        if (candidates !== null && !candidates.has(key)) continue;
        if (
            (bounds.prefix === undefined || key.startsWith(bounds.prefix)) &&
            (bounds.start === undefined || compareKeys(key, bounds.start) >= 0) &&
            (bounds.end === undefined || compareKeys(key, bounds.end) < 0) &&
            (bounds.after === undefined || compareKeys(key, bounds.after) > 0) &&
            (bounds.before === undefined || compareKeys(key, bounds.before) < 0) &&
            (!where.predicate || where.predicate(snapshot.payloads[index]))
        ) {
            indices.push(index);
        }
    }
    return {
        path: file,
        kind: 'single',
        count: indices.length,
        dim: snapshot.dim,
        where: where.spec,
        prefix: bounds.prefix === undefined ? null : bounds.prefix,
        start: bounds.start === undefined ? null : bounds.start,
        end: bounds.end === undefined ? null : bounds.end,
        after: bounds.after === undefined ? null : bounds.after,
        before: bounds.before === undefined ? null : bounds.before
    };
}

async function deleteRangeFile(file, start, end) {
    return writeSnapshot(file, (snapshot) => {
        const keys = snapshot.keys
            .filter(
                (key) =>
                    (start === undefined || compareKeys(key, start) >= 0) &&
                    (end === undefined || compareKeys(key, end) < 0)
            )
            .sort(compareKeys);
        snapshot.deleteMany(keys);
        return {
            start: start === undefined ? null : start,
            end: end === undefined ? null : end,
            deleted: keys.length,
            count: snapshot.count,
            changed: keys.length > 0
        };
    });
}

async function deleteWhereFile(file, where) {
    return writeSnapshot(file, (snapshot) => {
        const candidates = payloadCandidates(snapshot, where);
        const keys = snapshot.keys.filter(
            (key, index) =>
                (candidates === null || candidates.has(key)) &&
                where.predicate(snapshot.payloads[index])
        );
        const deleted = snapshot.deleteMany(keys).length;
        return {
            where: where.spec,
            deleted,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: deleted > 0
        };
    });
}

async function deleteManyFile(file, keys) {
    return writeSnapshot(file, (snapshot) => {
        const removed = snapshot.deleteMany(keys);
        return {
            keys,
            deleted: removed.length,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: removed.length > 0
        };
    });
}

async function compareAndSetFile(file, key, vector, payload, expected) {
    return writeSnapshot(file, (snapshot) => {
        requireVectorLength(vector, snapshot);
        const expectedVectorValue = expectedVector(expected.vectorRaw, snapshot);
        const index = snapshot.keys.indexOf(key);
        const hasExpected =
            expected.payload !== undefined || expectedVectorValue !== undefined;
        if (index < 0) {
            if (!expected.create || hasExpected) {
                return {
                    key,
                    updated: false,
                    count: snapshot.count,
                    dim: snapshot.dim,
                    changed: false
                };
            }
            snapshot.add(vector, { id: key, payload });
            return {
                key,
                updated: true,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: true
            };
        }
        if (!hasExpected) {
            return {
                key,
                updated: false,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: false
            };
        }
        const currentPayload = snapshot.payloads[index] ?? null;
        if (
            expected.payload !== undefined &&
            !deepEqual(currentPayload, expected.payload)
        ) {
            return {
                key,
                updated: false,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: false
            };
        }
        if (
            expectedVectorValue !== undefined &&
            !sameVector(
                snapshot.matrix.subarray(index * snapshot.dim, (index + 1) * snapshot.dim),
                expectedVectorValue
            )
        ) {
            return {
                key,
                updated: false,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: false
            };
        }
        upsert(snapshot, key, vector, payload);
        return {
            key,
            updated: true,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: true
        };
    });
}

async function deleteIfFile(file, key, expected) {
    return writeSnapshot(file, (snapshot) => {
        const expectedVectorValue = expectedVector(expected.vectorRaw, snapshot);
        if (expected.payload === undefined && expectedVectorValue === undefined) {
            throw usageError('delete-if needs an expected payload or vector');
        }
        const index = snapshot.keys.indexOf(key);
        if (index < 0) {
            return {
                key,
                deleted: false,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: false
            };
        }
        const currentPayload = snapshot.payloads[index] ?? null;
        if (
            expected.payload !== undefined &&
            !deepEqual(currentPayload, expected.payload)
        ) {
            return {
                key,
                deleted: false,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: false
            };
        }
        if (
            expectedVectorValue !== undefined &&
            !sameVector(
                snapshot.matrix.subarray(index * snapshot.dim, (index + 1) * snapshot.dim),
                expectedVectorValue
            )
        ) {
            return {
                key,
                deleted: false,
                count: snapshot.count,
                dim: snapshot.dim,
                changed: false
            };
        }
        snapshot.deleteMany([key]);
        return {
            key,
            deleted: true,
            count: snapshot.count,
            dim: snapshot.dim,
            changed: true
        };
    });
}

async function verifyFile(file) {
    const snapshot = await loadSnapshot(file);
    validateSnapshotMetadata(snapshot, file);
    return { ok: true, verified: true, ...snapshotSummary(snapshot, file) };
}

function readShardManifest(directory) {
    const manifestPath = path.join(directory, 'manifest.json');
    let raw;
    try {
        raw = fs.readFileSync(manifestPath, 'utf8');
    } catch (error) {
        throw loadFailure(error, manifestPath);
    }
    try {
        return JSON.parse(raw);
    } catch (error) {
        throw new CliError(EXIT_INTEGRITY, `${manifestPath}: invalid JSON: ${error.message}`);
    }
}

function validateShardManifest(manifest, directory) {
    const problems = [];
    if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
        throw new CliError(EXIT_INTEGRITY, 'shard manifest is not an object');
    }
    if (manifest.schema !== 'mycelium-shard-portable@1') {
        problems.push(`unsupported schema: ${manifest.schema}`);
    }
    if (!Number.isInteger(manifest.dim) || manifest.dim < 1) {
        problems.push(`dim is not a positive integer: ${manifest.dim}`);
    }
    if (!Array.isArray(manifest.shards) || manifest.shards.length === 0) {
        problems.push('shards is not a non-empty array');
    }
    if (!manifest.storage || typeof manifest.storage !== 'object') {
        problems.push('storage is missing');
    }
    if (Array.isArray(manifest.shards)) {
        if (manifest.shard_count !== manifest.shards.length) {
            problems.push(
                `shard_count ${manifest.shard_count} does not match ${manifest.shards.length} entries`
            );
        }
        const root = path.resolve(directory);
        const ids = new Set();
        const files = new Set();
        manifest.shards.forEach((entry, index) => {
            const label = `shards[${index}]`;
            if (!entry || typeof entry !== 'object') {
                problems.push(`${label} is not an object`);
                return;
            }
            if (!Number.isInteger(entry.id) || entry.id < 0) {
                problems.push(`${label}.id is not a non-negative integer`);
            } else if (ids.has(entry.id)) {
                problems.push(`${label}.id duplicates ${entry.id}`);
            } else {
                ids.add(entry.id);
            }
            if (typeof entry.file !== 'string' || !entry.file) {
                problems.push(`${label}.file is missing`);
                return;
            }
            const resolved = path.resolve(directory, entry.file);
            if (resolved !== root && !resolved.startsWith(`${root}${path.sep}`)) {
                problems.push(`${label}.file escapes the shard directory: ${entry.file}`);
            }
            if (files.has(resolved)) problems.push(`${label}.file duplicates ${entry.file}`);
            files.add(resolved);
            if (!Number.isInteger(entry.count) || entry.count < 0) {
                problems.push(`${label}.count is not a non-negative integer`);
            }
            if (typeof entry.sha256 !== 'string' || !/^[0-9a-f]{64}$/i.test(entry.sha256)) {
                problems.push(`${label}.sha256 is not a 64-character hex digest`);
            }
            if (!CODECS.has(entry.codec)) {
                problems.push(`${label}.codec is unsupported: ${entry.codec}`);
            }
            if (!Number.isInteger(entry.code_nbytes) || entry.code_nbytes < 1) {
                problems.push(`${label}.code_nbytes is not a positive integer`);
            }
        });
    }
    if (problems.length > 0) {
        throw new CliError(EXIT_INTEGRITY, `invalid shard manifest: ${problems.join('; ')}`);
    }
}

function assertShardFiles(manifest, directory) {
    for (const entry of manifest.shards) {
        const file = path.resolve(directory, entry.file);
        if (!fs.existsSync(file)) {
            throw new CliError(EXIT_MISSING, `missing shard: ${file}`);
        }
    }
}

async function inspectShards(directory) {
    const manifest = readShardManifest(directory);
    validateShardManifest(manifest, directory);
    assertShardFiles(manifest, directory);

    let sharded;
    try {
        sharded = await ShardedSnapshot.load(directory);
    } catch (error) {
        throw loadFailure(error, directory);
    }

    const problems = [];
    if (sharded.dim !== manifest.dim) {
        problems.push(`dim ${sharded.dim} does not match manifest dim ${manifest.dim}`);
    }
    if (sharded.shard_count !== manifest.shard_count) {
        problems.push(
            `loaded ${sharded.shard_count} shards but manifest declares ${manifest.shard_count}`
        );
    }
    const shards = manifest.shards.map((entry, index) => {
        const snapshot = sharded.snapshots[index];
        const file = path.resolve(directory, entry.file);
        if (snapshot.count !== entry.count) {
            problems.push(
                `${entry.file}: loaded count ${snapshot.count} does not match manifest ${entry.count}`
            );
        }
        if (snapshot.codec !== entry.codec) {
            problems.push(`${entry.file}: codec ${snapshot.codec} does not match manifest ${entry.codec}`);
        }
        if (snapshot.codeNbytes !== entry.code_nbytes) {
            problems.push(
                `${entry.file}: code_nbytes ${snapshot.codeNbytes} does not match manifest ${entry.code_nbytes}`
            );
        }
        return {
            id: entry.id,
            file: entry.file,
            count: snapshot.count,
            bytes: fs.statSync(file).size,
            codec: snapshot.codec,
            code_nbytes: snapshot.codeNbytes,
            lane_visibility: snapshot.lane_visibility,
            checksum: snapshot.checksum
        };
    });
    const total = shards.reduce((sum, shard) => sum + shard.count, 0);
    if (total !== sharded.count) {
        problems.push(`shard counts sum to ${total} but the reader reports ${sharded.count}`);
    }
    if (problems.length > 0) {
        throw new CliError(EXIT_INTEGRITY, `shard metadata mismatch: ${problems.join('; ')}`);
    }

    const info = {
        ok: true,
        verified: true,
        dir: directory,
        schema: manifest.schema,
        shard_count: sharded.shard_count,
        count: sharded.count,
        dim: sharded.dim,
        lane_visibility: sharded.lane_visibility,
        bytes: shards.reduce((sum, shard) => sum + shard.bytes, 0),
        storage: manifest.storage,
        shards
    };
    Object.defineProperty(info, '_sharded', { value: sharded, enumerable: false });
    return info;
}

function payloadPreview(payload) {
    if (payload && typeof payload.text === 'string' && payload.text) return payload.text;
    return JSON.stringify(payload);
}

function printHuman(command, result, io) {
    const write = (line) => io.stdout.write(`${line}\n`);
    if (command === 'doctor') {
        write(`sidecar: ${result.url}`);
        write(`ok: ${result.ok} service=${result.service} contract=${result.contract}`);
        write(`store: ${result.store} index=${result.index} nprobe=${result.nprobe}`);
        write(`count: ${result.count} auth=${result.auth} role=${result.role}`);
        return;
    }
    if (command === 'get') {
        write(`${result.key} dim=${result.dim}`);
        write(`vector: ${JSON.stringify(result.vector)}`);
        write(`payload: ${JSON.stringify(result.payload)}`);
        return;
    }
    if (command === 'get-many') {
        write(`${result.requested} requested, ${result.found} found`);
        for (const item of result.results) {
            write(
                item.found
                    ? `${item.key}: vector=${JSON.stringify(item.vector)} payload=${JSON.stringify(item.payload)}`
                    : `${item.key}: missing`
            );
        }
        return;
    }
    if (command === 'compact') {
        write(`compacted: ${result.path}`);
        write(`count: ${result.count}`);
        write(`dim: ${result.dim}`);
        write(`bytes: ${result.bytes}`);
        return;
    }
    if (command === 'init') {
        write(`created: ${result.path}`);
        write(`dim: ${result.dim}`);
        write(`count: ${result.count}`);
        write(`codec: ${result.codec}`);
        write(`bytes: ${fs.statSync(result.path).size}`);
        return;
    }
    if (command === 'inspect') {
        write(`file: ${result.path}`);
        write(`count: ${result.count}`);
        write(`dim: ${result.dim}`);
        write(`codec: ${result.codec}`);
        write(`lane_visibility: ${result.lane_visibility}`);
        write(`checksum: ${result.checksum}`);
        write(`bytes: ${result.bytes}`);
        if (result.base_bits !== undefined) {
            write(`lane: base_bits=${result.base_bits} residual_bits=${result.residual_bits}`);
        }
        if (result.delta_records) write(`delta: ${result.delta_records} records, ${result.delta_bytes} bytes`);
        return;
    }
    if (command === 'search') {
        write(`file: ${result.path}`);
        write(`k: ${result.k} count: ${result.count} dim: ${result.dim}`);
        if (result.where) write(`where: ${JSON.stringify(result.where)}`);
        result.results.forEach((hit, index) => {
            write(`${index + 1}. ${hit.key}  distance=${hit.distance}  ${payloadPreview(hit.payload)}`);
        });
        return;
    }
    if (command === 'scan') {
        write(`file: ${result.path}`);
        write(
            `scan: ${result.results.length} records has_more=${result.has_more}` +
                (result.next_after ? ` next_after=${result.next_after}` : '')
        );
        result.results.forEach((item) => {
            write(`${item.key}  ${payloadPreview(item.payload)}`);
        });
        return;
    }
    if (command === 'put') {
        write(`${result.created ? 'created' : 'replaced'} ${result.key} (${result.count} records)`);
        return;
    }
    if (command === 'put-many') {
        write(`wrote ${result.written} records (${result.count} records)`);
        return;
    }
    if (command === 'batch') {
        write(
            `applied ${result.written} writes, deleted ${result.deleted} (${result.count} records)`
        );
        return;
    }
    if (command === 'update') {
        write(
            `${result.updated ? 'updated' : 'unchanged'} ${result.key} (${result.count} records)`
        );
        return;
    }
    if (command === 'delete') {
        write(
            `${result.deleted ? 'deleted' : 'unchanged'} ${result.key} (${result.count} records)`
        );
        return;
    }
    if (command === 'delete-many') {
        write(`deleted ${result.deleted} records (${result.count} remain)`);
        return;
    }
    if (command === 'count') {
        write(
            `count: ${result.count}` +
                (result.where ? ` where=${JSON.stringify(result.where)}` : '')
        );
        return;
    }
    if (command === 'update-where') {
        write(`updated ${result.updated} records (${result.count} remain)`);
        return;
    }
    if (command === 'update-range') {
        write(`updated ${result.updated} records (${result.count} remain)`);
        return;
    }
    if (command === 'delete-range') {
        write(`deleted ${result.deleted} records (${result.count} remain)`);
        return;
    }
    if (command === 'delete-where') {
        write(`deleted ${result.deleted} records (${result.count} remain)`);
        return;
    }
    if (command === 'delete-prefix') {
        write(
            `deleted ${result.deleted} records with prefix ${JSON.stringify(result.prefix)} (${result.count} remain)`
        );
        return;
    }
    if (command === 'clear') {
        write(`deleted ${result.deleted} records (${result.count} remain)`);
        return;
    }
    if (command === 'compare-and-set') {
        write(
            `${result.updated ? 'updated' : 'unchanged'} ${result.key} (${result.count} records)`
        );
        return;
    }
    if (command === 'delete-if') {
        write(
            `${result.deleted ? 'deleted' : 'unchanged'} ${result.key} (${result.count} records)`
        );
        return;
    }
    if (command === 'verify') {
        write(`verified: ${result.path}`);
        write(`checksum: ${result.checksum}`);
        write(`count: ${result.count}`);
        write(`dim: ${result.dim}`);
        write(`codec: ${result.codec}`);
        write(`bytes: ${result.bytes}`);
        return;
    }
    if (command === 'inspect-shards') {
        write(`dir: ${result.dir}`);
        write(`schema: ${result.schema}`);
        write(`shards: ${result.shard_count}`);
        write(`count: ${result.count}`);
        write(`dim: ${result.dim}`);
        write(`lane_visibility: ${result.lane_visibility}`);
        write(`bytes: ${result.bytes}`);
        for (const shard of result.shards) {
            write(
                `${shard.id}  ${shard.file}  count=${shard.count}  bytes=${shard.bytes}  ` +
                    `visibility=${shard.lane_visibility}`
            );
        }
    }
}

async function doctorSidecar(url, token, collection) {
    const base = (url || 'http://127.0.0.1:8765').replace(/\/$/, '');
    const remedy =
        'start the Python sidecar: python3 integrations/vant/srv/mycelium-sidecar/main.py ' +
        '--path data/index.npz --dim <dim>';
    let response;
    try {
        response = await fetch(`${base}/health`, {
            headers: token ? { 'X-Mycelium-Token': token } : {}
        });
    } catch (error) {
        throw new CliError(EXIT_MISSING, `sidecar is not reachable at ${base}: ${error.message}. ${remedy}`);
    }
    let body;
    try {
        body = await response.json();
    } catch (error) {
        throw new CliError(EXIT_MISSING, `sidecar at ${base} did not return JSON. ${remedy}`);
    }
    if (!response.ok || body.service !== 'mycelium' || body.ok !== true) {
        const detail = body.error || `HTTP ${response.status}`;
        throw new CliError(EXIT_MISSING, `sidecar at ${base} is not healthy: ${detail}. ${remedy}`);
    }
    if (![1, 2].includes(Number(body.contract))) {
        throw new CliError(
            EXIT_MISSING,
            `sidecar contract ${body.contract} is not supported (expected 1 or 2). ${remedy}`
        );
    }
    const collections = Array.isArray(body.collections) ? body.collections : [];
    let selected = null;
    if (collection) {
        selected = collections.find((item) => item.name === collection) || null;
        if (!selected) {
            const names = collections.map((item) => item.name).join(', ') || 'none';
            throw new CliError(
                EXIT_MISSING,
                `sidecar has no collection '${collection}' (available: ${names}). ` +
                    'Write once to create it, or use --collection default.'
            );
        }
    }
    return {
        url: base,
        ok: true,
        service: body.service,
        contract: body.contract,
        store: body.store,
        index: body.index,
        nprobe: body.nprobe,
        dim: selected ? selected.dim : body.dim,
        count: selected ? selected.count : body.count,
        collection: collection || null,
        collections: collections.map((item) => ({
            name: item.name,
            count: item.count,
            dim: item.dim,
            compact: item.compact,
            index: item.index,
            store: item.store
        })),
        auth: body.auth,
        role: body.role
    };
}

async function run(argv, io = process) {
    let options;
    try {
        options = parseArgs(argv);
    } catch (error) {
        return report(error, argv.includes('--json'), io);
    }
    if (options.help) {
        io.stdout.write(`${USAGE}\n`);
        return EXIT_OK;
    }
    if (options.version) {
        io.stdout.write(`${PACKAGE_VERSION}\n`);
        return EXIT_OK;
    }

    const [command, target] = options.positional;
    if (!command) {
        return report(usageError("missing command (run 'mycelium-db --help')"), options.json, io);
    }
    if (options.positional.length > 2) {
        return report(usageError(`unexpected argument: ${options.positional[2]}`), options.json, io);
    }

    try {
        let result;
        if (
            command === 'init' ||
            command === 'compact' ||
            command === 'inspect' ||
            command === 'get' ||
            command === 'get-many' ||
            command === 'verify' ||
            command === 'search' ||
            command === 'scan' ||
            command === 'count' ||
            command === 'update-where' ||
            command === 'update-range' ||
            command === 'delete-where' ||
            command === 'delete-range' ||
            command === 'put' ||
            command === 'put-many' ||
            command === 'batch' ||
            command === 'update' ||
            command === 'delete' ||
            command === 'delete-many' ||
            command === 'delete-prefix' ||
            command === 'clear' ||
            command === 'compare-and-set' ||
            command === 'delete-if'
        ) {
            if (!target) throw usageError(`${command} needs FILE`);
        }
        if (command === 'init') {
            const dim = parseDim(options.dim);
            const records = options.file === undefined ? [] : parseBatchFile(options.file);
            const created = await initFile(target, dim, records, options.codec);
            result = {
                path: target,
                ...created.saved,
                codec: created.snapshot.codec
            };
        } else if (command === 'compact') {
            const compacted = await compactFile(target);
            result = {
                path: target,
                ...compacted.result,
                ...compacted.saved,
                bytes: fs.statSync(target).size
            };
        } else if (command === 'inspect') {
            result = await inspectFile(target);
        } else if (command === 'get') {
            result = await getFile(target, requireKey(options.key));
        } else if (command === 'get-many') {
            result = await getManyFile(target, parseKeys(options.keys));
        } else if (command === 'verify') {
            result = await verifyFile(target);
        } else if (command === 'search') {
            const vector = parseVector(options.vector);
            const k = parseTopK(options.k);
            const where = parseWhere(options.where);
            result = await searchFile(target, vector, k, where);
        } else if (command === 'scan') {
            result = await scanFile(target, scanOptions(options));
        } else if (command === 'count') {
            result = await countFile(target, parseWhere(options.where), {
                prefix: options.prefix,
                after: options.after,
                before: options.before,
                start: options.start,
                end: options.end
            });
        } else if (command === 'update-where') {
            if (options.where === undefined) {
                throw usageError('update-where needs --where JSON');
            }
            const payload = parsePayload(options.payload);
            const mergePayload = parsePayload(options.mergePayload, '--merge-payload');
            if (payload !== undefined && mergePayload !== undefined) {
                throw usageError('--payload and --merge-payload are mutually exclusive');
            }
            if (payload === undefined && mergePayload === undefined) {
                throw usageError('update-where needs --payload or --merge-payload');
            }
            if (mergePayload !== undefined && !isPlainObject(mergePayload)) {
                throw usageError('--merge-payload must be a JSON object');
            }
            const written = await updateWhereFile(target, parseWhere(options.where), {
                payload,
                mergePayload
            });
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'update-range') {
            if (options.start === undefined && options.end === undefined) {
                throw usageError('update-range needs --start or --end');
            }
            const payload = parsePayload(options.payload);
            const mergePayload = parsePayload(options.mergePayload, '--merge-payload');
            if (payload !== undefined && mergePayload !== undefined) {
                throw usageError('--payload and --merge-payload are mutually exclusive');
            }
            if (payload === undefined && mergePayload === undefined) {
                throw usageError('update-range needs --payload or --merge-payload');
            }
            if (mergePayload !== undefined && !isPlainObject(mergePayload)) {
                throw usageError('--merge-payload must be a JSON object');
            }
            const written = await updateRangeFile(target, options.start, options.end, {
                payload,
                mergePayload
            });
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'delete-range') {
            if (options.start === undefined && options.end === undefined) {
                throw usageError('delete-range needs --start or --end');
            }
            const removed = await deleteRangeFile(target, options.start, options.end);
            result = {
                path: target,
                ...removed.result,
                mode: removed.saved ? removed.saved.mode : 'unchanged'
            };
        } else if (command === 'delete-where') {
            if (options.where === undefined) {
                throw usageError('delete-where needs --where JSON');
            }
            const written = await deleteWhereFile(target, parseWhere(options.where));
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'put') {
            const vector = parseVector(options.vector);
            const payload = writePayload(options.payload);
            const written = await putFile(target, requireKey(options.key), vector, payload);
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged',
                file_mb: written.saved ? written.saved.file_mb : null
            };
        } else if (command === 'put-many') {
            const records = parseBatchFile(options.file);
            const written = await putManyFile(target, records);
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged',
                file_mb: written.saved ? written.saved.file_mb : null
            };
        } else if (command === 'batch') {
            const operations = parseOperationsFile(options.file);
            const written = await batchFile(target, operations);
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged',
                file_mb: written.saved ? written.saved.file_mb : null
            };
        } else if (command === 'update') {
            const vector =
                options.vector === undefined ? undefined : parseVector(options.vector);
            const payload = parsePayload(options.payload);
            const mergePayload = parsePayload(options.mergePayload, '--merge-payload');
            if (payload !== undefined && mergePayload !== undefined) {
                throw usageError('--payload and --merge-payload are mutually exclusive');
            }
            if (vector === undefined && payload === undefined && mergePayload === undefined) {
                throw usageError('update needs --vector, --payload, or --merge-payload');
            }
            if (mergePayload !== undefined && !isPlainObject(mergePayload)) {
                throw usageError('--merge-payload must be a JSON object');
            }
            const written = await updateFile(target, requireKey(options.key), {
                vector,
                payload,
                mergePayload,
                create: Boolean(options.create)
            });
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged',
                file_mb: written.saved ? written.saved.file_mb : null
            };
        } else if (command === 'delete') {
            const written = await deleteFile(target, requireKey(options.key));
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'delete-prefix') {
            if (options.prefix === undefined) {
                throw usageError('delete-prefix needs --prefix P');
            }
            const written = await deletePrefixFile(
                target,
                options.prefix,
                parseOptionalLimit(options.limit)
            );
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'clear') {
            const written = await deletePrefixFile(target, '');
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'delete-many') {
            const keys = parseKeys(options.keys);
            const written = await deleteManyFile(target, keys);
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'compare-and-set') {
            const vector = parseVector(options.vector);
            const payload = writePayload(options.payload);
            const written = await compareAndSetFile(
                target,
                requireKey(options.key),
                vector,
                payload,
                {
                    payload: expectedPayload(options.expectedPayload),
                    vectorRaw: options.expectedVector,
                    create: Boolean(options.create)
                }
            );
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'delete-if') {
            const written = await deleteIfFile(target, requireKey(options.key), {
                payload: expectedPayload(options.expectedPayload),
                vectorRaw: options.expectedVector
            });
            result = {
                path: target,
                ...written.result,
                mode: written.saved ? written.saved.mode : 'unchanged'
            };
        } else if (command === 'inspect-shards') {
            if (!target) throw usageError('inspect-shards needs DIR');
            result = await inspectShards(target);
        } else if (command === 'doctor') {
            result = await doctorSidecar(
                options.url,
                options.token,
                options.collection
            );
        } else {
            throw usageError(`unknown command: ${command} (run 'mycelium-db --help')`);
        }
        if (options.json) {
            io.stdout.write(`${JSON.stringify(result)}\n`);
        } else {
            printHuman(command, result, io);
        }
        return EXIT_OK;
    } catch (error) {
        return report(error, options.json, io);
    }
}

function report(error, json, io) {
    const exitCode = error instanceof CliError ? error.exitCode : EXIT_INTEGRITY;
    if (json) {
        io.stderr.write(`${JSON.stringify({ ok: false, code: exitCode, error: error.message })}\n`);
    } else {
        io.stderr.write(`mycelium-db: ${error.message}\n`);
    }
    return exitCode;
}

module.exports = { run, EXIT_OK, EXIT_USAGE, EXIT_MISSING, EXIT_INTEGRITY };

if (require.main === module) {
    run(process.argv.slice(2)).then(
        (code) => {
            process.exitCode = code;
        },
        (error) => {
            process.stderr.write(`mycelium-db: ${error.stack || error.message}\n`);
            process.exitCode = EXIT_INTEGRITY;
        }
    );
}
