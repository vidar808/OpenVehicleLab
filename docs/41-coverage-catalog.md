# Check a vehicle reference offline

The catalog indexes **research leads** from the [coverage study](39-diagnostic-capability-research.md#vehicle-coverage). It answers a narrow question. Which published reference is worth reviewing for this feature on this variant? A candidate still needs a human check of the original source, current edition, calibration and exclusions. It establishes no scan capability, diagnosis or service recommendation.

## Lookup contract

- Query one operation and feature at a time. Use `dtc` with a five-character OBD code or `protocol` with a protocol name. Supply the subcode separately. A DTC reference search says nothing about reading, clearing or programming a module.
- Match the catalog's explicit constraints by equality. Omit unknown inputs. An absent required value leaves the scope incomplete. A different value excludes the reference. Report fields outside the indexed constraints as unchecked, including calibration when the source needs manual review.
- A reference carries a stable publisher ID, edition, link, rights disposition and limits. Withdrawals apply to the publisher ID across editions. A withdrawn entry always shows `withdrawn`, even for a different vehicle or an incomplete query. Check `mismatched` and `missing` to see which fields disagree or are absent. A withdrawn entry cannot count as a match or make a current reference ambiguous. Keep the historical source and withdrawal link visible for audit. A second eligible reference for the same query leaves the choice ambiguous. Never pick the first or newest automatically.
- Return one of `candidate`, `ambiguous`, `incomplete`, `unknown` or `synthetic`, with reasons per related reference. A candidate requires one fully matched source and no unresolved alternative. Unknown includes excluded and withdrawn-only results. A synthetic query cannot select a vehicle reference.
- This internal Python interface is separate from executable vehicle profiles, recordings and exported dashboard schemas. It reads a built-in index only. It makes no network requests and accepts no vehicle commands.

## Try the study cases

After [setup](../CONTRIBUTING.md#code-and-contracts), run the commands from the repository root. On Windows, substitute `.venv\Scripts\python.exe` for `.venv/bin/python`. Each command prints JSON. Use the exact spelling in the index and omit unknown fields. Never add a VIN or personal details.

```sh
.venv/bin/python -m toyotascan.coverage list
.venv/bin/python -m toyotascan.coverage check dtc P0128 --market US --make Toyota --model Camry --year 2010
.venv/bin/python -m toyotascan.coverage check dtc P0128 --market US --make Toyota --model Camry --year 2010 --powertrain 2AR-FE --transmission 6AT --module ECM
.venv/bin/python -m toyotascan.coverage check dtc P0128 --market US --make Toyota --model Camry --year 2010 --powertrain 2AZ-FXE
.venv/bin/python -m toyotascan.coverage check dtc P0A80 --market US --make Toyota --model Camry --year 2010 --powertrain 2AZ-FXE --module HV
.venv/bin/python -m toyotascan.coverage check protocol OBDonUDS --market US --make Ford --model Explorer --year 2025 --powertrain 2.3L --test-group SFMXT02.34K2
```

| Check | Expected result | What to inspect |
| --- | --- | --- |
| P0128 with only year, market, make and model | `incomplete` | The missing powertrain, transmission and module |
| P0128 with the study's gasoline configuration | `candidate` | The [Toyota bulletin](https://static.nhtsa.gov/odi/tsbs/2013/MC-10133790-9999.pdf) still has additional conditions. Supplying a calibration here leaves it in `unchecked`. |
| P0128 with the hybrid engine | `unknown` | A powertrain mismatch excludes the gasoline reference even with other fields missing. |
| P0A80 | `unknown` | The historical link stays visible alongside its [withdrawal](https://static.nhtsa.gov/odi/tsbs/2020/MC-10179760-9999.pdf). |
| Explorer protocol | `candidate` | Check the exact test group in [BAR section D](https://www.bar.ca.gov/obd-test-reference). Change the last character to see the exclusion. |

For a 2010 Camry Hybrid, use `--model Camry --powertrain 2AZ-FXE`. The index stores the hybrid variant in the powertrain field. This is the complete brake reference lookup.

```sh
.venv/bin/python -m toyotascan.coverage check dtc C1391 --market US --make Toyota --model Camry --year 2010 --powertrain 2AZ-FXE --module ECB --subtype 69
```

The expected result is `candidate`. The [bulletin](https://static.nhtsa.gov/odi/tsbs/2014/MC-10109482-9999.pdf) requires independent review. P0171 and B1A80 have no variant-specific entries in this index. Unknown means the index could not select a source. It says nothing about the presence of a fault or whether a vehicle responds.

Always add `--synthetic` for simulator inputs. The command uses the context you provide and cannot detect a recording's origin. Read the top-level `status` before inspecting individual assessments. Valid searches exit successfully even when unresolved. Invalid arguments exit with code 2.

## Add a candidate

1. Follow the [observation guide](40-community-validation.md). Link a public source and describe its edition, scope, restrictions and open questions. Non-programmers can stop here.
2. In an assigned worktree, add a `Reference` to [study.py](../src/toyotascan/coverage/study.py) with the narrowest defensible scope. Use the publisher ID consistently across editions. Include a link and limitations only. Keep copyrighted tables and procedures with their publisher.
3. Add a positive control and a nearby variant that must fail in [the catalog tests](../tests/test_coverage_catalog.py). Remove a required input and check that the result remains incomplete. Test conflicting sources in both orders. For a withdrawn publication, retain the reference and add a `Withdrawal` with the same ID and the notice link.
4. Run `.venv/bin/python -m pytest tests/test_coverage_catalog.py` and include the two commands and expected outcomes in the pull request. An independent reviewer should check the source and repeat both searches before the index is used for vehicle evidence. Vehicle qualification remains separate.
