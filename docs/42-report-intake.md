# Synthetic report intake

This local pilot exercises the path from an approved sample to a private review queue. It uses invented vehicle variants. The [community observation guide](40-community-validation.md) remains the route for voluntary public summaries. No application submits anything automatically.

## Version 1 contract

Only `POST /v1/reports` accepts a report. Send a single UTF-8 JSON object (maximum 1,024 bytes) with media type `application/json`, optional UTF-8 charset and no content encoding or query string. Use literal ASCII keys and enumerated values, each exactly once. Formatting whitespace between tokens is allowed. The service accepts no notes, identifiers for vehicles or people, attachments, traces or precise timestamps.

```json
{
  "version": 1,
  "consent": true,
  "evidence": "synthetic",
  "submissionId": "affcee90-b48c-4a7a-a336-64f8eee8aff3",
  "adapter": "wican-pro-demo",
  "variant": "sample-hybrid",
  "feature": "coolant",
  "outcome": "no-reply"
}
```

- Each draft gets a random lowercase UUIDv4. Keep it for manual retries of that draft only. A modified draft requires fresh consent and a new ID. Do not derive an ID from a user, device or vehicle.
- Adapter choices are `wican-pro-demo` and `other-demo`. Vehicle choices are `sample-hybrid`, `sample-gasoline` and `unknown`. Select `rpm` or `coolant` for a simulated `decoded`, `no-reply`, `stale`, `decode-error` or `no-profile` result. An `adapter-unreachable` result requires `unknown` and feature `connection`. It says nothing about vehicle support.
- A 202 response includes the submitted ID as a receipt and means the queue accepted the request. It cannot confirm database delivery or compatibility. No lookup by receipt is available. A 4xx response indicates invalid input or rate limiting. A 503 indicates paused intake or a dependency failure. Preserve the local draft on failure.
- The private consumer revalidates each message. The first valid write for an ID wins. A retry during retention cannot change or increase the stored observation count. Invalid messages are discarded and transient storage errors retried. Synthetic data expires after 24 hours from queue acceptance, with hourly cleanup. An ID can be reused after cleanup. No claim of exactly-once delivery extends beyond that window.
