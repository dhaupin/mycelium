import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { MAX_BODY_BYTES, onRequestGet, onRequestPost, specHash, validatePayload } from "../functions/api/lanes/validate.js";

const submission = JSON.parse(
  readFileSync(new URL("../labs/data/lane_submission_example.json", import.meta.url)),
);

test("edge canonical hash matches the Python LaneSpec hash", async () => {
  assert.equal(await specHash(submission.spec), submission.spec_hash);
});

test("edge validator accepts a data-only submission", async () => {
  const receipt = await validatePayload(submission);
  assert.equal(receipt.valid, true);
  assert.equal(receipt.status, "measured");
  assert.equal(receipt.lane_id, submission.spec.kernel === "d4" ? "d4.v1.d64.b4.q2" : "");
});

test("edge validator rejects tampering and non-finite metrics", async () => {
  const tampered = structuredClone(submission);
  tampered.spec_hash = "0".repeat(64);
  assert.equal((await validatePayload(tampered)).valid, false);

  const nonFinite = structuredClone(submission);
  nonFinite.metrics.mse = Number.NaN;
  assert.equal((await validatePayload(nonFinite)).valid, false);
});

test("edge handlers return readiness and a bounded receipt", async () => {
  const ready = await onRequestGet();
  assert.equal(ready.status, 200);
  assert.equal((await ready.json()).status, "ready");

  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(submission),
  });
  const response = await onRequestPost({ request });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "measured");

  const tooLarge = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-length": String(MAX_BODY_BYTES + 1) },
    body: "{}",
  });
  assert.equal((await onRequestPost({ request: tooLarge })).status, 413);
});

test("edge cooldown blocks a second request and denies repeat failures", async () => {
  const { EdgeLimiter } = await import("../functions/api/lanes/validate.js");
  const store = new Map();
  const kv = {
    async get(key) { return store.get(key) ?? null; },
    async put(key, value) { store.set(key, value); },
    async delete(key) { store.delete(key); },
  };
  const env = { LANE_EDGE_KV: kv };
  const call = () => new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": "203.0.113.10" },
    body: JSON.stringify(submission),
  });
  assert.equal((await onRequestPost({ request: call(), env })).status, 200);
  assert.equal((await onRequestPost({ request: call(), env })).status, 429);

  const limiter = new EdgeLimiter(null, { cooldownSeconds: 0, failureLimit: 2, denySeconds: 60 });
  assert.equal((await limiter.check("bad-client")).ok, true);
  await limiter.record("bad-client", false);
  await limiter.record("bad-client", false);
  const denied = await limiter.check("bad-client");
  assert.equal(denied.ok, false);
  assert.equal(denied.status, 403);
});

test("edge rejects a non-JSON content type", async () => {
  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "text/plain" },
    body: "{}",
  });
  assert.equal((await onRequestPost({ request })).status, 415);
});
