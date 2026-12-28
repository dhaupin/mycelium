import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { PayloadIndex, candidateKeys } = require("../integrations/vant/lib/payload-index.js");
const {
  MyceliumSnapshot,
  canonicalJson: snapshotCanonicalJson,
  parseMycs4,
} = require("../integrations/vant/lib/mycelium-snapshot.js");
const { crc32 } = require("../shared/codec-core.js");
import * as laneModule from "../web/functions/api/lanes/_lane.js";
import {
  onRequestPost as onValidatePost,
  validatePayload,
} from "../web/functions/api/lanes/validate.js";
import { onRequestPost as onReceiptPost } from "../web/functions/api/lanes/receipts.js";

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

function writeText(text) {
  const bytes = Buffer.from(text, "utf8");
  return [...writeVarint(bytes.length), ...bytes];
}

function binaryFields(sections) {
  const bytes = [
    ...Buffer.from("MYPI", "utf8"),
    1,
    ...new Array(32).fill(0),
    ...writeVarint(sections.length),
  ];
  for (const [field, values] of sections) {
    bytes.push(...writeText(field), ...writeVarint(values.length));
    for (const [canonical, keyIndexes] of values) {
      bytes.push(...canonical, ...writeVarint(keyIndexes.length));
      for (const index of keyIndexes) bytes.push(...writeVarint(index));
    }
  }
  return Buffer.from(bytes);
}

function binaryIndex(field, values) {
  return binaryFields([[field, values]]);
}

function fakeKvStore() {
  const store = new Map();
  return {
    async get(key) {
      return store.get(key) ?? null;
    },
    async put(key, value) {
      store.set(key, value);
    },
    async delete(key) {
      store.delete(key);
    },
  };
}

test("Node binary payload index keeps an empty-string posting value", () => {
  const data = binaryIndex("label", [[[6, ...writeVarint(0)], [0]]]);
  const index = PayloadIndex.fromBinary(["k0"], data);
  assert.deepEqual([...candidateKeys({ label: "" }, index)], ["k0"]);
  assert.deepEqual([...index.lookup("label", "")], ["k0"]);
});

test("Node binary payload index rejects invalid UTF-8 text like Python", () => {
  const badValue = binaryIndex("label", [[[6, ...writeVarint(2), 0xff, 0xfe], [0]]]);
  assert.throws(() => PayloadIndex.fromBinary(["k0"], badValue), /not UTF-8/);
  const badField = binaryFields([["\u00ff", [[[2], [0]]]]]);
  const raw = Buffer.from(badField);
  const fieldOffset = 4 + 1 + 32 + 1;
  raw[fieldOffset + 1] = 0xff;
  assert.throws(() => PayloadIndex.fromBinary(["k0"], raw), /not UTF-8/);
});

test("Node binary payload index rejects duplicate keys, fields, and values", () => {
  assert.throws(
    () => PayloadIndex.fromBinary(["a", "a"], binaryIndex("f", [[[2], [0]]])),
    /keys must be unique/,
  );
  assert.throws(
    () =>
      PayloadIndex.fromBinary(
        ["k0"],
        binaryFields([
          ["f", [[[2], [0]]]],
          ["f", [[[1], [0]]]],
        ]),
      ),
    /duplicate payload index field/,
  );
  assert.throws(
    () =>
      PayloadIndex.fromBinary(
        ["k0", "k1"],
        binaryIndex("f", [
          [[2], [0]],
          [[2], [1]],
        ]),
      ),
    /duplicate payload index value/,
  );
});

test("edge canonical JSON matches Python ensure_ascii and code-point key order", () => {
  assert.equal(laneModule.canonicalJson({ text: "caf\u00e9" }), '{"text":"caf\\u00e9"}');
  assert.equal(
    laneModule.canonicalJson({ "\ue000": 2, "\u{1f600}": 1 }),
    '{"\\ue000":2,"\\ud83d\\ude00":1}',
  );
  assert.equal(
    laneModule.canonicalJson(["\u00e9", "\n", "\u0001", "\u{1f600}"]),
    '["\\u00e9","\\n","\\u0001","\\ud83d\\ude00"]',
  );
  assert.equal(
    laneModule.canonicalJson({ b: 1, a: { d: [2, 3], c: "x" } }),
    '{"a":{"c":"x","d":[2,3]},"b":1}',
  );
});

test("edge content-type checks the JSON media type exactly", async () => {
  for (const contentType of [
    "text/plain; application/json",
    "application/jsonp",
    "application/json-seq",
  ]) {
    const request = new Request("https://example.test/api/lanes/validate", {
      method: "POST",
      headers: { "content-type": contentType },
      body: "{}",
    });
    assert.equal((await onValidatePost({ request, env: {} })).status, 415, contentType);

    const receiptRequest = new Request("https://example.test/api/lanes/receipts", {
      method: "POST",
      headers: { "content-type": contentType },
      body: "{}",
    });
    assert.equal(
      (await onReceiptPost({ request: receiptRequest, env: { LANE_GRID_ENABLED: "true" } })).status,
      415,
      contentType,
    );
  }
  const validRequest = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: {
      "content-type": "Application/JSON; charset=UTF-8",
      "cf-connecting-ip": "203.0.113.201",
    },
    body: JSON.stringify(submission),
  });
  const env = { MYCELIUM_LANE_EDGE_KV: fakeKvStore() };
  assert.equal((await onValidatePost({ request: validRequest, env })).status, 200);
});

test("edge validator rejects a non-string corpus_hash", async () => {
  const payload = structuredClone(submission);
  payload.corpus_hash = [submission.corpus_hash];
  const receipt = await validatePayload(payload);
  assert.equal(receipt.valid, false);
  assert.ok(receipt.errors.some((error) => error.includes("corpus_hash")));
});

test("edge spec normalization rejects null where Python rejects it", () => {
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
  for (const field of [
    "spec",
    "residual_bits",
    "block",
    "fit",
    "packing",
    "transform_seed",
    "transform_spec",
  ]) {
    assert.throws(() => laneModule.normalizeSpec({ ...base, [field]: null }), field);
  }
  for (const field of ["spec", "candidate_budget", "nprobe", "policy", "rerank"]) {
    const search = {
      spec: 1,
      policy: "ivf",
      candidate_budget: 8,
      nprobe: 2,
      rerank: "none",
      [field]: null,
    };
    assert.throws(() => laneModule.normalizeSpec({ ...base, search }), field);
  }
  assert.equal(laneModule.normalizeSpec({ ...base, visibility: null }).kernel, "d4");
  assert.equal(laneModule.normalizeSpec({ ...base, transform: null }).kernel, "d4");
});

test("Node snapshot takes the codec from the descriptor when manifest.codec is absent", () => {
  const vector = [1, 0, 0, 0, 0, 0, 0, 0];
  const snapshot = MyceliumSnapshot.create(
    8,
    [{ key: "a", vector, payload: { label: "one" } }],
    { codec: "packed-d4" },
  );
  const manifest = structuredClone(snapshot.manifest);
  delete manifest.codec;
  const params = {
    dim: 8,
    bits: 6,
    n_blocks: 2,
    code_nbytes: manifest.code_nbytes,
  };
  manifest.codec_descriptor = {
    id: "packed-d4",
    version: 1,
    params,
    digest: crypto
      .createHash("sha256")
      .update(snapshotCanonicalJson(params), "utf8")
      .digest("hex"),
  };
  const rebuilt = new MyceliumSnapshot(Buffer.alloc(0), manifest, snapshot.codes);
  assert.equal(rebuilt.codec, "packed-d4");
  assert.equal(rebuilt.manifest.codec, "packed-d4");
  assert.equal(rebuilt.search(vector, 1)[0].id, "a");
});

test("Node snapshot rejects a directory that runs past the file", () => {
  const header = Buffer.alloc(64);
  Buffer.from("MYCS4\n", "utf8").copy(header, 0);
  header.writeUInt16LE(1, 6);
  header.writeUInt16LE(0, 8);
  header.writeUInt16LE(64, 10);
  header.writeUInt32LE(1, 12);
  header.writeBigUInt64LE(64n, 16);
  header.writeBigUInt64LE(64n, 24);
  header.writeUInt32LE(32, 32);
  header.writeUInt32LE(crc32(header.subarray(0, 36)), 36);
  assert.throws(() => parseMycs4(header), /directory runs past the end/);
});
