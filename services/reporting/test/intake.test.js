import assert from "node:assert/strict";
import test from "node:test";
import { endpoint, sample } from "../local.js";
import intake from "../src/intake.js";
import { validReport } from "../src/report.js";

const json = { "Content-Type": "application/json" };

async function submit(body, { url = endpoint, method = "POST", headers = json, bindings } = {}) {
  const queued = [];
  const env = {
    INTAKE_MODE: "synthetic-only",
    LIMITER: { limit: async () => ({ success: true }) },
    REPORTS: { send: async report => queued.push(report) },
    ...bindings
  };
  const req = new Request(url, { method, headers, body, duplex: "half" });
  const response = await intake.fetch(req, env);
  assert.equal(response.headers.get("cache-control"), "no-store");
  if (response.status !== 202) assert.deepEqual(queued, []);
  return { response, queued };
}

test("accepts the connection and measurement cases from the synthetic preview", () => {
  for (const adapter of ["other-demo", "wican-pro-demo"]) {
    for (const variant of ["unknown", "sample-gasoline", "sample-hybrid"]) {
      for (const feature of ["rpm", "coolant"]) {
        for (const outcome of ["no-reply", "stale", "decoded", "decode-error", "no-profile"]) {
          assert.ok(validReport({ ...sample(), adapter, variant, feature, outcome }));
        }
      }
    }
    assert.ok(validReport({ ...sample(), adapter, variant: "unknown",
      feature: "connection", outcome: "adapter-unreachable" }));
  }
});

test("a consented report is queued without request metadata", async () => {
  const draft = sample();
  const { response, queued } = await submit(JSON.stringify(draft, null, 2), {
    headers: { "Content-Type": "application/json; charset=UTF-8", "X-Test": "exclude" }
  });
  assert.deepEqual(queued, [draft]);
  assert.equal(response.status, 202);
  assert.deepEqual(await response.json(), { receipt: draft.submissionId, status: "queued" });
});

test("no read route, alternative destination, or query parameters", async () => {
  for (const method of ["GET", "DELETE", "OPTIONS", "PUT"]) {
    const { response } = await submit(undefined, { method });
    assert.equal(response.status, 405);
    assert.equal(response.headers.get("Allow"), "POST");
  }
  for (const url of [endpoint + "?test=x", endpoint + "/", endpoint + "/receipt",
                     endpoint.replace("https:", "http:"), endpoint.replace("reports", "test")]) {
    assert.equal((await submit(JSON.stringify(sample()), { url })).response.status, 404);
  }
});

test("all fields are required, and unknown or inconsistent fields are rejected", async () => {
  const d = sample();
  const invalid = [
    ...Object.keys(d).map(key => ({ [key]: undefined })),
    { version: "1" }, { version: 2 }, { consent: false }, { consent: "true" },
    { evidence: "vehicle" }, { submissionId: "invalid" }, { submissionId: [d.submissionId] },
    { notes: "exclude" }, { vin: "exclude" }, { raw: [] }, { feature: "connection" },
    { adapter: "unlisted" }, { variant: "custom" }, { outcome: "unsupported" },
    { outcome: "adapter-unreachable" }, { outcome: "adapter-unreachable", feature: "connection" }
  ];
  for (const fields of invalid) {
    const { response } = await submit(JSON.stringify({ ...d, ...fields }));
    assert.equal(response.status, 400);
    assert.deepEqual(await response.json(), { error: "invalid_report" });
  }
});

test("malformed or ambiguous bodies and unsupported media never reach the queue", async () => {
  const body = JSON.stringify(sample());
  for (const data of ["", "null", "false", "[]", "{}", "{", body + body, new Uint8Array([255]),
                      body.replace('"consent":true', '"consent":false,"consent":true'),
                      body.replace("coolant", "\\u0063oolant")]) {
    assert.equal((await submit(data)).response.status, 400);
  }
  for (const headers of [{}, { "Content-Type": "text/plain" },
                          { "Content-Type": "application/json;charset=utf-16" },
                          { ...json, "Content-Encoding": "gzip" }]) {
    assert.equal((await submit(body, { headers })).response.status, 415);
  }
});

test("byte limit applies before reading and across chunks without Content-Length", async () => {
  const padded = JSON.stringify(sample()).padEnd(1024);
  const stream = suffix => new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(padded.slice(0, 500)));
      controller.enqueue(new TextEncoder().encode(padded.slice(500) + suffix));
      controller.close();
    }
  });
  assert.equal((await submit(stream(""))).response.status, 202);
  assert.equal((await submit(stream(" "))).response.status, 413);
  assert.equal((await submit(padded, { headers: { ...json, "Content-Length": "1025" } }))
    .response.status, 413);
});

test("pause, missing limiter, overload and queue failure cannot issue a receipt", async () => {
  const down = async () => { throw new Error("internal detail"); };
  for (const bindings of [{ INTAKE_MODE: undefined }, { INTAKE_MODE: "live" },
                          { LIMITER: undefined }, { LIMITER: { limit: down } },
                          { REPORTS: { send: down } }]) {
    const { response } = await submit(JSON.stringify(sample()), { bindings });
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), { error: "unavailable" });
  }
  const { response } = await submit(JSON.stringify(sample()), {
    bindings: { LIMITER: { limit: async () => ({ success: false }) } }
  });
  assert.equal(response.status, 429);
  assert.equal(response.headers.get("Retry-After"), "60");
});
