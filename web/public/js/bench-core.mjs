/* B1: fixed, local browser benchmark workloads on the shared codec path.
 *
 * No network, no identifiers, no raw vectors, keys, or payloads leave this
 * module. The worker and the Node example harness both call runBench().
 */

import { decodeE8Into, encodeE8, fitE8 } from './lane-codec.mjs';

export const WORKLOADS = [
  'build',
  'batch-put',
  'search',
  'mixed',
  'delete-compact',
  'reload',
];
export const TIERS = [1_000, 10_000, 100_000, 1_000_000];
export const DEFAULT_SEED = 20261212;
export const DEFAULT_DIM = 32;
export const DEFAULT_QUERIES = 64;
export const DEFAULT_K = 10;
export const MEMORY_BUDGET_MB = 512;
export const SCHEMA = 'mycelium-browser-bench@1';

const CLUSTERS = 8;
const FIT_SAMPLE = 4096;

export class BenchError extends Error {
  constructor(code, message, detail = {}) {
    super(message);
    this.name = 'BenchError';
    this.code = code;
    this.detail = detail;
  }
}

function assert(condition, message) {
  if (!condition) throw new BenchError('invalid_request', message);
}

function nextState(state) {
  return (Math.imul(state, 1664525) + 1013904223) >>> 0;
}

function unit(state) {
  return (state >>> 8) / 16777216;
}

function makeCorpus(count, dim, seed) {
  const values = new Float32Array(count * dim);
  const centers = new Float32Array(CLUSTERS * dim);
  let state = seed >>> 0;
  for (let index = 0; index < centers.length; index += 1) {
    state = nextState(state);
    centers[index] = (unit(state) - 0.5) * 4;
  }
  for (let row = 0; row < count; row += 1) {
    const center = (row % CLUSTERS) * dim;
    const offset = row * dim;
    for (let index = 0; index < dim; index += 1) {
      state = nextState(state);
      values[offset + index] = centers[center + index] + (unit(state) - 0.5) * 0.7;
    }
  }
  return values;
}

function makeQueries(count, dim, seed) {
  return makeCorpus(count, dim, seed ^ 0x9e3779b9);
}

function sampleRows(corpus, count, dim, limit = FIT_SAMPLE) {
  const take = Math.min(count, limit);
  const rows = new Array(take);
  for (let index = 0; index < take; index += 1) {
    const offset = index * dim;
    rows[index] = corpus.subarray(offset, offset + dim);
  }
  return rows;
}

function codeNbytes(dim, baseBits = 6, residualBits = 5) {
  const blocks = dim / 8;
  const base = Math.ceil((blocks * (baseBits * 8 + 1)) / 8);
  const residual = Math.ceil((dim * residualBits) / 8);
  return base + residual + 4;
}

export function estimateMemoryBytes(tier, dim = DEFAULT_DIM) {
  return tier * dim * 4 * 2 + tier * codeNbytes(dim) + 64 * 1024 * 1024;
}

function quantile(sorted, fraction) {
  if (!sorted.length) return null;
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * fraction) - 1));
  return Number(sorted[index].toFixed(3));
}

function summarizeLatencies(latencies) {
  const sorted = [...latencies].sort((left, right) => left - right);
  return {
    count: sorted.length,
    p50_ms: quantile(sorted, 0.5),
    p95_ms: quantile(sorted, 0.95),
    p99_ms: quantile(sorted, 0.99),
    total_ms: Number(sorted.reduce((sum, value) => sum + value, 0).toFixed(3)),
  };
}

function bucket(value, edges, labels) {
  if (value == null || !Number.isFinite(value)) return 'unknown';
  for (let index = 0; index < edges.length; index += 1) {
    if (value <= edges[index]) return labels[index];
  }
  return labels[labels.length - 1];
}

function deviceClass() {
  const nav = typeof navigator === 'object' && navigator ? navigator : {};
  const cores = Number(nav.hardwareConcurrency);
  const memory = Number(nav.deviceMemory);
  const memoryInfo = typeof performance === 'object' && performance.memory
    ? performance.memory
    : null;
  const heapLimit = memoryInfo && Number(memoryInfo.jsHeapSizeLimit)
    ? memoryInfo.jsHeapSizeLimit / (1024 * 1024)
    : null;
  return {
    cores: Number.isFinite(cores) && cores > 0 ? cores : null,
    cores_bucket: bucket(cores, [2, 4, 8, 16], ['1-2', '3-4', '5-8', '9-16', '17+']),
    device_memory_gb: Number.isFinite(memory) && memory > 0 ? memory : null,
    device_memory_bucket: bucket(memory, [2, 4, 8], ['<=2', '3-4', '5-8', '9+']),
    heap_limit_mb: heapLimit == null ? null : Math.round(heapLimit),
    heap_limit_bucket: bucket(heapLimit, [512, 1024, 2048, 4096], ['<=512', '513-1024', '1025-2048', '2049-4096', '4097+']),
  };
}

function heapUsedMb() {
  const memory = typeof performance === 'object' && performance.memory ? performance.memory : null;
  if (!memory || !Number(memory.usedJSHeapSize)) return null;
  return Number((memory.usedJSHeapSize / (1024 * 1024)).toFixed(1));
}

function encodeRange(corpus, start, count, dim, codec, codes, vectors) {
  const latencies = [];
  const batch = Math.max(1, Math.ceil(count / 100));
  let errors = 0;
  for (let begin = start; begin < start + count; begin += batch) {
    const end = Math.min(start + count, begin + batch);
    const started = performance.now();
    for (let row = begin; row < end; row += 1) {
      const offset = row * dim;
      try {
        const vector = corpus.subarray(offset, offset + dim);
        const code = encodeE8(codec, vector);
        codes.set(code, row * codec.nbytes);
        if (vectors) decodeE8Into(codec, code, vectors, offset);
      } catch (error) {
        errors += 1;
      }
    }
    latencies.push(performance.now() - started);
  }
  return { latencies, errors };
}

function searchIndex(index, query, k, dim) {
  const scores = new Float32Array(index.count);
  for (let row = 0; row < index.count; row += 1) {
    const offset = row * dim;
    let sum = 0;
    for (let column = 0; column < dim; column += 1) {
      const delta = index.vectors[offset + column] - query[column];
      sum += delta * delta;
    }
    scores[row] = sum;
  }
  const bestScore = new Float32Array(k).fill(Infinity);
  const bestRow = new Int32Array(k).fill(-1);
  for (let row = 0; row < index.count; row += 1) {
    const score = scores[row];
    if (score >= bestScore[k - 1]) continue;
    let at = k - 1;
    while (at > 0 && score < bestScore[at - 1]) {
      bestScore[at] = bestScore[at - 1];
      bestRow[at] = bestRow[at - 1];
      at -= 1;
    }
    bestScore[at] = score;
    bestRow[at] = row;
  }
  return bestRow;
}

function queriesForTier(tier) {
  if (tier >= 1_000_000) return 8;
  if (tier >= 100_000) return 16;
  return DEFAULT_QUERIES;
}

function compactIndex(index, keepRows) {
  const kept = keepRows.length;
  const vectors = new Float32Array(kept * index.dim);
  const codes = new Uint8Array(kept * index.codec.nbytes);
  for (let position = 0; position < kept; position += 1) {
    const row = keepRows[position];
    vectors.set(index.vectors.subarray(row * index.dim, (row + 1) * index.dim), position * index.dim);
    codes.set(index.codes.subarray(row * index.codec.nbytes, (row + 1) * index.codec.nbytes), position * index.codec.nbytes);
  }
  return { count: kept, dim: index.dim, codec: index.codec, vectors, codes };
}

function runWorkload(workload, tier, seed, dim, queries, k, progress) {
  const queryCount = Math.min(queries, queriesForTier(tier));
  const corpus = makeCorpus(tier, dim, seed);
  const queryCorpus = makeQueries(queryCount, dim, seed);
  const sample = sampleRows(corpus, tier, dim);
  const fitStarted = performance.now();
  const codec = fitE8(sample, dim, 6, 5);
  const fitMs = performance.now() - fitStarted;
  const codes = new Uint8Array(tier * codec.nbytes);
  const vectors = new Float32Array(tier * dim);
  const index = { count: 0, dim, codec, codes, vectors };
  const latencies = [];
  let errors = 0;

  const addRange = (start, count) => {
    const encoded = encodeRange(corpus, start, count, dim, codec, codes, vectors);
    latencies.push(...encoded.latencies);
    errors += encoded.errors;
    index.count = Math.max(index.count, start + count);
    return encoded;
  };

  const searchStarted = () => performance.now();
  const runSearches = (count) => {
    for (let query = 0; query < count; query += 1) {
      const offset = (query % queryCount) * dim;
      const started = searchStarted();
      searchIndex(index, queryCorpus.subarray(offset, offset + dim), k, dim);
      latencies.push(performance.now() - started);
    }
  };

  if (workload === 'build') {
    addRange(0, tier);
  } else if (workload === 'batch-put') {
    const base = Math.floor(tier * 0.9);
    addRange(0, base);
    const rest = tier - base;
    const step = Math.max(1, Math.ceil(rest / 20));
    for (let start = base; start < tier; start += step) {
      const started = performance.now();
      addRange(start, Math.min(step, tier - start));
      latencies.push(performance.now() - started);
      progress({ phase: 'batch-put', done: start + step, total: tier });
    }
  } else if (workload === 'search') {
    addRange(0, tier);
    runSearches(queryCount);
  } else if (workload === 'mixed') {
    const half = Math.floor(tier / 2);
    addRange(0, half);
    const rounds = tier >= 100_000 ? 4 : 8;
    for (let round = 0; round < rounds; round += 1) {
      runSearches(1);
      const started = performance.now();
      addRange(index.count, Math.min(100, tier - index.count));
      latencies.push(performance.now() - started);
      progress({ phase: 'mixed', done: round + 1, total: rounds });
    }
  } else if (workload === 'delete-compact') {
    addRange(0, tier);
    const keep = [];
    for (let row = 0; row < tier; row += 1) if (row % 10 !== 0) keep.push(row);
    const started = performance.now();
    const compacted = compactIndex(index, keep);
    latencies.push(performance.now() - started);
    index.count = compacted.count;
    index.vectors = compacted.vectors;
    index.codes = compacted.codes;
  } else if (workload === 'reload') {
    addRange(0, tier);
    const fresh = new Uint8Array(index.codes);
    const reloaded = new Float32Array(tier * dim);
    const started = performance.now();
    for (let row = 0; row < tier; row += 1) {
      const code = fresh.subarray(row * codec.nbytes, (row + 1) * codec.nbytes);
      decodeE8Into(codec, code, reloaded, row * dim);
    }
    latencies.push(performance.now() - started);
    index.vectors = reloaded;
  } else {
    throw new BenchError('invalid_workload', `unknown workload: ${workload}`);
  }

  const latencySummary = summarizeLatencies(latencies);
  const searchMs = workload === 'search' ? latencySummary.total_ms : null;
  return {
    workload,
    tier,
    seed,
    dim,
    queries: queryCount,
    k,
    fit_ms: Number(fitMs.toFixed(3)),
    latency: latencySummary,
    qps: searchMs ? Number(((queryCount / searchMs) * 1000).toFixed(2)) : null,
    bytes_per_code: codec.nbytes,
    codec: {
      kernel: 'e8',
      base_bits: 6,
      residual_bits: 5,
      codec: codec.codec,
    },
    errors,
    heap_used_mb: heapUsedMb(),
    count: index.count,
  };
}

export async function runBench(options = {}, onProgress = () => {}) {
  const workload = options.workload || 'build';
  const tier = Number(options.tier || 1_000);
  const seed = Number(options.seed == null ? DEFAULT_SEED : options.seed);
  const dim = Number(options.dim || DEFAULT_DIM);
  const queries = Number(options.queries || DEFAULT_QUERIES);
  const k = Number(options.k || DEFAULT_K);
  const memoryBudgetMb = Number(options.memoryBudgetMb || MEMORY_BUDGET_MB);
  const codeVersion = options.codeVersion == null ? 'unknown' : String(options.codeVersion);

  assert(WORKLOADS.includes(workload), `workload must be one of ${WORKLOADS.join(', ')}`);
  assert(TIERS.includes(tier), `tier must be one of ${TIERS.join(', ')}`);
  assert(Number.isInteger(dim) && dim > 0 && dim % 8 === 0, 'dim must be a positive multiple of 8');
  assert(Number.isInteger(k) && k > 0 && k <= 100, 'k must be 1..100');
  assert(Number.isFinite(seed), 'seed must be a number');

  const estimate = estimateMemoryBytes(tier, dim);
  if (estimate > memoryBudgetMb * 1024 * 1024) {
    throw new BenchError(
      'memory_budget_exceeded',
      `${tier.toLocaleString()} rows need about ${Math.ceil(estimate / (1024 * 1024))} MiB; the budget is ${memoryBudgetMb} MiB`,
      { tier, dim, estimate_bytes: estimate, budget_mb: memoryBudgetMb },
    );
  }

  const started = performance.now();
  let result;
  try {
    result = runWorkload(workload, tier, seed, dim, queries, k, onProgress);
  } catch (error) {
    if (error instanceof BenchError) throw error;
    if (error instanceof RangeError) {
      throw new BenchError(
        'allocation_failed',
        `the browser could not allocate the ${tier.toLocaleString()}-row workload`,
        { tier, dim, memory_budget_mb: memoryBudgetMb },
      );
    }
    throw error;
  }
  const wallMs = performance.now() - started;
  return {
    schema: SCHEMA,
    label: 'field',
    generated: new Date().toISOString(),
    engine_path: 'browser-codec-index',
    code_version: codeVersion,
    network: false,
    verification: false,
    consent: 'explicit',
    memory_budget_mb: memoryBudgetMb,
    memory_estimate_mb: Math.ceil(estimate / (1024 * 1024)),
    device_class: deviceClass(),
    wall_ms: Number(wallMs.toFixed(3)),
    ...result,
  };
}
