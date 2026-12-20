import { readBoundedBody } from "./_body.js";

export const JOB_SCHEMA = "mycelium-browser-job@1";
export const STORE_SCHEMA = "mycelium-lane-receipt@1";
export const MAX_BODY_BYTES = 256 * 1024;
export const MAX_RUNS = 10;
export const MAX_ROWS = 64;
export const RECEIPT_TTL_SECONDS = 30 * 24 * 60 * 60;
export const RECEIPT_COOLDOWN_SECONDS = 60;
export const KEY_PREFIX = "lane:receipt:v1:";
export const RATE_PREFIX = "lane:receipt:rate:v1:";
export const RECEIPT_ID_LENGTH = 32;

const MAX_TASK_ID = 64;
const MAX_CODEC_VERSION = 32;
const MAX_CORPUS_SOURCE = 128;
const MAX_LANE_ID = 128;
const SEARCH_POLICIES = new Set(["flat", "adc", "ivf", "graph", "exact"]);
const RERANK_MODES = new Set(["none", "decoded", "exact"]);
const MAX_CALIBRATION_KIND = 64;
const MAX_CALIBRATION_OPS = 100000;
const MAX_CALIBRATION_DIM = 4096;
const MAX_CALIBRATION_MS = 60000;
const KERNEL_BLOCKS = { d4: 4, e8: 8, "e8-hp": 8, "e8-e8": 8 };
const RECEIPT_ID_PATTERN = new RegExp(`^[0-9a-f]{${RECEIPT_ID_LENGTH}}$`);

// Public, stateless store. The canonical host and the direct Pages origin may
// both call it; no credentials or cookies are accepted.
const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type",
  "access-control-max-age": "86400",
};

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...CORS,
      ...extra,
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

function finiteNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function safeInteger(value) {
  return typeof value === "number" && Number.isSafeInteger(value);
}

function boundedString(value, max) {
  return typeof value === "string" && value.length > 0 && value.length <= max;
}

// Mirrors LaneSpec.from_lane_id, including canonical spelling: a lane id with a
// leading zero or a wrong block is rejected rather than coerced.
export function parseLaneId(value) {
  if (typeof value !== "string" || value.length > MAX_LANE_ID) return null;
  const parts = value.split(".");
  let visibility = "public";
  if (parts.length > 5 && parts[parts.length - 1] === "private") {
    visibility = "private";
    parts.pop();
  }
  let search = null;
  const searchTag = parts[parts.length - 1];
  if (parts.length > 5 && /^search-v\d+-[a-z]+-c\d+-n\d+-r[a-z]+$/.test(searchTag)) {
    const match = /^search-v(\d+)-([a-z]+)-c(\d+)-n(\d+)-r([a-z]+)$/.exec(parts.pop());
    const searchSpec = Number(match[1]);
    const policy = match[2];
    const candidateBudget = Number(match[3]);
    const nprobe = Number(match[4]);
    const rerank = match[5];
    if (searchSpec !== 1) return null;
    if (!SEARCH_POLICIES.has(policy) || !RERANK_MODES.has(rerank)) return null;
    if (!safeInteger(candidateBudget) || candidateBudget < 0) return null;
    if (!safeInteger(nprobe) || nprobe < 0) return null;
    if (policy === "flat" && candidateBudget === 0 && nprobe === 0 && rerank === "none") {
      return null;
    }
    search = {
      spec: searchSpec,
      policy,
      candidate_budget: candidateBudget,
      nprobe,
      rerank,
    };
  }
  let transform = null;
  let transformSeed = 0;
  let transformSpec = 1;
  const tag = parts[parts.length - 1];
  if (parts.length > 5 && /^t\d+-[a-z0-9_]+-s\d+$/.test(tag)) {
    const match = /^t(\d+)-([a-z0-9_]+)-s(\d+)$/.exec(parts.pop());
    transformSpec = Number(match[1]);
    transform = match[2];
    transformSeed = Number(match[3]);
  }
  if (parts.length !== 5 && parts.length !== 6) return null;
  const [kernel, version, dimPart, blockPart, basePart, residualPart] = parts;
  if (!/^v\d+$/.test(version) || !/^d\d+$/.test(dimPart)) return null;
  if (!/^b\d+$/.test(blockPart) || !/^q\d+$/.test(basePart)) return null;
  if (residualPart !== undefined && !/^r\d+$/.test(residualPart)) return null;
  const expectedBlock = KERNEL_BLOCKS[kernel];
  const spec = Number(version.slice(1));
  const dim = Number(dimPart.slice(1));
  const block = Number(blockPart.slice(1));
  const base = Number(basePart.slice(1));
  const residual = residualPart === undefined ? 0 : Number(residualPart.slice(1));
  if (!expectedBlock || spec !== 1) return null;
  if (!safeInteger(dim) || dim <= 0 || dim % expectedBlock) return null;
  if (block !== expectedBlock) return null;
  if (!safeInteger(base) || base < 2 || base > 8) return null;
  if (kernel === "d4" && residualPart !== undefined) return null;
  if (kernel === "e8" && (!safeInteger(residual) || residual < 2 || residual > 8)) return null;
  if (
    (kernel === "e8-hp" || kernel === "e8-e8") &&
    (!safeInteger(residual) || residual < 2 || residual > 16)
  ) {
    return null;
  }
  if (transform !== null) {
    if (transform !== "hadamard" || transformSpec !== 1) return null;
    if ((dim & -dim) < 2) return null;
    if (!safeInteger(transformSeed) || transformSeed < 0 || transformSeed > 0xffffffff) return null;
  }
  const baseId =
    kernel === "d4"
      ? `${kernel}.v1.d${dim}.b${block}.q${base}`
      : `${kernel}.v1.d${dim}.b${block}.q${base}.r${residual}`;
  let canonical = transform === null
    ? baseId
    : `${baseId}.t${transformSpec}-${transform}-s${transformSeed}`;
  if (search !== null) {
    canonical += `.search-v${search.spec}-${search.policy}`;
    canonical += `-c${search.candidate_budget}-n${search.nprobe}`;
    canonical += `-r${search.rerank}`;
  }
  if (visibility === "private") canonical += ".private";
  if (canonical !== value) return null;
  const result = {
    lane_id: canonical,
    kernel,
    dim,
    base_bits: base,
    residual_bits: residual,
    visibility,
  };
  if (transform !== null) {
    result.transform = transform;
    result.transform_seed = transformSeed;
    result.transform_spec = transformSpec;
  }
  if (search !== null) result.search = search;
  return result;
}

function normalizeCorpus(raw, runs, errors) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    errors.push("corpus must be an object");
    return null;
  }
  const dim = raw.dim;
  const train = raw.train;
  const queries = raw.queries;
  const seed = raw.seed;
  const lanes = raw.lanes ?? 0;
  if (!safeInteger(dim) || dim <= 0 || dim % 8 !== 0) {
    errors.push("corpus.dim must be a positive multiple of 8");
  }
  if (!safeInteger(train) || train <= 0) errors.push("corpus.train must be a positive integer");
  if (!safeInteger(queries) || queries <= 0) {
    errors.push("corpus.queries must be a positive integer");
  }
  if (!safeInteger(seed)) errors.push("corpus.seed must be an integer");
  if (!safeInteger(lanes) || lanes < 1 || lanes > MAX_ROWS) {
    errors.push(`corpus.lanes must be 1..${MAX_ROWS}`);
  }
  const source = raw.source;
  if (source !== undefined && !boundedString(source, MAX_CORPUS_SOURCE)) {
    errors.push(`corpus.source must be a string of 1..${MAX_CORPUS_SOURCE} characters`);
  }
  if (raw.runs !== undefined) {
    if (!safeInteger(raw.runs) || raw.runs !== runs) errors.push("corpus.runs must match receipt runs");
  }
  const transform = raw.transform ?? "identity";
  const transformSeed = raw.transform_seed ?? 0;
  const outlierDims = raw.outlier_dims ?? 0;
  const outlierScale = raw.outlier_scale ?? 1;
  const highRecall = raw.high_recall;
  if (transform !== "identity" && transform !== "hadamard") {
    errors.push("corpus.transform must be identity or hadamard");
  }
  if (!safeInteger(transformSeed) || transformSeed < 0 || transformSeed > 0xffffffff) {
    errors.push("corpus.transform_seed must be an unsigned 32-bit integer");
  }
  if (transform === "identity" && transformSeed !== 0) {
    errors.push("corpus.transform_seed must be 0 for identity");
  }
  if (!safeInteger(outlierDims) || outlierDims < 0 || (safeInteger(dim) && outlierDims > dim)) {
    errors.push("corpus.outlier_dims must be an integer within dim");
  }
  if (!finiteNumber(outlierScale) || outlierScale <= 0) {
    errors.push("corpus.outlier_scale must be a positive finite number");
  }
  if (highRecall !== undefined && typeof highRecall !== "boolean") {
    errors.push("corpus.high_recall must be a boolean");
  }
  const normalized = {
    source: source ?? null,
    dim,
    train,
    queries,
    seed,
    lanes,
    runs,
  };
  if (transform !== "identity") {
    normalized.transform = transform;
    normalized.transform_seed = transformSeed;
    normalized.outlier_dims = outlierDims;
    normalized.outlier_scale = outlierScale;
  } else if (outlierDims !== 0 || outlierScale !== 1) {
    normalized.outlier_dims = outlierDims;
    normalized.outlier_scale = outlierScale;
  }
  if (highRecall === true) normalized.high_recall = true;
  return normalized;
}

function normalizeRow(raw, runs, errors, index) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    errors.push(`rows[${index}] must be an object`);
    return null;
  }
  const spec = parseLaneId(raw.lane_id);
  if (!spec) {
    errors.push(`rows[${index}]: invalid lane_id`);
    return null;
  }
  const label = spec.lane_id;
  const bytes = raw.bytes;
  if (!safeInteger(bytes) || bytes <= 0) errors.push(`${label}: bytes must be a positive integer`);
  const mse = raw.mse;
  if (!finiteNumber(mse) || mse < 0) errors.push(`${label}: mse must be a finite non-negative number`);
  const recall = raw.recall_at_10;
  if (!finiteNumber(recall) || recall < 0 || recall > 1) {
    errors.push(`${label}: recall_at_10 must be in [0, 1]`);
  }
  const rowRuns = raw.runs;
  if (runs !== null && (!safeInteger(rowRuns) || rowRuns !== runs)) {
    errors.push(`${label}: runs must match receipt runs`);
  }
  const paretoRuns = raw.pareto_runs;
  if (
    !safeInteger(paretoRuns) ||
    paretoRuns < 0 ||
    (safeInteger(runs) && paretoRuns > runs)
  ) {
    errors.push(`${label}: pareto_runs must be an integer within receipt runs`);
  }
  return {
    lane_id: spec.lane_id,
    kernel: spec.kernel,
    bytes,
    runs: rowRuns,
    pareto_runs: paretoRuns,
    mse,
    recall_at_10: recall,
  };
}

function normalizeParetoIds(raw, rowsById, errors) {
  if (raw === undefined) return [];
  if (!Array.isArray(raw)) {
    errors.push("pareto_ids must be an array");
    return [];
  }
  const seen = new Set();
  const ids = [];
  for (const value of raw) {
    if (typeof value !== "string" || !rowsById.has(value)) {
      errors.push(`pareto_ids references unknown lane ${String(value)}`);
      continue;
    }
    if (seen.has(value)) {
      errors.push(`pareto_ids contains duplicate lane ${value}`);
      continue;
    }
    seen.add(value);
    ids.push(value);
  }
  return ids;
}

function normalizeCalibration(raw, errors) {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    errors.push("calibration must be an object");
    return null;
  }
  if (!boundedString(raw.kind, MAX_CALIBRATION_KIND)) {
    errors.push(`calibration.kind must be a string of 1..${MAX_CALIBRATION_KIND} characters`);
  }
  if (!safeInteger(raw.ops) || raw.ops < 1 || raw.ops > MAX_CALIBRATION_OPS) {
    errors.push(`calibration.ops must be an integer in 1..${MAX_CALIBRATION_OPS}`);
  }
  if (!safeInteger(raw.dim) || raw.dim < 1 || raw.dim > MAX_CALIBRATION_DIM) {
    errors.push(`calibration.dim must be an integer in 1..${MAX_CALIBRATION_DIM}`);
  }
  if (!finiteNumber(raw.elapsed_ms) || raw.elapsed_ms <= 0 || raw.elapsed_ms > MAX_CALIBRATION_MS) {
    errors.push(`calibration.elapsed_ms must be a finite number in (0, ${MAX_CALIBRATION_MS}]`);
  }
  return {
    kind: raw.kind,
    ops: raw.ops,
    dim: raw.dim,
    elapsed_ms: raw.elapsed_ms,
  };
}

function normalizeBestBytes(raw, errors) {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    errors.push("best_bytes must be an object");
    return null;
  }
  const spec = parseLaneId(raw.lane_id);
  if (!spec) {
    errors.push("best_bytes: invalid lane_id");
    return null;
  }
  if (!safeInteger(raw.bytes) || raw.bytes <= 0) {
    errors.push("best_bytes: bytes must be a positive integer");
    return null;
  }
  return { lane_id: spec.lane_id, kernel: spec.kernel, bytes: raw.bytes };
}

export function normalizeReceipt(payload) {
  const errors = [];
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return { receipt: null, errors: ["payload must be an object"] };
  }
  if (payload.schema !== JOB_SCHEMA) errors.push(`schema must be ${JOB_SCHEMA}`);
  if (payload.network !== false) errors.push("browser receipts must declare network=false");
  if (payload.verification === true) {
    errors.push("browser receipts cannot claim verification; a trusted job recomputes");
  }
  if (!boundedString(payload.task_id, MAX_TASK_ID)) {
    errors.push(`task_id must be a string of 1..${MAX_TASK_ID} characters`);
  }
  if (!boundedString(payload.codec_version, MAX_CODEC_VERSION)) {
    errors.push(`codec_version must be a string of 1..${MAX_CODEC_VERSION} characters`);
  }

  const runs = payload.runs ?? payload.corpus?.runs;
  const runsValid = safeInteger(runs) && runs >= 1 && runs <= MAX_RUNS;
  if (!runsValid) errors.push(`runs must be 1..${MAX_RUNS} for a trusted receipt`);

  const corpus = normalizeCorpus(payload.corpus, runsValid ? runs : null, errors);

  if (!Array.isArray(payload.rows) || payload.rows.length === 0) {
    errors.push("receipt has no rows");
  } else if (payload.rows.length > MAX_ROWS) {
    errors.push(`receipt has more than ${MAX_ROWS} rows`);
  }
  const rows = [];
  if (Array.isArray(payload.rows)) {
    payload.rows.forEach((raw, index) => {
      const row = normalizeRow(raw, runsValid ? runs : null, errors, index);
      if (row) rows.push(row);
    });
  }
  const rowsById = new Map();
  for (const row of rows) {
    if (rowsById.has(row.lane_id)) errors.push(`${row.lane_id}: duplicate lane`);
    else rowsById.set(row.lane_id, row);
  }

  const paretoIds = normalizeParetoIds(payload.pareto_ids, rowsById, errors);
  const bestBytes = normalizeBestBytes(payload.best_bytes, errors);
  const calibration = normalizeCalibration(payload.calibration, errors);
  const elapsed = payload.elapsed_ms;

  if (errors.length) return { receipt: null, errors };
  const receipt = {
    schema: JOB_SCHEMA,
    task_id: payload.task_id,
    codec_version: payload.codec_version,
    network: false,
    verification: false,
    runs,
    elapsed_ms: finiteNumber(elapsed) && elapsed >= 0 ? elapsed : null,
    corpus,
    best_bytes: bestBytes,
    pareto_ids: paretoIds,
    rows,
  };
  if (calibration) receipt.calibration = calibration;
  return { receipt, errors };
}

// Device speed is hardware-relative and must not split otherwise identical
// receipts, so calibration is stored but excluded from the canonical id.
export function receiptIdPayload(receipt) {
  if (!receipt || typeof receipt !== "object" || Array.isArray(receipt)) return receipt;
  const { calibration, ...rest } = receipt;
  return rest;
}

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const keys = Object.keys(value).sort();
    const entries = keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`);
    return `{${entries.join(",")}}`;
  }
  return JSON.stringify(value ?? null);
}

export async function receiptId(canonical) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(canonical),
  );
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, RECEIPT_ID_LENGTH);
}

export function receiptKey(id) {
  return `${KEY_PREFIX}${id}`;
}

class StoreUnavailable extends Error {}

async function kvGet(kv, key) {
  try {
    return await kv.get(key);
  } catch {
    throw new StoreUnavailable();
  }
}

async function kvPut(kv, key, value, expirationTtl = RECEIPT_TTL_SECONDS) {
  try {
    await kv.put(key, value, { expirationTtl });
  } catch {
    throw new StoreUnavailable();
  }
}

async function clientKey(request) {
  const ip = request.headers.get("cf-connecting-ip") || "local";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ip));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function storedReceipt(value) {
  if (typeof value !== "string") return null;
  if (new TextEncoder().encode(value).byteLength > MAX_BODY_BYTES) return null;
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
}

function gridEnabled(env) {
  const value = env?.LANE_GRID_ENABLED;
  return value !== "false" && value !== "0";
}

function readiness(kv, enabled) {
  return {
    schema: STORE_SCHEMA,
    status: !enabled ? "disabled" : kv ? "ready" : "degraded",
    enabled,
    job_schema: JOB_SCHEMA,
    kv_bound: Boolean(kv),
    max_body_bytes: MAX_BODY_BYTES,
    max_runs: MAX_RUNS,
    cooldown_seconds: RECEIPT_COOLDOWN_SECONDS,
    ttl_seconds: RECEIPT_TTL_SECONDS,
    note: "Data-only receipt store. No command is executed and no compute runs here.",
  };
}

export async function onRequestOptions() {
  return new Response(null, { status: 204, headers: CORS });
}

export async function onRequestGet({ request, env } = {}) {
  const kv = env?.MYCELIUM_LANE_EDGE_KV || env?.LANE_EDGE_KV || null;
  const enabled = gridEnabled(env);
  const id = request ? new URL(request.url).searchParams.get("id") : null;
  if (id === null) return json(readiness(kv, enabled), 200);
  if (!RECEIPT_ID_PATTERN.test(id)) {
    return json({ error: "invalid receipt id" }, 400);
  }
  if (!kv) return json({ error: "receipt store unavailable" }, 503);
  let value;
  try {
    value = await kvGet(kv, receiptKey(id));
  } catch {
    return json({ error: "receipt store unavailable" }, 503);
  }
  if (!value) return json({ error: "receipt not found" }, 404);
  const receipt = storedReceipt(value);
  if (!receipt) return json({ error: "receipt store unavailable" }, 503);
  return json({ schema: STORE_SCHEMA, status: "found", receipt_id: id, receipt }, 200);
}

export async function onRequestPost({ request, env } = {}) {
  if (!gridEnabled(env)) return json({ error: "grid disabled" }, 503);
  const contentType = (request.headers.get("content-type") || "").toLowerCase();
  if (!contentType.includes("application/json")) {
    return json({ error: "content-type must be application/json" }, 415);
  }
  const declared = Number(request.headers.get("content-length") || 0);
  if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) {
    return json({ error: "payload too large" }, 413);
  }
  let body;
  try {
    body = await readBoundedBody(request, MAX_BODY_BYTES);
  } catch {
    return json({ error: "invalid JSON" }, 400);
  }
  if (!body.ok) return json({ error: "payload too large" }, 413);

  let payload;
  try {
    payload = JSON.parse(body.text);
  } catch {
    return json({ error: "invalid JSON" }, 400);
  }
  const { receipt, errors } = normalizeReceipt(payload);
  if (errors.length) return json({ schema: STORE_SCHEMA, status: "invalid", errors }, 400);

  const canonical = canonicalJson(receipt);
  const id = await receiptId(canonicalJson(receiptIdPayload(receipt)));
  const key = receiptKey(id);
  const kv = env?.MYCELIUM_LANE_EDGE_KV || env?.LANE_EDGE_KV || null;
  if (!kv) return json({ error: "receipt store unavailable" }, 503);

  let duplicate = false;
  let stored = receipt;
  try {
    const existing = await kvGet(kv, key);
    if (existing) {
      const previous = storedReceipt(existing);
      if (!previous) return json({ error: "receipt store unavailable" }, 503);
      duplicate = true;
      stored = previous;
    } else {
      // Bound write volume on the free tier. A duplicate is returned before the
      // gate so an idempotent retry still succeeds.
      const rateKey = `${RATE_PREFIX}${await clientKey(request)}`;
      if (await kvGet(kv, rateKey)) {
        return json(
          { error: "cooldown" },
          429,
          { "retry-after": String(RECEIPT_COOLDOWN_SECONDS) },
        );
      }
      await kvPut(kv, rateKey, "1", RECEIPT_COOLDOWN_SECONDS);
      await kvPut(kv, key, canonical);
    }
  } catch {
    return json({ error: "receipt store unavailable" }, 503);
  }

  return json(
    {
      schema: STORE_SCHEMA,
      status: "stored",
      receipt_id: id,
      duplicate,
      ttl_seconds: RECEIPT_TTL_SECONDS,
      receipt: stored,
    },
    200,
  );
}
