/* Pure browser/Node lane codec core. No DOM, no network, no fs. */

const DIM_DEFAULT = 64;
const D4_BLOCK = 4;
const E8_BLOCK = 8;
const TWO_PI = Math.PI * 2;

export function makeRng(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

function normal(rng) {
  let u = 0;
  while (u === 0) u = rng();
  const v = rng();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(TWO_PI * v);
}

export function buildCorpus({ dim = DIM_DEFAULT, train = 192, queries = 64, clusters = 6, seed = 39 } = {}) {
  const rng = makeRng(seed);
  const centers = Array.from({ length: clusters }, () => {
    const center = new Float64Array(dim);
    for (let i = 0; i < dim; i += 1) center[i] = normal(rng);
    return center;
  });
  const sample = (label) => {
    const vector = new Float64Array(dim);
    const center = centers[label % clusters];
    for (let i = 0; i < dim; i += 1) vector[i] = center[i] + 0.35 * normal(rng);
    return vector;
  };
  const trainVectors = Array.from({ length: train }, (_, i) => sample(i));
  const queryVectors = Array.from({ length: queries }, (_, i) => sample(i + 1));
  return {
    schema: 'mycelium-local-corpus@1',
    source: `synthetic-local-seed-${seed}`,
    dim,
    train: trainVectors,
    queries: queryVectors,
    clusters,
  };
}

export function laneSpecs(dim = DIM_DEFAULT) {
  const specs = [];
  for (let bits = 2; bits <= 8; bits += 1) specs.push({ kernel: 'd4', dim, baseBits: bits, residualBits: 0 });
  for (let base = 2; base <= 8; base += 1) {
    for (let residual = 2; residual <= 8; residual += 1) {
      specs.push({ kernel: 'e8', dim, baseBits: base, residualBits: residual });
    }
  }
  return specs;
}

export function laneId(spec) {
  return spec.kernel === 'd4'
    ? `d4.v1.d${spec.dim}.b4.q${spec.baseBits}`
    : `e8.v1.d${spec.dim}.b8.q${spec.baseBits}.r${spec.residualBits}`;
}

function roundEven(value) {
  const floor = Math.floor(value);
  const fraction = value - floor;
  if (fraction < 0.5) return floor;
  if (fraction > 0.5) return floor + 1;
  return floor % 2 === 0 ? floor : floor + 1;
}

function nearestD4(point) {
  const rounded = new Int32Array(4);
  let sum = 0;
  for (let i = 0; i < 4; i += 1) {
    rounded[i] = roundEven(point[i]);
    sum += rounded[i];
  }
  if (sum % 2 !== 0) {
    let index = 0;
    let deviation = -1;
    for (let i = 0; i < 4; i += 1) {
      const current = Math.abs(point[i] - rounded[i]);
      if (current > deviation) {
        deviation = current;
        index = i;
      }
    }
    rounded[index] += point[index] >= rounded[index] ? 1 : -1;
  }
  return rounded;
}

function nearestD8(point) {
  const rounded = new Float64Array(8);
  let sum = 0;
  let index = 0;
  let deviation = -1;
  for (let i = 0; i < 8; i += 1) {
    rounded[i] = roundEven(point[i]);
    sum += rounded[i];
    const current = Math.abs(point[i] - rounded[i]);
    if (current > deviation) {
      deviation = current;
      index = i;
    }
  }
  if (sum % 2 !== 0) rounded[index] += point[index] - rounded[index] >= 0 ? 1 : -1;
  return rounded;
}

function nearestE8(point) {
  const integer = nearestD8(point);
  const shifted = new Float64Array(8);
  for (let i = 0; i < 8; i += 1) shifted[i] = point[i] - 0.5;
  const halfRaw = nearestD8(shifted);
  let integerDistance = 0;
  let halfDistance = 0;
  const half = new Float64Array(8);
  for (let i = 0; i < 8; i += 1) {
    half[i] = halfRaw[i] + 0.5;
    const a = point[i] - integer[i];
    const b = point[i] - half[i];
    integerDistance += a * a;
    halfDistance += b * b;
  }
  return integerDistance <= halfDistance ? integer : half;
}

function writeBits(buffer, bitOffset, value, count) {
  for (let i = 0; i < count; i += 1) {
    if ((value >>> i) & 1) {
      const bit = bitOffset + i;
      buffer[bit >> 3] |= 1 << (bit & 7);
    }
  }
}

function readBits(buffer, bitOffset, count) {
  let value = 0;
  for (let i = 0; i < count; i += 1) {
    const bit = bitOffset + i;
    value |= ((buffer[bit >> 3] >> (bit & 7)) & 1) << i;
  }
  return value;
}

function fitCommon(dim, train, blockSize) {
  const blocks = dim / blockSize;
  const center = new Float64Array(dim);
  const scale = new Float64Array(blocks);
  for (let block = 0; block < blocks; block += 1) {
    const start = block * blockSize;
    for (let i = 0; i < blockSize; i += 1) {
      let sum = 0;
      for (const vector of train) sum += vector[start + i];
      center[start + i] = sum / train.length;
    }
  }
  for (let block = 0; block < blocks; block += 1) {
    const start = block * blockSize;
    let maxAbs = 0;
    for (const vector of train) {
      for (let i = 0; i < blockSize; i += 1) {
        maxAbs = Math.max(maxAbs, Math.abs(vector[start + i] - center[start + i]));
      }
    }
    scale[block] = Math.max(maxAbs / ((1 << 8) - 1), 1e-9);
  }
  return { dim, blocks, center, scale };
}

export function fitD4(train, dim = DIM_DEFAULT, bits = 6) {
  if (dim % 4 !== 0) throw new Error('dim must be a multiple of 4');
  if (bits < 2 || bits > 8) throw new Error('bits must be 2..8');
  const base = fitCommon(dim, train, 4);
  const limit = (1 << (bits - 1)) - 1;
  for (let block = 0; block < base.blocks; block += 1) {
    const start = block * 4;
    let maxAbs = 0;
    for (const vector of train) {
      for (let i = 0; i < 4; i += 1) {
        maxAbs = Math.max(maxAbs, Math.abs(vector[start + i] - base.center[start + i]));
      }
    }
    base.scale[block] = Math.max(maxAbs / limit, 1e-9);
  }
  return {
    codec: 'packed-d4', dim, bits, blocks: base.blocks,
    center: base.center, scale: base.scale,
    limit, mask: (1 << bits) - 1, offset: 1 << (bits - 1),
    nbytes: Math.ceil((dim * bits) / 8),
  };
}

export function fitE8(train, dim = DIM_DEFAULT, baseBits = 6, residualBits = 5) {
  if (dim % 8 !== 0) throw new Error('dim must be a multiple of 8');
  if (baseBits < 2 || baseBits > 8) throw new Error('baseBits must be 2..8');
  if (residualBits < 2 || residualBits > 8) throw new Error('residualBits must be 2..8');
  const base = fitCommon(dim, train, 8);
  const limit = (1 << (baseBits - 1)) - 1;
  for (let block = 0; block < base.blocks; block += 1) {
    const start = block * 8;
    let maxAbs = 0;
    for (const vector of train) {
      for (let i = 0; i < 8; i += 1) {
        maxAbs = Math.max(maxAbs, Math.abs(vector[start + i] - base.center[start + i]));
      }
    }
    base.scale[block] = Math.max(maxAbs / limit, 1e-9);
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

export function encodeD4(codec, vector) {
  if (vector.length !== codec.dim) throw new Error('wrong vector dimension');
  const code = new Uint8Array(codec.nbytes);
  let bit = 0;
  for (let block = 0; block < codec.blocks; block += 1) {
    const point = new Float64Array(4);
    for (let i = 0; i < 4; i += 1) {
      point[i] = (vector[block * 4 + i] - codec.center[block * 4 + i]) / codec.scale[block];
    }
    const unit = nearestD4(point);
    for (let i = 0; i < 4; i += 1) unit[i] = Math.max(-codec.limit, Math.min(codec.limit, unit[i]));
    let sum = 0;
    for (let i = 0; i < 4; i += 1) sum += unit[i];
    if (sum % 2 !== 0) {
      let index = 0;
      for (let i = 1; i < 4; i += 1) if (Math.abs(unit[i]) > Math.abs(unit[index])) index = i;
      if (unit[index] > -codec.limit) unit[index] -= 1;
      else unit[index] += 1;
    }
    for (let i = 0; i < 4; i += 1) {
      writeBits(code, bit, unit[i] + codec.offset, codec.bits);
      bit += codec.bits;
    }
  }
  return code;
}

export function decodeD4(codec, code) {
  const out = new Float64Array(codec.dim);
  let bit = 0;
  for (let block = 0; block < codec.blocks; block += 1) {
    for (let i = 0; i < 4; i += 1) {
      const value = readBits(code, bit, codec.bits) - codec.offset;
      bit += codec.bits;
      out[block * 4 + i] = value * codec.scale[block] + codec.center[block * 4 + i];
    }
  }
  return out;
}

export function encodeE8(codec, vector) {
  if (vector.length !== codec.dim) throw new Error('wrong vector dimension');
  const code = new Uint8Array(codec.nbytes);
  const base = new Float64Array(codec.dim);
  const units = new Int32Array(8);
  const scaled = new Float64Array(8);
  let bit = 0;
  for (let block = 0; block < codec.blocks; block += 1) {
    const start = block * 8;
    for (let i = 0; i < 8; i += 1) {
      scaled[i] = (vector[start + i] - codec.baseCenter[start + i]) / codec.baseScale[block];
    }
    const point = nearestE8(scaled);
    let parity = 0;
    for (let i = 0; i < 8; i += 1) {
      if (Math.abs(point[i] - roundEven(point[i])) > 1e-9) parity = 1;
      units[i] = Math.max(-codec.limit, Math.min(codec.limit, Math.floor(point[i])));
    }
    let sum = 0;
    for (let i = 0; i < 8; i += 1) sum += units[i];
    if (sum % 2 !== 0) {
      const order = Array.from({ length: 8 }, (_, i) => i).sort((a, b) => Math.abs(units[b]) - Math.abs(units[a]));
      for (const i of order) {
        if (units[i] < codec.limit) { units[i] += 1; break; }
        if (units[i] > -codec.limit) { units[i] -= 1; break; }
      }
    }
    for (let i = 0; i < 8; i += 1) {
      writeBits(code, bit, units[i] + codec.baseOffset, codec.baseBits);
      bit += codec.baseBits;
    }
    writeBits(code, bit, parity, 1);
    bit += 1;
    for (let i = 0; i < 8; i += 1) {
      base[start + i] = (units[i] + parity * 0.5) * codec.baseScale[block] + codec.baseCenter[start + i];
    }
  }
  if (bit > codec.baseNbytes * 8) throw new Error('E8 base bit packing mismatch');
  const residual = new Float64Array(codec.dim);
  let maxAbs = 0;
  for (let i = 0; i < codec.dim; i += 1) {
    residual[i] = vector[i] - base[i];
    maxAbs = Math.max(maxAbs, Math.abs(residual[i]));
  }
  const scale = Math.max(maxAbs / codec.residualLimit, 1e-12);
  let residualBit = codec.baseNbytes * 8;
  for (let i = 0; i < codec.dim; i += 1) {
    const value = Math.max(-codec.residualLimit - 1, Math.min(codec.residualLimit, roundEven(residual[i] / scale)));
    writeBits(code, residualBit, value + codec.residualOffset, codec.residualBits);
    residualBit += codec.residualBits;
  }
  new DataView(code.buffer).setFloat32(codec.baseNbytes + codec.residualNbytes, scale, true);
  return code;
}

export function decodeE8(codec, code) {
  const out = new Float64Array(codec.dim);
  const view = new DataView(code.buffer, code.byteOffset, code.byteLength);
  const scale = view.getFloat32(codec.baseNbytes + codec.residualNbytes, true);
  let bit = 0;
  for (let block = 0; block < codec.blocks; block += 1) {
    const units = new Float64Array(8);
    for (let i = 0; i < 8; i += 1) {
      units[i] = readBits(code, bit, codec.baseBits) - codec.baseOffset;
      bit += codec.baseBits;
    }
    const parity = readBits(code, bit, 1);
    bit += 1;
    for (let i = 0; i < 8; i += 1) {
      out[block * 8 + i] = (units[i] + parity * 0.5) * codec.baseScale[block] + codec.baseCenter[block * 8 + i];
    }
  }
  let residualBit = codec.baseNbytes * 8;
  for (let i = 0; i < codec.dim; i += 1) {
    const value = readBits(code, residualBit, codec.residualBits) - codec.residualOffset;
    residualBit += codec.residualBits;
    out[i] += value * scale;
  }
  return out;
}

function topK(distances, k) {
  const indices = Array.from({ length: distances.length }, (_, i) => i);
  indices.sort((a, b) => distances[a] - distances[b] || a - b);
  return indices.slice(0, k);
}

export function exactTopK(data, queries, k = 10) {
  return queries.map((query) => {
    const distances = data.map((vector) => {
      let sum = 0;
      for (let i = 0; i < query.length; i += 1) {
        const delta = vector[i] - query[i];
        sum += delta * delta;
      }
      return sum;
    });
    return topK(distances, k);
  });
}

export function evaluateLane(spec, train, queries, truth) {
  const start = performance.now();
  let codec;
  let codes;
  let decoded;
  let queryCodes;
  let decodedQueries;
  if (spec.kernel === 'd4') {
    codec = fitD4(train, spec.dim, spec.baseBits);
    codes = train.map((vector) => encodeD4(codec, vector));
    decoded = codes.map((code) => decodeD4(codec, code));
    queryCodes = queries.map((vector) => encodeD4(codec, vector));
    decodedQueries = queryCodes.map((code) => decodeD4(codec, code));
  } else {
    codec = fitE8(train, spec.dim, spec.baseBits, spec.residualBits);
    codes = train.map((vector) => encodeE8(codec, vector));
    decoded = codes.map((code) => decodeE8(codec, code));
    queryCodes = queries.map((vector) => encodeE8(codec, vector));
    decodedQueries = queryCodes.map((code) => decodeE8(codec, code));
  }
  const fitMs = performance.now() - start;
  let mse = 0;
  for (let i = 0; i < train.length; i += 1) {
    for (let j = 0; j < spec.dim; j += 1) {
      const delta = train[i][j] - decoded[i][j];
      mse += delta * delta;
    }
  }
  mse /= train.length;
  const searchStart = performance.now();
  const predicted = exactTopK(decoded, decodedQueries, 10);
  const searchMs = performance.now() - searchStart;
  let hits = 0;
  for (let i = 0; i < queries.length; i += 1) {
    const expected = new Set(truth[i]);
    for (const id of predicted[i]) if (expected.has(id)) hits += 1;
  }
  return {
    lane_id: laneId(spec),
    kernel: spec.kernel,
    bytes: codec.nbytes,
    mse,
    recall_at_10: hits / (queries.length * 10),
    fit_ms: fitMs,
    search_ms: searchMs,
    encode_ms: 0,
  };
}

export function pareto(rows) {
  return rows.filter((row) => !rows.some((other) => {
    if (other === row) return false;
    const noWorse = other.bytes <= row.bytes && other.mse <= row.mse && other.recall_at_10 >= row.recall_at_10;
    const better = other.bytes < row.bytes || other.mse < row.mse || other.recall_at_10 > row.recall_at_10;
    return noWorse && better;
  })).sort((a, b) => a.bytes - b.bytes || a.mse - b.mse);
}
