/* Local-data helpers for the browser lab.
 *
 * Everything here runs in the tab.  The module never fetches, uploads, or
 * persists file contents.  It parses user-selected vectors, enforces small
 * deterministic limits before the heavy codec work, splits rows into frozen
 * fit/query sets, and builds a local-only result object that contains hashes
 * and metrics but no raw rows.
 */

import { corpusHashHex, evaluateLocalLane, sha256Hex } from './lane-corpus.mjs';

export const LOCAL_SCHEMA = 'mycelium-local-lane-result@1';

export const LOCAL_LIMITS = Object.freeze({
  maxFileBytes: 8 * 1024 * 1024,
  maxVectors: 5000,
  maxDim: 768,
  maxMemoryBytes: 128 * 1024 * 1024,
  bytesPerCoordinate: 8,
  workingCopies: 4,
});

const NUMBER_TOKEN = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
const MASK = 0xffffffff;

function effectiveLimits(options = {}) {
  const overrides = options.limits && typeof options.limits === 'object' ? options.limits : {};
  const merged = { ...LOCAL_LIMITS, ...overrides };
  for (const key of [
    'maxFileBytes',
    'maxVectors',
    'maxDim',
    'maxMemoryBytes',
    'bytesPerCoordinate',
    'workingCopies',
  ]) {
    const value = Number(merged[key]);
    if (!Number.isInteger(value) || value <= 0) {
      throw new Error(`local limit ${key} must be a positive integer`);
    }
    merged[key] = value;
  }
  return merged;
}

function integerInRange(value, label, minimum, maximum) {
  const number = typeof value === 'string' && value.trim() === '' ? NaN : Number(value);
  if (!Number.isInteger(number) || number < minimum || number > maximum) {
    throw new Error(`${label} must be an integer ${minimum}..${maximum}`);
  }
  return number;
}

/** Estimate working memory before parsing rows into Float64Arrays. */
export function estimateLocalMemory(rowCount, dim, limits = LOCAL_LIMITS) {
  return Number(rowCount) * Number(dim) * Number(limits.bytesPerCoordinate) * Number(limits.workingCopies);
}

function utf8Length(text) {
  return new TextEncoder().encode(text).length;
}

function parseNumberRow(rawRow, rowNumber, state) {
  if (!Array.isArray(rawRow)) {
    throw new Error(`row ${rowNumber} must be an array of numbers`);
  }
  if (rawRow.length === 0) {
    throw new Error(`row ${rowNumber} is empty`);
  }
  if (rawRow.length > state.limits.maxDim) {
    throw new Error(
      `row ${rowNumber} has dim ${rawRow.length}; local data allows at most ${state.limits.maxDim}`,
    );
  }
  if (state.dim === null) state.dim = rawRow.length;
  if (rawRow.length !== state.dim) {
    throw new Error(
      `row ${rowNumber} has dim ${rawRow.length}; expected ${state.dim} (ragged rows are rejected)`,
    );
  }
  const vector = new Float64Array(state.dim);
  for (let index = 0; index < state.dim; index += 1) {
    const value = rawRow[index];
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      throw new Error(`row ${rowNumber} column ${index + 1} must be a finite number`);
    }
    vector[index] = value;
  }
  return vector;
}

function parseRows(rows, state, label = 'data') {
  if (!Array.isArray(rows)) throw new Error(`${label} must be an array of rows`);
  if (rows.length === 0) throw new Error('local data has no rows');
  if (rows.length > state.limits.maxVectors) {
    throw new Error(
      `local data has ${rows.length} rows; the limit is ${state.limits.maxVectors}`,
    );
  }
  const vectors = [];
  for (let index = 0; index < rows.length; index += 1) {
    vectors.push(parseNumberRow(rows[index], index + 1, state));
  }
  return vectors;
}

function parseJsonText(text, state) {
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch (error) {
    throw new Error(`invalid JSON: ${error.message}`);
  }
  if (Array.isArray(parsed)) {
    return { format: 'json', vectors: parseRows(parsed, state) };
  }
  if (parsed && typeof parsed === 'object' && Array.isArray(parsed.vectors)) {
    return { format: 'json', vectors: parseRows(parsed.vectors, state, 'vectors') };
  }
  throw new Error('JSON local data must be an array of rows or an object with a vectors array');
}

function parseJsonlText(text, state) {
  const lines = text.split(/\r?\n/);
  const rows = [];
  lines.forEach((line, index) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    let parsed;
    try {
      parsed = JSON.parse(trimmed);
    } catch (error) {
      throw new Error(`invalid JSONL on line ${index + 1}: ${error.message}`);
    }
    if (Array.isArray(parsed)) {
      rows.push(parsed);
    } else if (parsed && typeof parsed === 'object' && Array.isArray(parsed.vector)) {
      rows.push(parsed.vector);
    } else {
      throw new Error(`JSONL line ${index + 1} must be an array or an object with a vector array`);
    }
    if (rows.length > state.limits.maxVectors) {
      throw new Error(
        `local data has more than ${state.limits.maxVectors} rows; the limit is ${state.limits.maxVectors}`,
      );
    }
  });
  if (rows.length === 0) throw new Error('local data has no rows');
  return { format: 'jsonl', vectors: parseRows(rows, state, 'JSONL') };
}

function parseCsvText(text, state) {
  const lines = text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  if (lines.length === 0) throw new Error('local data has no rows');
  const tokenized = lines.map((line) => line.split(',').map((token) => token.trim()));
  if (tokenized.some((row) => row.some((token) => token.length === 0))) {
    throw new Error('CSV rows must not contain empty values');
  }
  const first = tokenized[0];
  const firstAllNumeric = first.every((token) => NUMBER_TOKEN.test(token));
  const firstHasNumeric = first.some((token) => NUMBER_TOKEN.test(token));
  let dataRows = tokenized;
  // A header is a first row with only column names.  A mixed row such as
  // "1,NaN" is data with an invalid value and must fail as such below.
  if (!firstAllNumeric && !firstHasNumeric) {
    if (tokenized.length === 1) {
      throw new Error('CSV has a header but no data rows');
    }
    if (first.length !== tokenized[1].length) {
      throw new Error(
        `CSV header has ${first.length} columns but data row 1 has ${tokenized[1].length}`,
      );
    }
    dataRows = tokenized.slice(1);
  }
  if (dataRows.length > state.limits.maxVectors) {
    throw new Error(
      `local data has ${dataRows.length} rows; the limit is ${state.limits.maxVectors}`,
    );
  }
  const rows = dataRows.map((tokens, index) => {
    const row = tokens.map((token, column) => {
      if (!NUMBER_TOKEN.test(token)) {
        throw new Error(`CSV row ${index + 1} column ${column + 1} is not a finite number`);
      }
      const value = Number(token);
      if (!Number.isFinite(value)) {
        throw new Error(`CSV row ${index + 1} column ${column + 1} is not a finite number`);
      }
      return value;
    });
    return row;
  });
  if (rows.length === 0) throw new Error('local data has no rows');
  return { format: 'csv', vectors: parseRows(rows, state, 'CSV') };
}

/** SHA-256 over little-endian float32 bytes of every vector, in input order. */
export function localVectorsHash(vectors, dim = null) {
  if (!Array.isArray(vectors) || vectors.length === 0) {
    throw new Error('hash needs at least one vector');
  }
  const width = Number(dim ?? vectors[0].length);
  if (!Number.isInteger(width) || width <= 0) {
    throw new Error('vector dim must be a positive integer');
  }
  const bytes = new Uint8Array(vectors.length * width * 4);
  const view = new DataView(bytes.buffer);
  let offset = 0;
  for (let row = 0; row < vectors.length; row += 1) {
    const vector = vectors[row];
    if (!vector || vector.length !== width) {
      throw new Error(`vector ${row + 1} dimension mismatch`);
    }
    for (let index = 0; index < width; index += 1) {
      const value = vector[index];
      if (!Number.isFinite(value)) {
        throw new Error(`vector ${row + 1} column ${index + 1} is not finite`);
      }
      view.setFloat32(offset, value, true);
      offset += 4;
    }
  }
  return sha256Hex(bytes);
}

/**
 * Parse local numeric vectors.
 *
 * Accepted formats:
 *   - JSON: an array of row arrays, or {"vectors": [[...], ...]}
 *   - JSONL: one row array or {"vector": [...]} object per line
 *   - CSV: comma-separated numeric rows, optional non-numeric header row
 *
 * Limits are checked before codec work.  The result is:
 *   { vectors, rowCount, dim, format, fileBytes, dataHash, limits }
 */
export function parseLocalVectors(text, options = {}) {
  const limits = effectiveLimits(options);
  if (typeof text !== 'string') throw new Error('local data must be text');
  if (text.length > limits.maxFileBytes) {
    throw new Error(
      `local file exceeds the ${limits.maxFileBytes} byte limit before decoding`,
    );
  }
  const byteLength = utf8Length(text);
  if (byteLength > limits.maxFileBytes) {
    throw new Error(
      `local file is ${byteLength} bytes; the limit is ${limits.maxFileBytes} bytes (${Math.round(limits.maxFileBytes / (1024 * 1024))} MiB)`,
    );
  }
  const trimmed = text.trim();
  if (!trimmed) throw new Error('local file is empty');
  const formatChoice = String(options.format ?? 'auto').toLowerCase();
  if (!['auto', 'json', 'jsonl', 'csv'].includes(formatChoice)) {
    throw new Error(`unsupported local data format: ${formatChoice}`);
  }

  let chosen = formatChoice;
  if (chosen === 'auto') {
    if (trimmed.startsWith('[') || trimmed.startsWith('{')) {
      try {
        const parsed = JSON.parse(trimmed);
        if (
          parsed &&
          !Array.isArray(parsed) &&
          typeof parsed === 'object' &&
          !Array.isArray(parsed.vectors) &&
          Array.isArray(parsed.vector)
        ) {
          chosen = 'jsonl';
        } else {
          chosen = 'json';
        }
      } catch {
        chosen = 'jsonl';
      }
    } else {
      chosen = 'csv';
    }
  }

  const state = { dim: null, limits };
  let parsed;
  if (chosen === 'json') parsed = parseJsonText(trimmed, state);
  else if (chosen === 'jsonl') parsed = parseJsonlText(text, state);
  else parsed = parseCsvText(text, state);

  if (parsed.vectors.length === 0) throw new Error('local data has no rows');
  if (state.dim === null) throw new Error('local data has no columns');
  const estimatedMemory = estimateLocalMemory(parsed.vectors.length, state.dim, limits);
  if (estimatedMemory > limits.maxMemoryBytes) {
    throw new Error(
      `local data needs about ${estimatedMemory} bytes of working memory; the limit is ${limits.maxMemoryBytes} bytes (${Math.round(limits.maxMemoryBytes / (1024 * 1024))} MiB)`,
    );
  }
  const dataHash = localVectorsHash(parsed.vectors, state.dim);
  return {
    vectors: parsed.vectors,
    rowCount: parsed.vectors.length,
    dim: state.dim,
    format: parsed.format,
    fileBytes: byteLength,
    dataHash,
    limits: { ...limits },
  };
}

function splitUint32(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x9e3779b9) & MASK;
    let z = state;
    z = Math.imul(z ^ (z >>> 16), 0x85ebca6b) >>> 0;
    z = Math.imul(z ^ (z >>> 13), 0xc2b2ae35) >>> 0;
    return (z ^ (z >>> 16)) >>> 0;
  };
}

/**
 * Deterministically split rows into fit and held-out query sets with a seeded
 * SplitMix32 Fisher-Yates permutation.  The split is disjoint and stable for a
 * given seed, row count, and query count/fraction.
 */
export function splitLocalCorpus(vectors, options = {}) {
  if (!Array.isArray(vectors) || vectors.length === 0) {
    throw new Error('local data has no rows to split');
  }
  const total = vectors.length;
  const seed = integerInRange(options.seed ?? 41, 'seed', 0, 0xffffffff);
  const minTrain = integerInRange(options.minTrain ?? 8, 'minTrain', 1, 1000000);
  const minQueries = integerInRange(options.minQueries ?? 4, 'minQueries', 1, 1000000);
  if (total < minTrain + minQueries) {
    throw new Error(
      `local data has ${total} rows; a split needs at least ${minTrain + minQueries} rows (${minTrain} fit + ${minQueries} queries)`,
    );
  }
  let queryFraction = Number(options.queryFraction ?? 0.25);
  if (!Number.isFinite(queryFraction) || queryFraction <= 0 || queryFraction >= 1) {
    throw new Error('queryFraction must be greater than 0 and less than 1');
  }
  let queryCount;
  if (options.queryCount !== undefined && options.queryCount !== null && options.queryCount !== '') {
    queryCount = integerInRange(options.queryCount, 'queryCount', 1, total);
    if (queryCount < minQueries) {
      throw new Error(`queryCount must be at least ${minQueries}`);
    }
    if (total - queryCount < minTrain) {
      throw new Error(`fit count must be at least ${minTrain}; queryCount ${queryCount} is too large for ${total} rows`);
    }
  } else {
    const desired = Math.round(total * queryFraction);
    queryCount = Math.min(total - minTrain, Math.max(minQueries, desired));
    if (queryCount < minQueries) {
      throw new Error(`fit count must be at least ${minTrain}; ${total} rows cannot hold enough queries`);
    }
    queryFraction = Number((queryCount / total).toFixed(6));
  }
  const order = Array.from({ length: total }, (_, index) => index);
  const next = splitUint32(seed);
  for (let index = total - 1; index > 0; index -= 1) {
    const swapIndex = next() % (index + 1);
    const held = order[index];
    order[index] = order[swapIndex];
    order[swapIndex] = held;
  }
  const queryIndices = order.slice(0, queryCount);
  const trainIndices = order.slice(queryCount);
  return {
    seed,
    row_count: total,
    train_count: trainIndices.length,
    query_count: queryIndices.length,
    query_fraction: queryFraction,
    train_indices: trainIndices,
    query_indices: queryIndices,
    train: trainIndices.map((index) => vectors[index]),
    queries: queryIndices.map((index) => vectors[index]),
  };
}

/**
 * Evaluate one lane on parsed local data and return a local-only result.
 * The result contains hashes, split counts, spec, and metrics; it never
 * contains the input rows and is not a fixed-profile submission.
 */
export function buildLocalLaneResult(fields, parsed, splitOptions = {}) {
  if (!parsed || !Array.isArray(parsed.vectors)) {
    throw new Error('parsed local data is required');
  }
  if (!Number.isInteger(parsed.dim) || parsed.dim <= 0) {
    throw new Error('parsed local data has no dimension');
  }
  if (typeof parsed.dataHash !== 'string' || parsed.dataHash.length !== 64) {
    throw new Error('parsed local data has no data hash');
  }
  const split = splitLocalCorpus(parsed.vectors, splitOptions);
  const corpus = {
    dim: parsed.dim,
    train: split.train,
    queries: split.queries,
    hash: '',
  };
  corpus.hash = corpusHashHex(corpus);
  const evaluation = evaluateLocalLane(fields, corpus);
  const limits = parsed.limits ? { ...parsed.limits } : { ...LOCAL_LIMITS };
  return {
    schema: LOCAL_SCHEMA,
    evidence: 'local',
    verification: 'local-only',
    data_hash: parsed.dataHash,
    corpus_hash: corpus.hash,
    split: {
      method: 'splitmix32-fisher-yates',
      seed: split.seed,
      row_count: parsed.rowCount,
      train_count: split.train_count,
      query_count: split.query_count,
      query_fraction: split.query_fraction,
    },
    source: {
      kind: 'local-file',
      format: parsed.format ?? 'unknown',
      file_bytes: parsed.fileBytes ?? 0,
      rows: parsed.rowCount,
      dim: parsed.dim,
    },
    limits,
    lane_id: evaluation.lane_id,
    spec: evaluation.spec,
    spec_hash: evaluation.spec_hash,
    search_profile: evaluation.search_profile,
    metrics: evaluation.metrics,
    note: 'Local evidence only. The file stayed in this browser tab and was never uploaded. This is not a fixed-profile submission; a maintainer cannot verify data_hash unless the dataset hash is checked elsewhere.',
  };
}
