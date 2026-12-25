import assert from "node:assert/strict";
import { sample, withPilot } from "./local.js";

await withPilot(async ({ send, waitForRows }) => {
  const report = sample();
  console.log("Local synthetic draft", report);
  for (const attempt of ["Initial submission", "Manual retry"]) {
    const res = await send(report);
    assert.equal(res.status, 202);
    const receipt = await res.json();
    assert.deepEqual(receipt, { receipt: report.submissionId, status: "queued" });
    console.log(attempt, receipt);
  }
  const stored = await waitForRows(1);
  assert.deepEqual(stored, [report]);
  console.log("Both submissions were queued. One matching row is visible in local D1.");
  console.log("The retry may still be pending. Run npm test to check duplicate delivery.");
});
