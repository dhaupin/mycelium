import { readBoundedBody } from "./_body.js";

export const SCHEMA = "mycelium-lane-submission@1";
export const RECEIPT_SCHEMA = "mycelium-lane-edge-receipt@1";
export const MAX_BODY_BYTES = 64 * 1024;
export const COOLDOWN_SECONDS = 60;
export const FAILURE_LIMIT = 3;
export const DENY_SECONDS = 600;

const KERNEL_BLOCKS = { d4: 4, e8: 8, "e8-hp": 8, "e8-e8": 8 };
const SEARCH_POLICIES = new Set(["flat", "adc", "ivf", "graph", "exact"]);
const RERANK_MODES = new Set(["none", "decoded", "exact"]);
const REQUIRED_METRICS = [
  "bytes_per_code",
  "compression_ratio",
  "mse",
  "self_hit",
  "fit_ms",
  "encode_ms",
  "decode_ms",
  "search_ms",
];

function normalizeSearch(raw) {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object") throw new Error("search must be an object");
  const spec = Number(raw.spec ?? 1);
  if (spec !== 1) throw new Error("unsupported search spec version");
  const policy = String(raw.policy ?? "flat").trim().toLowerCase();
  if (!SEARCH_POLICIES.has(policy)) throw new Error("unsupported search policy");
  const candidateBudget = Number(raw.candidate_budget ?? 0);
  const nprobe = Number(raw.nprobe ?? 0);
  if (!Number.isInteger(candidateBudget) || candidateBudget < 0) {
    throw new Error("candidate_budget must be a non-negative integer");
  }
  if (!Number.isInteger(nprobe) || nprobe < 0) {
    throw new Error("nprobe must be a non-negative integer");
  }
  const rerank = String(raw.rerank ?? "none").trim().toLowerCase();
  if (!RERANK_MODES.has(rerank)) throw new Error("unsupported rerank mode");
  if (policy === "flat" && candidateBudget === 0 && nprobe === 0 && rerank === "none") {
    return null;
  }
  return {
    spec,
    policy,
    candidate_budget: candidateBudget,
    nprobe,
    rerank,
  };
}

function normalizeSpec(raw) {
  if (!raw || typeof raw !== "object") throw new Error("spec must be an object");
  const kernel = String(raw.kernel || "").toLowerCase();
  const expectedBlock = KERNEL_BLOCKS[kernel];
  if (!expectedBlock) throw new Error("unsupported lane kernel");
  const block = Number(raw.block ?? 0);
  if (block !== 0 && block !== expectedBlock) throw new Error(`kernel uses block ${expectedBlock}`);
  const dim = Number(raw.dim);
  if (!Number.isInteger(dim) || dim <= 0 || dim % expectedBlock) {
    throw new Error(`dim must be a positive multiple of ${expectedBlock}`);
  }
  const baseBits = Number(raw.base_bits);
  if (!Number.isInteger(baseBits) || baseBits < 2 || baseBits > 8) {
    throw new Error("base_bits must be between 2 and 8");
  }
  const residualBits = Number(raw.residual_bits ?? 0);
  if (kernel === "d4" && residualBits !== 0) throw new Error("d4 lanes have no residual bits");
  if (kernel === "e8" && (!Number.isInteger(residualBits) || residualBits < 2 || residualBits > 8)) {
    throw new Error("e8 residual_bits must be between 2 and 8");
  }
  if (
    (kernel === "e8-hp" || kernel === "e8-e8") &&
    (!Number.isInteger(residualBits) || residualBits < 2 || residualBits > 16)
  ) {
    throw new Error(`${kernel} residual_bits must be between 2 and 16`);
  }
  const spec = Number(raw.spec ?? 1);
  if (spec !== 1) throw new Error("unsupported lane spec version");
  const fit = raw.fit ?? "per-block-center-scale";
  const packing = raw.packing ?? "little-endian-contiguous";
  if (fit !== "per-block-center-scale") throw new Error("unsupported fit");
  if (packing !== "little-endian-contiguous") throw new Error("unsupported packing");
  const normalized = {
    spec,
    kernel,
    dim,
    block: expectedBlock,
    base_bits: baseBits,
    residual_bits: residualBits,
    fit,
    packing,
  };
  const transform = String(raw.transform ?? "identity").toLowerCase();
  const transformSeed = Number(raw.transform_seed ?? 0);
  const transformSpec = Number(raw.transform_spec ?? 1);
  if (transform === "identity") {
    if (transformSeed !== 0 || transformSpec !== 1) {
      throw new Error("identity transform does not take a seed or a transform spec");
    }
  } else {
    if (transform !== "hadamard") throw new Error("unsupported transform");
    if ((dim & -dim) < 2) throw new Error("hadamard transform requires an even dimension");
    if (!Number.isInteger(transformSeed) || transformSeed < 0 || transformSeed > 0xffffffff) {
      throw new Error("transform_seed must be an unsigned 32-bit integer");
    }
    if (transformSpec !== 1) throw new Error("unsupported transform spec version");
    normalized.transform = transform;
    normalized.transform_seed = transformSeed;
    normalized.transform_spec = transformSpec;
  }
  const search = normalizeSearch(raw.search);
  if (search) normalized.search = search;
  const visibility = String(raw.visibility ?? "public").trim().toLowerCase();
  if (visibility !== "public" && visibility !== "private") {
    throw new Error("visibility must be public or private");
  }
  if (visibility === "private") normalized.visibility = visibility;
  return normalized;
}

export function laneId(spec) {
  const suffix = spec.kernel === "d4" ? "" : `.r${spec.residual_bits}`;
  let lane = `${spec.kernel}.v${spec.spec}.d${spec.dim}.b${spec.block}.q${spec.base_bits}${suffix}`;
  if (spec.transform && spec.transform !== "identity") {
    lane += `.t${spec.transform_spec || 1}-${spec.transform}-s${spec.transform_seed || 0}`;
  }
  if (spec.search) {
    lane += `.search-v${spec.search.spec}-${spec.search.policy}`;
    lane += `-c${spec.search.candidate_budget}-n${spec.search.nprobe}`;
    lane += `-r${spec.search.rerank}`;
  }
  if (spec.visibility === "private") lane += ".private";
  return lane;
}

function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const fields = Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`);
    return `{${fields.join(",")}}`;
  }
  return JSON.stringify(value);
}

export async function specHash(spec) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(canonicalJson(spec)),
  );
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function metricErrors(metrics) {
  const errors = [];
  if (!metrics || typeof metrics !== "object") return ["metrics must be an object"];
  for (const name of REQUIRED_METRICS) {
    const value = metrics[name];
    if (typeof value !== "number" || !Number.isFinite(value)) {
      errors.push(`metric ${name} must be a finite number`);
      continue;
    }
    if (name === "self_hit" && (value < 0 || value > 1)) errors.push("self_hit must be in [0, 1]");
    if (name === "bytes_per_code" && (!Number.isInteger(value) || value < 1)) {
      errors.push("bytes_per_code must be a positive integer");
    }
    if (name !== "self_hit" && name !== "bytes_per_code" && value < 0) {
      errors.push(`metric ${name} must be non-negative`);
    }
  }
  return errors;
}

export async function validatePayload(payload) {
  const errors = [];
  let spec = null;
  if (!payload || typeof payload !== "object") {
    return { schema: RECEIPT_SCHEMA, valid: false, status: "invalid", errors: ["payload must be an object"] };
  }
  if (payload.schema !== SCHEMA) errors.push(`schema must be ${SCHEMA}`);
  try {
    spec = normalizeSpec(payload.spec);
  } catch (error) {
    errors.push(`invalid spec: ${error.message}`);
  }
  if (spec) {
    const hash = await specHash(spec);
    if (payload.spec_hash !== hash) errors.push("spec_hash does not match the canonical spec");
    if (!/^[0-9a-f]{64}$/.test(String(payload.corpus_hash || ""))) {
      errors.push("corpus_hash must be 64 lowercase hex characters");
    }
  }
  if (typeof payload.code_version !== "string" || !payload.code_version) {
    errors.push("code_version must be a non-empty string");
  }
  if (typeof payload.harness_version !== "string" || !payload.harness_version) {
    errors.push("harness_version must be a non-empty string");
  }
  const command = payload.command;
  if (typeof command !== "string" || !/(lane_sweep|lane_worker)/.test(command)) {
    errors.push("command must name a lane_sweep or lane_worker reproduction command");
  }
  if (payload.submitter !== undefined && typeof payload.submitter !== "string") {
    errors.push("submitter must be a string");
  }
  errors.push(...metricErrors(payload.metrics));
  return {
    schema: RECEIPT_SCHEMA,
    valid: errors.length === 0,
    status: errors.length === 0 ? "measured" : "invalid",
    lane_id: spec ? laneId(spec) : null,
    spec_hash: spec ? await specHash(spec) : null,
    errors,
  };
}


export class EdgeLimiter {
  constructor(env, options = {}) {
    this.kv = env?.MYCELIUM_LANE_EDGE_KV || env?.LANE_EDGE_KV || null;
    this.memory = new Map();
    this.cooldownSeconds = options.cooldownSeconds ?? COOLDOWN_SECONDS;
    this.failureLimit = options.failureLimit ?? FAILURE_LIMIT;
    this.denySeconds = options.denySeconds ?? DENY_SECONDS;
  }

  async _get(key) {
    if (this.kv) return this.kv.get(key);
    const entry = this.memory.get(key);
    if (!entry) return null;
    if (entry.expires <= Date.now()) {
      this.memory.delete(key);
      return null;
    }
    return entry.value;
  }

  async _put(key, value, ttl) {
    if (ttl <= 0) return;
    if (this.kv) {
      await this.kv.put(key, value, { expirationTtl: ttl });
      return;
    }
    this.memory.set(key, { value, expires: Date.now() + ttl * 1000 });
  }

  async _delete(key) {
    if (this.kv) {
      await this.kv.delete(key);
      return;
    }
    this.memory.delete(key);
  }

  async check(clientKey) {
    if (await this._get(`deny:${clientKey}`)) {
      return { ok: false, status: 403, retry_after: this.denySeconds };
    }
    if (await this._get(`cool:${clientKey}`)) {
      return { ok: false, status: 429, retry_after: this.cooldownSeconds };
    }
    return { ok: true };
  }

  async record(clientKey, valid) {
    await this._put(`cool:${clientKey}`, "1", this.cooldownSeconds);
    if (valid) {
      await this._delete(`fail:${clientKey}`);
      return;
    }
    const failures = Number(await this._get(`fail:${clientKey}`) || 0) + 1;
    if (failures >= this.failureLimit) {
      await this._put(`deny:${clientKey}`, "1", this.denySeconds);
    } else {
      await this._put(`fail:${clientKey}`, String(failures), this.denySeconds);
    }
  }
}

const isolateLimiter = new EdgeLimiter(null);

// The route is public and stateless. Both the canonical host and the direct
// Pages origin may call it; no credentials or cookies are accepted.
const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type",
  "access-control-max-age": "86400",
};

async function clientKey(request) {
  const ip = request.headers.get("cf-connecting-ip") || "local";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ip));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...CORS,
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

export async function onRequestGet() {
  return json({
    schema: RECEIPT_SCHEMA,
    status: "ready",
    max_body_bytes: MAX_BODY_BYTES,
    note: "Data-only validation. No command is executed.",
  });
}

export async function onRequestOptions() {
  return new Response(null, { status: 204, headers: CORS });
}

export async function onRequestPost({ request, env }) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > MAX_BODY_BYTES) return json({ error: "payload too large" }, 413);
  if (!(request.headers.get("content-type") || "").includes("application/json")) {
    return json({ error: "content-type must be application/json" }, 415);
  }
  const limiter =
    env?.MYCELIUM_LANE_EDGE_KV || env?.LANE_EDGE_KV
      ? new EdgeLimiter(env)
      : isolateLimiter;
  const key = await clientKey(request);
  const gate = await limiter.check(key);
  if (!gate.ok) {
    return new Response(JSON.stringify({ error: gate.status === 403 ? "client denied" : "cooldown" }), {
      status: gate.status,
      headers: {
        ...CORS,
        "content-type": "application/json; charset=utf-8",
        "cache-control": "no-store",
        "retry-after": String(gate.retry_after),
      },
    });
  }
  let payload;
  try {
    const body = await readBoundedBody(request, MAX_BODY_BYTES);
    if (!body.ok) return json({ error: "payload too large" }, 413);
    payload = JSON.parse(body.text);
  } catch {
    await limiter.record(key, false);
    return json({ error: "invalid JSON" }, 400);
  }
  const receipt = await validatePayload(payload);
  await limiter.record(key, receipt.valid);
  return json(receipt, receipt.valid ? 200 : 400);
}
