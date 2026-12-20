# Check a vehicle reference offline

The catalog indexes **research leads** from the [coverage study](39-diagnostic-capability-research.md#vehicle-coverage). It answers a narrow question. Which published reference is worth reviewing for this feature on this variant? A candidate still needs a human check of the original source, current edition, calibration and exclusions. It establishes no scan capability, diagnosis or service recommendation.

## Lookup contract

- Query one operation and feature at a time. Use `dtc` with a five-character OBD code or `protocol` with a protocol name. Supply the subcode separately. A DTC reference search says nothing about reading, clearing or programming a module.
- Match the catalog's explicit constraints by equality. Omit unknown inputs. An absent required value leaves the scope incomplete. A different value excludes the reference. Report fields outside the indexed constraints as unchecked, including calibration when the source needs manual review.
- A reference carries a stable publisher ID, edition, link, rights disposition and limits. Withdrawals apply to the publisher ID across editions. Keep the historical source and withdrawal link visible for audit. A second eligible reference for the same query leaves the choice ambiguous. Never pick the first or newest automatically.
- Return one of `candidate`, `ambiguous`, `incomplete`, `unknown` or `synthetic`, with reasons per related reference. A candidate requires one fully matched source and no unresolved alternative. Unknown includes excluded and withdrawn-only results. A synthetic query cannot select a vehicle reference.
- This internal Python interface is separate from executable vehicle profiles, recordings and exported dashboard schemas. It reads a built-in index only. It makes no network requests and accepts no vehicle commands.
