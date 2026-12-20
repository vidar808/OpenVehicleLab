---
id: ts-intake-01
status: in_progress
deps: []
links: []
created: 2026-12-20T11:27:36+00:00
type: feature
priority: 2
assignee: intake-worker
writes: .tickets/ts-intake-01.md; services/reporting; docs/42-report-intake.md
---
# Exercise private report intake with synthetic data locally

## Scope

Public base c16a283, after the community guide. Independent of the research
catalog and hardware tickets. Define the v1 submission contract before code.
No real reports, vehicle access, app telemetry, public deployment, live
bindings, DNS changes, server access, GitHub automation or compatibility claims.

## Acceptance and review

Implement an isolated Cloudflare Worker producer with one bounded, opt-in
synthetic JSON route and no read access. Separate worker revalidates queued
messages and deduplicates writes to a private local D1 simulation. Include
a stop switch, rate and body limits, manual retry and expiry behavior. Show
how to reproduce intake and inspect only synthetic results offline. Test
rejection and failure paths, duplicates, concurrent delivery and recovery.
Publish a separate implementation PR for review. Integration owner reviews
the interface and tests. Independent privacy and infrastructure review
required before any remote pilot. Live use requires separate authorization.

## Implementation handoff

Contract 3ed69ed precedes the workers, schema, local harness, locked npm
dependencies and tests under services/reporting. The guide in docs/42
contains the sample exercised by the integration suite. From that service
directory, npm ci --ignore-scripts, npm test (13 passed) and npm run demo
succeeded. Early harness runs failed on Miniflare 5 configuration and
module loading. The final harness converts the v4-style options and lists
both worker entry modules and their shared validator explicitly.

Independent review is pending. The integration owner should check data
minimization, separate bindings, failure behavior and the deployment limits
in the guide. This test-only service changes no app behavior and uses no
cloud credentials. No remote infrastructure or physical vehicle was tested.
