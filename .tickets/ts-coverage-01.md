---
id: ts-coverage-01
status: in_progress
deps: []
links: []
created: 2026-12-20T11:10:35+00:00
type: feature
priority: 2
assignee: coverage-worker
writes: .tickets/ts-coverage-01.md; src/toyotascan/coverage; tests/test_coverage_catalog.py; docs/41-coverage-catalog.md; docs/40-community-validation.md
---
# Match research references by vehicle variant and operation offline

## Scope and review

Public base c16a283 (merged OpenVehicleLab PR 1, docs/39 and docs/40).
The research is an input only. This slice requires no technician sign-off
on definitions because it returns no diagnosis, repair text or compatibility
decision. The integration owner reviews the interface and contributor steps.
A non-author vehicle evidence reviewer must check scope and negative controls
before any use of this index in the dashboard or promotion of vehicle evidence.

## Acceptance

Define the offline catalog and query contract first. Provide a local command
to list and check scoped research candidates for the two Camry variants and
Explorer study group. Keep operation, module, calibration and subtype explicit.
Explain exclusions, unknowns, ambiguity and withdrawals. Preserve source
revision, rights and limits. Exercise the five study inputs, missing context,
identity collisions, invalid input, synthetic isolation and source conflicts.
Use no adapter, network, executable profile, public API or shared schema change.
Document how another contributor can add a candidate with negative controls.
Submit tested code separately for review.

## Implementation handoff

Contract 82faedb, implementation 08f8a82. The four built-in references include
one historical entry with its withdrawal. The index has no runtime or vehicle
integration. All 29 focused tests passed and the six guide commands reproduced
the expected results. The changes are confined to the paths listed above.
Next owner is the integration reviewer for the CLI and tests. Independent
source review, technician review and physical qualification remain outstanding.
