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
- The private consumer revalidates each message. The first valid write for an ID wins. A retry during retention cannot change or increase the stored observation count. Invalid messages are discarded and transient storage errors retried. Synthetic data expires after 24 hours from queue acceptance, with hourly cleanup proposed for persistent storage. An ID can be reused after cleanup. No claim of exactly-once delivery extends beyond that window.

## Run the local pilot

Use the repository's [pinned Node version](../.node-version) and [npm version](../.npm-version). From the project root run the following.

```sh
cd services/reporting
npm ci --ignore-scripts
npm test
npm run demo
```

Installation downloads the locked development dependencies. The demo and tests run locally with no Cloudflare account, API key, domain or vehicle connection. The [harness](../services/reporting/local.js) binds the simulator to loopback on port 8101. Set `PILOT_PORT` to the port assigned to your worktree when different. It uses the simulator's internal dispatch to `https://reports.invalid/v1/reports`. That reserved hostname is the only destination the worker accepts. There is no remote configuration or deploy script.

The [demo](../services/reporting/demo.js) submits the same synthetic draft twice and checks that both queue receipts match its ID. It stops when it sees one matching row in the temporary D1 database. The retry may still be pending at that point.

Use `npm test` to check duplicate handling. The [delivery tests](../services/reporting/test/delivery.test.js) wait for all six concurrent deliveries and a conflicting retry, then check that the original row and expiry are unchanged. They also simulate a storage outage and recovery. The required [Dashboard and generated files job](../.github/workflows/tests.yml) runs the reporting tests on pull requests.

## What each component can access

| Component | Responsibilities | Bindings |
| --- | --- | --- |
| [Intake worker](../services/reporting/src/intake.js) | Check the destination, method, size, encoding, consent and closed field list. Return success only after the queue accepts the report. | Mode flag, rate limiter and queue producer |
| [Private consumer](../services/reporting/src/review.js) | Check the same field list again, discard invalid or expired messages, insert a valid report once, and request retries on storage failure. No HTTP handler. | Dedicated local D1 database with [test schema](../services/reporting/schema.sql) |
| Local harness | Install the temporary database, invoke the worker and inspect sample rows. Deny outbound worker fetches. | Both workers, accessible to the test process only |

The [shared validator](../services/reporting/src/report.js) rejects duplicate keys, unknown fields, free text, incorrect types and conflicting adapter outcomes. The worker returns generic errors without echoing input. The mode must equal `synthetic-only`. Removing that value pauses new intake. Existing queued messages can still drain. The harness uses one shared limit of 30 attempts per minute with no client fingerprint. The local consumer requests up to three retries. After exhaustion a report may be lost. No public reporting endpoint or receipt history is provided.

The harness filters expired rows on read. The tests invoke the scheduled cleanup handler explicitly at the expiry boundary. A future persistent installation would have to configure the hourly trigger and monitor its execution. Rate limits and physical deletion timing in this local exercise do not guarantee production behavior.

## Before any remote trial

Keep intake off until the integration owner and independent reviewers have evaluated the following.

- Show a user the exact draft before sending. Declining must make zero network requests. Never forward a raw session, VIN, network address, unrestricted string or attachment. An opt-in flag and a synthetic label are client assertions. They cannot prove consent or origin.
- Separate public intake, private storage and reviewer permissions. Restrict access to the review interface and require MFA. Keep any public intake independent of the existing VPS and private network. Do not give either worker a GitHub credential or accept commands from a submission.
- Establish monitoring for delivery failures, abuse and cost limits. Review retention, backup deletion, host logs, rate limiting, retry exhaustion and a shutdown drill. Test these controls separately with synthetic traffic before considering real data.
- Keep publication manual. A research lead never triggers a vehicle request, an automatic GitHub post, a support claim or a code change. Follow the [community review process](40-community-validation.md#how-reports-become-coverage).

Cloudflare references include [local queues](https://developers.cloudflare.com/queues/configuration/local-development/), [message delivery](https://developers.cloudflare.com/queues/configuration/javascript-apis/), [rate limits](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/) and [D1 prepared statements](https://developers.cloudflare.com/d1/worker-api/prepared-statements/).
