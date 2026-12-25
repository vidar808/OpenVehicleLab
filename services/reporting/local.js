// Local test harness only. Neither Worker imports this module.
import { readFile } from "node:fs/promises";
import { setTimeout as sleep } from "node:timers/promises";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

export const endpoint = "https://reports.invalid/v1/reports";

export function sample() {
  return {
    version: 1, consent: true, evidence: "synthetic", submissionId: crypto.randomUUID(),
    adapter: "wican-pro-demo", variant: "sample-hybrid", feature: "coolant", outcome: "no-reply"
  };
}

export async function withPilot(run) {
  const modules = name => [name, "report"].map(file => ({ type: "ESModule", path: `src/${file}.js` }));
  const common = {
    compatibilityDate: "2025-12-01",
    outboundService: () => new Response(null, { status: 403 })
  };
  const mf = new Miniflare(convertV4MiniflareOptions({
    host: "127.0.0.1", port: Number(process.env.PILOT_PORT ?? 8101), cf: false,
    workers: [
      {
        ...common, name: "intake", modules: modules("intake"),
        bindings: { INTAKE_MODE: "synthetic-only" },
        ratelimits: { LIMITER: { namespace_id: "1", simple: { limit: 30, period: 60 } } },
        queueProducers: { REPORTS: "synthetic-reports" }
      },
      {
        ...common, name: "review", modules: modules("review"),
        queueConsumers: { "synthetic-reports": { maxBatchSize: 1, maxRetries: 3 } },
        d1Databases: { DB: "pilot" }
      }
    ]
  }));
  try {
    const db = await mf.getD1Database("DB", "review");
    const schema = await readFile(new URL("./schema.sql", import.meta.url), "utf8");
    for (const stmt of schema.split(";").map(s => s.trim()).filter(Boolean)) {
      await db.prepare(stmt).run();
    }
    const send = report => mf.dispatchFetch(endpoint, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(report)
    });
    const rows = async () => (await db.prepare(
      "SELECT report FROM synthetic_reports WHERE expires_ms > ?"
    ).bind(Date.now()).all()).results.map(row => JSON.parse(row.report));
    const waitForRows = async count => {
      for (let i = 0; i < 100; i++) {
        const data = await rows();
        if (data.length >= count) return data;
        await sleep(50);
      }
      throw new Error("Timed out waiting for private queue delivery");
    };
    return await run({ send, rows, waitForRows, mf, db });
  } finally {
    await mf.dispose();
  }
}
