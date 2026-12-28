import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { PayloadIndex, candidateKeys } = require("../integrations/vant/lib/payload-index.js");
const { MyceliumSnapshot } = require("../integrations/vant/lib/mycelium-snapshot.js");
import * as laneModule from "../web/functions/api/lanes/_lane.js";
import { onRequestPost as onValidatePost } from "../web/functions/api/lanes/validate.js";

const submission = JSON.parse(
  readFileSync(new URL("../labs/data/lane_submission_example.json", import.meta.url)),
);

function writeVarint(value) {
  let remaining = BigInt(value);
  const bytes = [];
  do {
    let byte = Number(remaining & 0x7fn);
    remaining >>= 7n;
    if (remaining) byte |= 0x80;
    bytes.push(byte);
  } while (remaining);
  return bytes;
}

function zigzag(value) {
  const number = BigInt(value);
  return number >= 0n ? number * 2n : -number * 2n - 1n;
}

function writeText(text) {
  const bytes = Buffer.from(text, "utf8");
  return [...writeVarint(bytes.length), ...bytes];
}

function binaryIndex(field, values) {
  const bytes = [
    ...Buffer.from("MYPI", "utf8"),
    1,
    ...new Array(32).fill(0),
    ...writeVarint(1),
    ...writeText(field),
    ...writeVarint(values.length),
  ];
  values.forEach(([canonical, keyIndexes]) => {
    bytes.push(...canonical, ...writeVarint(keyIndexes.length));
    for (const index of keyIndexes) bytes.push(...writeVarint(index));
  });
  return Buffer.from(bytes);
}

test("Node binary payload index keeps 53-bit canonical integer values", () => {
  const values = [
    0,
    1,
    -1,
    2 ** 30 - 1,
    2 ** 30,
    -(2 ** 30) - 1,
    2 ** 31,
    2 ** 40,
    -(2 ** 53 - 1),
    Number.MAX_SAFE_INTEGER,
  ];
  const keys = values.map((_, index) => `k${index}`);
  const data = binaryIndex(
    "num",
    values.map((value, index) => [[3, ...writeVarint(zigzag(value))], [index]]),
  );
  const index = PayloadIndex.fromBinary(keys, data);
  for (const [position, value] of values.entries()) {
    assert.deepEqual(
      [...candidateKeys({ num: value }, index)],
      [`k${position}`],
      `equality lookup for ${value}`,
    );
    assert.ok(
      [...candidateKeys({ num: { $gte: value } }, index)].includes(`k${position}`),
      `ordered lookup for ${value}`,
    );
  }
});

test("Node binary payload index decodes an own __proto__ key safely", () => {
  const objectValue = [
    8,
    ...writeVarint(1),
    ...writeText("__proto__"),
    8,
    ...writeVarint(1),
    ...writeText("polluted"),
    2,
  ];
  const data = binaryIndex("obj", [[objectValue, [0]]]);
  const index = PayloadIndex.fromBinary(["k0"], data);
  const query = JSON.parse('{"__proto__":{"polluted":true}}');
  assert.deepEqual([...candidateKeys({ obj: query }, index)], ["k0"]);
  assert.equal({}.polluted, undefined);
});

test("Node snapshot rejects a malformed codec before a huge matrix allocation", () => {
  const manifest = {
    dim: 4294967296,
    count: 1,
    code_nbytes: 1,
    keys: ["a"],
    payloads: [null],
    codec: "packed-residual-e8",
  };
  assert.throws(
    () => new MyceliumSnapshot(Buffer.alloc(0), manifest, Buffer.alloc(1)),
    (error) =>
      error instanceof Error &&
      error.name !== "RangeError" &&
      /packed-residual-e8 manifest/.test(error.message),
  );
});

test("edge search counts must be safe integers and large hadamard dims stay canonical", async () => {
  const base = {
    spec: 1,
    kernel: "d4",
    dim: 64,
    block: 4,
    base_bits: 6,
    residual_bits: 0,
    fit: "per-block-center-scale",
    packing: "little-endian-contiguous",
  };
  const hugeBudget = structuredClone(base);
  hugeBudget.search = {
    spec: 1,
    policy: "ivf",
    candidate_budget: 1e21,
    nprobe: 0,
    rerank: "none",
  };
  assert.throws(() => laneModule.normalizeSpec(hugeBudget), /candidate_budget/);

  const hugeNprobe = structuredClone(base);
  hugeNprobe.search = {
    spec: 1,
    policy: "ivf",
    candidate_budget: 0,
    nprobe: 2 ** 53,
    rerank: "none",
  };
  assert.throws(() => laneModule.normalizeSpec(hugeNprobe), /nprobe/);

  const maxSearch = structuredClone(base);
  maxSearch.search = {
    spec: 1,
    policy: "graph",
    candidate_budget: Number.MAX_SAFE_INTEGER,
    nprobe: Number.MAX_SAFE_INTEGER,
    rerank: "none",
  };
  const normalizedSearch = laneModule.normalizeSpec(maxSearch);
  const searchLane = laneModule.laneId(normalizedSearch);
  assert.equal(laneModule.parseLaneId(searchLane)?.lane_id, searchLane);

  const bigDim = {
    ...base,
    dim: 4294967296,
    transform: "hadamard",
    transform_seed: 123,
    transform_spec: 1,
  };
  const normalized = laneModule.normalizeSpec(bigDim);
  const lane = "d4.v1.d4294967296.b4.q6.t1-hadamard-s123";
  assert.equal(laneModule.laneId(normalized), lane);
  assert.equal(laneModule.parseLaneId(lane)?.lane_id, lane);
  assert.equal(
    await laneModule.specHash(normalized),
    "66d9d1f997289906f860d6f6c487f8f8c44fc8c75b9f402c3532fff9c024cf33",
  );
});

test("edge validate accepts a case-insensitive JSON content type", async () => {
  const store = new Map();
  const env = {
    MYCELIUM_LANE_EDGE_KV: {
      async get(key) {
        return store.get(key) ?? null;
      },
      async put(key, value) {
        store.set(key, value);
      },
      async delete(key) {
        store.delete(key);
      },
    },
  };
  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: {
      "content-type": "Application/JSON; charset=UTF-8",
      "cf-connecting-ip": "198.51.100.77",
    },
    body: JSON.stringify(submission),
  });
  const response = await onValidatePost({ request, env });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "measured");
});
