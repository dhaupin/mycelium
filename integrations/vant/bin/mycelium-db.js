#!/usr/bin/env node
/**
 * T55: read-only Mycelium DB CLI for Node.
 *
 * Reads `MYCS3` portable snapshots and portable shard exports through the
 * existing `mycelium-snapshot` and `sharded-snapshot` readers. It never opens
 * the live `.npz` database, writes files, or starts a sidecar.
 *
 *   mycelium-db inspect FILE [--json]
 *   mycelium-db search FILE|DIR --vector JSON --k N [--where JSON] [--json]
 *   mycelium-db scan FILE|DIR [--prefix P] [--where JSON] [--limit N]
 *       [--after KEY] [--reverse] [--vectors] [--json]
 *   mycelium-db verify FILE [--json]
 *   mycelium-db inspect-shards DIR [--json]
 *
 * Exit codes: 0 ok, 2 usage/validation, 3 missing/not found,
 * 5 integrity/verification failure.
 */
'use strict';

const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');
const { ShardedSnapshot } = require('../lib/sharded-snapshot');
const { compileWhere } = require('../lib/payload-filter');

const EXIT_OK = 0;
const EXIT_USAGE = 2;
const EXIT_MISSING = 3;
const EXIT_INTEGRITY = 5;

const CODECS = new Set(['packed-residual-e8', 'packed-d4']);
const USAGE = `usage:
  mycelium-db inspect FILE [--json]
  mycelium-db search FILE|DIR --vector JSON --k N [--where JSON] [--json]
  mycelium-db scan FILE|DIR [--prefix P] [--where JSON] [--limit N]
      [--after KEY] [--reverse] [--vectors] [--json]
  mycelium-db verify FILE [--json]
  mycelium-db inspect-shards DIR [--json]`;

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
        vector: undefined,
        k: undefined,
        where: undefined,
        prefix: undefined,
        limit: undefined,
        after: undefined,
        reverse: false,
        vectors: false,
        positional: []
    };
    for (let index = 0; index < argv.length; index += 1) {
        const arg = argv[index];
        if (arg === '--json') {
            options.json = true;
        } else if (arg === '--help' || arg === '-h') {
            options.help = true;
        } else if (arg === '--reverse' || arg === '--vectors') {
            options[arg.slice(2)] = true;
        } else if (
            arg === '--vector' ||
            arg === '--k' ||
            arg === '--where' ||
            arg === '--prefix' ||
            arg === '--limit' ||
            arg === '--after'
        ) {
            const value = argv[index + 1];
            if (value === undefined || value.startsWith('--')) {
                throw usageError(`${arg} needs a value`);
            }
            options[arg.slice(2)] = value;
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

function compareKeys(left, right) {
    if (left < right) return -1;
    if (left > right) return 1;
    return 0;
}

function scanOptions(options) {
    return {
        prefix: options.prefix,
        where: parseWhere(options.where),
        limit: parseLimit(options.limit),
        after: options.after,
        reverse: Boolean(options.reverse),
        vectors: Boolean(options.vectors)
    };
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

async function inspectFile(file) {
    const snapshot = await loadSnapshot(file);
    return snapshotSummary(snapshot, file);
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
    const candidates = snapshot.search(vector, where.predicate ? snapshot.count : k);
    const results = candidates
        .map((hit) => ({
            ...hit,
            payload: snapshot.payloads[hit.index] || { text: hit.text, metadata: hit.metadata }
        }))
        .filter((hit) => !where.predicate || where.predicate(hit.payload))
        .slice(0, k)
        .map((hit) => ({
            key: hit.id,
            distance: hit.distance,
            score: hit.score,
            payload: hit.payload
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
    const sharded = await ShardedSnapshot.load(directory);
    if (vector.length !== info.dim) {
        throw usageError(`--vector must be ${info.dim}D, got ${vector.length}D`);
    }
    const matches = [];
    sharded.snapshots.forEach((snapshot, shard) => {
        const candidates = snapshot.search(vector, where.predicate ? snapshot.count : k);
        for (const hit of candidates) {
            const payload = snapshot.payloads[hit.index] || {
                text: hit.text,
                metadata: hit.metadata
            };
            if (where.predicate && !where.predicate(payload)) continue;
            matches.push({ ...hit, shard, payload });
        }
    });
    matches.sort(
        (left, right) => left.distance - right.distance || left.id.localeCompare(right.id)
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
    let selected = items;
    if (options.prefix !== undefined) {
        selected = selected.filter((item) => item.key.startsWith(options.prefix));
    }
    if (options.after !== undefined) {
        selected = selected.filter((item) =>
            options.reverse ? compareKeys(item.key, options.after) < 0 : compareKeys(item.key, options.after) > 0
        );
    }
    if (options.where.predicate) {
        selected = selected.filter((item) => options.where.predicate(item.payload));
    }
    const hasMore = selected.length > options.limit;
    const page = selected.slice(0, options.limit);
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
    return scanResult(snapshotScanItems(snapshot), options, snapshot, file, 'single');
}

async function scanShards(directory, options) {
    const info = await inspectShards(directory);
    const sharded = await ShardedSnapshot.load(directory);
    const items = [];
    const seen = new Set();
    sharded.snapshots.forEach((snapshot, shard) => {
        for (const item of snapshotScanItems(snapshot, shard)) {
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

    return {
        ok: true,
        verified: true,
        dir: directory,
        schema: manifest.schema,
        shard_count: sharded.shard_count,
        count: sharded.count,
        dim: sharded.dim,
        bytes: shards.reduce((sum, shard) => sum + shard.bytes, 0),
        storage: manifest.storage,
        shards
    };
}

function payloadPreview(payload) {
    if (payload && typeof payload.text === 'string' && payload.text) return payload.text;
    return JSON.stringify(payload);
}

function printHuman(command, result, io) {
    const write = (line) => io.stdout.write(`${line}\n`);
    if (command === 'inspect') {
        write(`file: ${result.path}`);
        write(`count: ${result.count}`);
        write(`dim: ${result.dim}`);
        write(`codec: ${result.codec}`);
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
        write(`bytes: ${result.bytes}`);
        for (const shard of result.shards) {
            write(`${shard.id}  ${shard.file}  count=${shard.count}  bytes=${shard.bytes}`);
        }
    }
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

    const [command, target] = options.positional;
    if (!command) return report(usageError(`missing command\n${USAGE}`), options.json, io);
    if (options.positional.length > 2) {
        return report(usageError(`unexpected argument: ${options.positional[2]}`), options.json, io);
    }

    try {
        let result;
        if (command === 'inspect' || command === 'verify' || command === 'search' || command === 'scan') {
            if (!target) throw usageError(`${command} needs FILE`);
        }
        if (command === 'inspect') {
            result = await inspectFile(target);
        } else if (command === 'verify') {
            result = await verifyFile(target);
        } else if (command === 'search') {
            const vector = parseVector(options.vector);
            const k = parseTopK(options.k);
            const where = parseWhere(options.where);
            result = await searchFile(target, vector, k, where);
        } else if (command === 'scan') {
            result = await scanFile(target, scanOptions(options));
        } else if (command === 'inspect-shards') {
            if (!target) throw usageError('inspect-shards needs DIR');
            result = await inspectShards(target);
        } else {
            throw usageError(`unknown command: ${command}\n${USAGE}`);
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
