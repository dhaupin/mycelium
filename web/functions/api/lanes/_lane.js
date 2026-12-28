// Shared lane kernel table, validation, canonical lane id, and hashing for the
// lane edge functions. Files whose path segment starts with "_" are not routed
// by Pages Functions.

export const MAX_LANE_ID = 128;
export const SUPPORTED_FITS = new Set(["per-block-center-scale"]);
export const SUPPORTED_PACKING = new Set(["little-endian-contiguous"]);
export const SEARCH_POLICIES = new Set(["flat", "adc", "ivf", "graph", "exact"]);
export const RERANK_MODES = new Set(["none", "decoded", "exact"]);
export const SUPPORTED_TRANSFORMS = new Set(["identity", "hadamard"]);

export const KERNEL_TABLE = Object.freeze({
  d4: Object.freeze({
    kernel: "d4",
    family: "d4",
    block: 4,
    codec: "packed-d4",
    base_codec: null,
    base_bits: Object.freeze([2, 8]),
    residual_bits: Object.freeze([0, 0]),
    high_recall: false,
    default_residual_bits: 0,
  }),
  e8: Object.freeze({
    kernel: "e8",
    family: "e8",
    block: 8,
    codec: "packed-residual-e8",
    base_codec: "packed-e8",
    base_bits: Object.freeze([2, 8]),
    residual_bits: Object.freeze([2, 8]),
    high_recall: false,
    default_residual_bits: 5,
  }),
  "e8-hp": Object.freeze({
    kernel: "e8-hp",
    family: "e8",
    block: 8,
    codec: "packed-residual-e8-hp",
    base_codec: null,
    base_bits: Object.freeze([2, 8]),
    residual_bits: Object.freeze([2, 16]),
    high_recall: true,
    default_residual_bits: 10,
  }),
  "e8-e8": Object.freeze({
    kernel: "e8-e8",
    family: "e8",
    block: 8,
    codec: "packed-residual-e8-e8",
    base_codec: null,
    base_bits: Object.freeze([2, 8]),
    residual_bits: Object.freeze([2, 16]),
    high_recall: true,
    default_residual_bits: 10,
  }),
});

export const KERNEL_NAMES = Object.freeze(Object.keys(KERNEL_TABLE));
export const KERNEL_BLOCKS = Object.freeze(
  Object.fromEntries(KERNEL_NAMES.map((kernel) => [kernel, KERNEL_TABLE[kernel].block])),
);
export const KERNEL_FAMILIES = Object.freeze(
  Object.fromEntries(KERNEL_NAMES.map((kernel) => [kernel, KERNEL_TABLE[kernel].family])),
);
export const KERNEL_CODECS = Object.freeze(
  Object.fromEntries(KERNEL_NAMES.map((kernel) => [kernel, KERNEL_TABLE[kernel].codec])),
);
export const HIGH_RECALL_KERNELS = Object.freeze(
  KERNEL_NAMES.filter((kernel) => KERNEL_TABLE[kernel].high_recall),
);
export const HIGH_RECALL_CODECS = Object.freeze(
  HIGH_RECALL_KERNELS.map((kernel) => KERNEL_TABLE[kernel].codec),
);
export const RESIDUAL_CODECS = Object.freeze(
  KERNEL_NAMES.map((kernel) => KERNEL_TABLE[kernel])
    .filter((kernel) => kernel.residual_bits[1] > 0)
    .map((kernel) => kernel.codec),
);

export function kernelEntry(kernelName) {
  if (typeof kernelName !== "string" || !Object.hasOwn(KERNEL_TABLE, kernelName)) {
    return null;
  }
  return KERNEL_TABLE[kernelName];
}

// One validation path for both normalizeSpec and parseLaneId. It returns an
// error string instead of throwing so the parser can fail closed with null.
export function validateKernelFields(
  kernelName,
  { spec = 1, dim, block = 0, baseBits, residualBits = 0 } = {},
) {
  const kernel = kernelEntry(kernelName);
  if (!kernel) return { ok: false, error: "unsupported lane kernel" };
  if (spec !== 1) return { ok: false, error: "unsupported lane spec version" };
  if (block !== 0 && block !== kernel.block) {
    return { ok: false, error: `kernel uses block ${kernel.block}` };
  }
  if (!Number.isSafeInteger(dim) || dim <= 0 || dim % kernel.block !== 0) {
    return { ok: false, error: `dim must be a positive multiple of ${kernel.block}` };
  }
  const [baseMin, baseMax] = kernel.base_bits;
  if (!Number.isSafeInteger(baseBits) || baseBits < baseMin || baseBits > baseMax) {
    return { ok: false, error: `base_bits must be between ${baseMin} and ${baseMax}` };
  }
  const [residualMin, residualMax] = kernel.residual_bits;
  if (residualMax === 0) {
    if (residualBits !== 0) {
      return { ok: false, error: `${kernelName} lanes have no residual bits` };
    }
  } else if (
    !Number.isSafeInteger(residualBits) ||
    residualBits < residualMin ||
    residualBits > residualMax
  ) {
    return {
      ok: false,
      error: `${kernelName} residual_bits must be between ${residualMin} and ${residualMax}`,
    };
  }
  return { ok: true, kernel, block: kernel.block };
}

function numberField(value, fallback) {
  if (value === undefined) return fallback;
  if (value === null) return Number.NaN;
  return Number(value);
}

function normalizeSearch(raw) {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("search must be an object");
  }
  const spec = numberField(raw.spec, 1);
  if (spec !== 1) throw new Error("unsupported search spec version");
  const policy = raw.policy === undefined ? "flat" : String(raw.policy).trim().toLowerCase();
  if (!SEARCH_POLICIES.has(policy)) throw new Error("unsupported search policy");
  const candidateBudget = numberField(raw.candidate_budget, 0);
  const nprobe = numberField(raw.nprobe, 0);
  if (!Number.isSafeInteger(candidateBudget) || candidateBudget < 0) {
    throw new Error("candidate_budget must be a non-negative integer");
  }
  if (!Number.isSafeInteger(nprobe) || nprobe < 0) {
    throw new Error("nprobe must be a non-negative integer");
  }
  const rerank = raw.rerank === undefined ? "none" : String(raw.rerank).trim().toLowerCase();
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

export function normalizeSpec(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("spec must be an object");
  }
  const kernel = String(raw.kernel || "").toLowerCase();
  const spec = numberField(raw.spec, 1);
  const dim = numberField(raw.dim, Number.NaN);
  const block = numberField(raw.block, 0);
  const baseBits = numberField(raw.base_bits, Number.NaN);
  const residualBits = numberField(raw.residual_bits, 0);
  const checked = validateKernelFields(kernel, {
    spec,
    dim,
    block,
    baseBits,
    residualBits,
  });
  if (!checked.ok) throw new Error(checked.error);
  const fit = raw.fit === undefined ? "per-block-center-scale" : raw.fit;
  const packing = raw.packing === undefined ? "little-endian-contiguous" : raw.packing;
  if (!SUPPORTED_FITS.has(fit)) throw new Error("unsupported fit");
  if (!SUPPORTED_PACKING.has(packing)) throw new Error("unsupported packing");
  const normalized = {
    spec,
    kernel,
    dim,
    block: checked.block,
    base_bits: baseBits,
    residual_bits: residualBits,
    fit,
    packing,
  };
  const transform = String(raw.transform || "identity").toLowerCase();
  const transformSeed = numberField(raw.transform_seed, 0);
  const transformSpec = numberField(raw.transform_spec, 1);
  if (transform === "identity") {
    if (transformSeed !== 0 || transformSpec !== 1) {
      throw new Error("identity transform does not take a seed or a transform spec");
    }
  } else {
    if (!SUPPORTED_TRANSFORMS.has(transform)) throw new Error("unsupported transform");
    if (dim % 2 !== 0) throw new Error("hadamard transform requires an even dimension");
    if (
      !Number.isSafeInteger(transformSeed) ||
      transformSeed < 0 ||
      transformSeed > 0xffffffff
    ) {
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
  const kernel = kernelEntry(spec.kernel);
  const suffix = kernel && kernel.residual_bits[1] === 0 ? "" : `.r${spec.residual_bits}`;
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

function safeInteger(value) {
  return typeof value === "number" && Number.isSafeInteger(value);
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
  const [kernelName, version, dimPart, blockPart, basePart, residualPart] = parts;
  if (!/^v\d+$/.test(version) || !/^d\d+$/.test(dimPart)) return null;
  if (!/^b\d+$/.test(blockPart) || !/^q\d+$/.test(basePart)) return null;
  if (residualPart !== undefined && !/^r\d+$/.test(residualPart)) return null;
  const spec = Number(version.slice(1));
  const dim = Number(dimPart.slice(1));
  const block = Number(blockPart.slice(1));
  const base = Number(basePart.slice(1));
  const residual = residualPart === undefined ? 0 : Number(residualPart.slice(1));
  const kernel = kernelEntry(kernelName);
  if (!kernel) return null;
  if (kernel.residual_bits[1] === 0 && residualPart !== undefined) return null;
  const checked = validateKernelFields(kernelName, {
    spec,
    dim,
    block,
    baseBits: base,
    residualBits: residual,
  });
  if (!checked.ok) return null;
  if (transform !== null) {
    if (transform !== "hadamard" || transformSpec !== 1) return null;
    if (dim % 2 !== 0) return null;
    if (!safeInteger(transformSeed) || transformSeed < 0 || transformSeed > 0xffffffff) {
      return null;
    }
  }
  const baseId =
    kernel.residual_bits[1] === 0
      ? `${kernelName}.v1.d${dim}.b${checked.block}.q${base}`
      : `${kernelName}.v1.d${dim}.b${checked.block}.q${base}.r${residual}`;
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
    kernel: kernelName,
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

export function isJsonContentType(value) {
  if (typeof value !== "string") return false;
  return value.split(";", 1)[0].trim().toLowerCase() === "application/json";
}

function compareCodePoints(left, right) {
  let i = 0;
  let j = 0;
  while (i < left.length && j < right.length) {
    const x = left.codePointAt(i);
    const y = right.codePointAt(j);
    if (x !== y) return x < y ? -1 : 1;
    i += x > 0xffff ? 2 : 1;
    j += y > 0xffff ? 2 : 1;
  }
  if (i < left.length) return 1;
  if (j < right.length) return -1;
  return 0;
}

// Python's json.dumps(..., ensure_ascii=True) escapes every non-ASCII code
// point, including supplementary ones as a surrogate pair. Match it so receipt
// ids are the same in Python and on the edge.
function quoteJsonString(value) {
  let out = '"';
  for (const char of value) {
    const code = char.codePointAt(0);
    if (char === '"') out += '\\"';
    else if (char === "\\") out += "\\\\";
    else if (char === "\b") out += "\\b";
    else if (char === "\f") out += "\\f";
    else if (char === "\n") out += "\\n";
    else if (char === "\r") out += "\\r";
    else if (char === "\t") out += "\\t";
    else if (code < 0x20 || code > 0x7e) {
      if (code > 0xffff) {
        const offset = code - 0x10000;
        const high = 0xd800 + (offset >> 10);
        const low = 0xdc00 + (offset & 0x3ff);
        out += `\\u${high.toString(16).padStart(4, "0")}\\u${low.toString(16).padStart(4, "0")}`;
      } else {
        out += `\\u${code.toString(16).padStart(4, "0")}`;
      }
    } else out += char;
  }
  return `${out}"`;
}

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const keys = Object.keys(value).sort(compareCodePoints);
    const entries = keys.map((key) => `${quoteJsonString(key)}:${canonicalJson(value[key])}`);
    return `{${entries.join(",")}}`;
  }
  if (typeof value === "string") return quoteJsonString(value);
  return JSON.stringify(value ?? null);
}

export async function sha256Hex(text) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(text),
  );
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function specHash(spec) {
  return sha256Hex(canonicalJson(spec));
}
