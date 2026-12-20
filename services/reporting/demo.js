import assert from "node:assert/strict";
import { sample, withPilot } from "./local.js";

await withPilot(async ({ send, waitForRows }) => {
  const report = sample();
  console.log("Local synthetic draft", report);
  for (const attempt of ["Initial submission", "Manual retry"]) {
    const res = await send(report);
    assert.equal(res.status, 202);
    console.log(attempt, await res.json());
  }
  const stored = await waitForRows(1);
  assert.deepEqual(stored, [report]);
  console.log("One synthetic report in local D1. The simulation will now close.");
});
