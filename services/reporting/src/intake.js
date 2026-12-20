import { parseReport } from "./report.js";

const MAX_BYTES = 1024;
const media = /^application\/json(?:\s*;\s*charset=(?:"utf-8"|utf-8))?$/i;

function reply(status, body, headers = {}) {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store", ...headers } });
}

async function readBounded(body) {
  const bytes = new Uint8Array(MAX_BYTES);
  let used = 0;
  if (body) {
    const reader = body.getReader();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (used + value.byteLength > MAX_BYTES) {
          reader.cancel().catch(() => {});
          return null;
        }
        bytes.set(value, used);
        used += value.byteLength;
      }
    } finally {
      reader.releaseLock();
    }
  }
  return bytes.subarray(0, used);
}

export default {
  async fetch(request, env) {
    const unavailable = () => reply(503, { error: "unavailable" });
    if (env.INTAKE_MODE !== "synthetic-only") return unavailable();
    if (request.url !== "https://reports.invalid/v1/reports") {
      return reply(404, { error: "unknown_route" });
    }
    if (request.method !== "POST") {
      return reply(405, { error: "post_only" }, { Allow: "POST" });
    }

    try {
      // Pilot-wide budget, without client IDs or network addresses.
      const limit = await env.LIMITER.limit({ key: "synthetic-intake" });
      if (limit.success !== true) return reply(429, { error: "slow_down" }, { "Retry-After": "60" });
      if (!media.test(request.headers.get("content-type") ?? "") ||
          request.headers.has("content-encoding")) {
        return reply(415, { error: "json_only" });
      }
      if (Number(request.headers.get("content-length")) > MAX_BYTES) {
        return reply(413, { error: "too_large" });
      }
      const bytes = await readBounded(request.body);
      if (!bytes) return reply(413, { error: "too_large" });
      const report = parseReport(bytes);
      if (!report) return reply(400, { error: "invalid_report" });
      await env.REPORTS.send(report, { contentType: "json" });
      return reply(202, { receipt: report.submissionId, status: "queued" });
    } catch {
      return unavailable();
    }
  }
};
