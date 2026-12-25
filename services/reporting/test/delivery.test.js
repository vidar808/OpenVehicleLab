import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { sample, withPilot } from "../local.js";

const day = 86_400_000;
function message(body, timestamp = Date.now()) {
  return { id: crypto.randomUUID(), timestamp: new Date(timestamp), body, attempts: 1 };
}

test("the documented draft completes a real local Worker, queue and D1 round trip", async () => {
  const guide = await readFile(new URL("../../../docs/42-report-intake.md", import.meta.url), "utf8");
  const draft = JSON.parse(guide.split("```json")[1].split("```")[0]);
  await withPilot(async ({ mf, send, waitForRows }) => {
    assert.deepEqual(Object.keys(await mf.getBindings("intake")).sort(),
      ["INTAKE_MODE", "LIMITER", "REPORTS"]);
    assert.deepEqual(Object.keys(await mf.getBindings("review")), ["DB"]);
    const rejected = await send({ ...draft, consent: false });
    assert.equal(rejected.status, 400);
    const response = await send(draft);
    assert.equal(response.status, 202);
    assert.equal((await response.json()).receipt, draft.submissionId);
    assert.deepEqual(await waitForRows(1), [draft]);
  });
});

test("concurrent duplicate delivery and conflicting retries preserve the first stored draft", async () => {
  await withPilot(async ({ mf, rows, db }) => {
    const worker = await mf.getWorker("review");
    const draft = sample();
    const deliver = item => worker.queue("synthetic-reports", [item]);
    const now = Date.now() - 10000;
    const batch = Array.from({ length: 6 }, () => message(draft, now));
    const results = await Promise.all(batch.map(deliver));
    results.forEach((result, i) => assert.deepEqual(result.explicitAcks, [batch[i].id]));
    await deliver(message({ ...draft, outcome: "decoded" }));
    assert.deepEqual(await rows(), [draft]);
    assert.equal(await db.prepare("SELECT expires_ms FROM synthetic_reports").first("expires_ms"),
      now + day);
  });
});

test("private consumer independently drops invalid and expired messages in a mixed batch", async () => {
  await withPilot(async ({ mf, rows }) => {
    const worker = await mf.getWorker("review");
    const valid = sample();
    const batch = [
      message({ ...sample(), consent: false }), message({ ...sample(), notes: "exclude" }),
      message({ ...sample(), evidence: "vehicle" }), message(sample(), Date.now() - day),
      message(valid)
    ];
    const result = await worker.queue("synthetic-reports", batch);
    assert.deepEqual(result.explicitAcks.sort(), batch.map(m => m.id).sort());
    assert.deepEqual(await rows(), [valid]);
  });
});

test("a failed storage attempt is retried and can recover without losing the report", async () => {
  await withPilot(async ({ mf, db, rows }) => {
    const worker = await mf.getWorker("review");
    const draft = sample();
    const item = message(draft);
    await db.prepare("ALTER TABLE synthetic_reports RENAME TO unavailable").run();
    const failed = await worker.queue("synthetic-reports", [item]);
    assert.deepEqual(failed.explicitAcks, []);
    assert.deepEqual(failed.retryMessages.map(m => m.msgId), [item.id]);
    await db.prepare("ALTER TABLE unavailable RENAME TO synthetic_reports").run();
    const recovered = await worker.queue("synthetic-reports", [{ ...item, attempts: 2 }]);
    assert.deepEqual(recovered.explicitAcks, [item.id]);
    assert.deepEqual(await rows(), [draft]);
  });
});

test("scheduled cleanup removes only rows at or beyond the retention boundary", async () => {
  await withPilot(async ({ mf, db }) => {
    const worker = await mf.getWorker("review");
    const time = Date.now() - 10000;
    const first = sample(), second = sample();
    await worker.queue("synthetic-reports", [message(first, time), message(second, time + 1)]);
    const clean = scheduledTime => worker.scheduled({ scheduledTime, cron: "0 * * * *" });
    const count = () => db.prepare("SELECT count(*) AS n FROM synthetic_reports").first("n");
    await clean(time + day - 1);
    assert.equal(await count(), 2);
    await clean(time + day);
    assert.equal(await count(), 1);
    assert.equal(await db.prepare("SELECT submission_id FROM synthetic_reports").first("submission_id"),
      second.submissionId);
    await clean(time + day + 1);
    assert.equal(await count(), 0);
  });
});

test("local limiter rejects excess requests even when drafts fail validation", async () => {
  await withPilot(async ({ send, rows }) => {
    const invalid = { ...sample(), consent: false };
    // Allow the clock to straddle one fixed-window boundary.
    for (let i = 0; i < 61; i++) {
      const res = await send(invalid);
      await res.text();
      if (res.status === 429) {
        assert.ok(i >= 30);
        assert.equal(res.headers.get("Retry-After"), "60");
        assert.deepEqual(await rows(), []);
        return;
      }
      assert.equal(res.status, 400);
    }
    assert.fail("No rate limit response");
  });
});
