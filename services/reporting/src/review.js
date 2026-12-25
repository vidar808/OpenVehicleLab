import { validReport } from "./report.js";

const retention = 24 * 60 * 60 * 1000;

export default {
  async queue(batch, env) {
    for (const message of batch.messages) {
      const report = message.body;
      const accepted = message.timestamp.getTime();
      const expires = accepted + retention;
      if (!validReport(report) || !Number.isFinite(accepted) || expires <= Date.now()) {
        message.ack();
        continue;
      }
      try {
        const result = await env.DB.prepare(
          "INSERT INTO synthetic_reports (submission_id, report, expires_ms) VALUES (?, ?, ?) " +
          "ON CONFLICT(submission_id) DO NOTHING"
        ).bind(report.submissionId, JSON.stringify(report), expires).run();
        if (result.success !== true) throw new Error("Write failed");
        message.ack();
      } catch {
        message.retry();
      }
    }
  },

  async scheduled(event, env) {
    await env.DB.prepare("DELETE FROM synthetic_reports WHERE expires_ms <= ?")
      .bind(event.scheduledTime).run();
  }
};
