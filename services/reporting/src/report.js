// Only closed, synthetic categories cross the queue boundary.
const fields = [
  "version", "consent", "evidence", "submissionId", "adapter", "variant", "feature", "outcome"
];
const uuid4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export function validReport(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      Object.keys(value).length !== fields.length ||
      !fields.every(key => Object.hasOwn(value, key))) return false;

  const { version, consent, evidence, submissionId, adapter, variant, feature, outcome } = value;
  if (version !== 1 || consent !== true || evidence !== "synthetic" ||
      typeof submissionId !== "string" || !uuid4.test(submissionId) ||
      !["wican-pro-demo", "other-demo"].includes(adapter)) return false;

  if (outcome === "adapter-unreachable") {
    return variant === "unknown" && feature === "connection";
  }
  return ["sample-hybrid", "sample-gasoline", "unknown"].includes(variant) &&
    ["rpm", "coolant"].includes(feature) &&
    ["decoded", "no-reply", "stale", "decode-error", "no-profile"].includes(outcome);
}

export function parseReport(bytes) {
  try {
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    const report = JSON.parse(text);
    // Permitted strings never contain whitespace or escapes. A round trip also
    // catches duplicate keys that JSON.parse would otherwise silently collapse.
    if (validReport(report) && text.replace(/[ \t\r\n]/g, "") === JSON.stringify(report)) {
      return report;
    }
  } catch {
    // Never expose input or parser details in responses or logs.
  }
  return null;
}
