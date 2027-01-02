# OpenVehicleLab

**Open-source vehicle diagnostics and research.** Explore 19 simulated scenarios without a car or scanner. The dashboard runs locally and cannot connect to a vehicle yet.

![The simulator has voltages for 16 of 17 battery blocks. A striped gap marks block 15.](docs/assets/missing-reading.png)

**Try it.** After [setup](#try-it-in-a-few-minutes), start `missing_block_15` in **Sessions** and open **Hybrid battery**. The simulator reports no value for block 15, so the dashboard leaves the voltage spread and ranking unknown.

Have an [existing observation](COMMUNITY.md#share-one-observation) from another vehicle? [Prepare a private worksheet](docs/community/vehicle-observation.txt) or [suggest a feature](https://github.com/vidar808/OpenVehicleLab/discussions/12). All makes are welcome.

## Try it in a few minutes

You need Python 3.11 or newer on Linux or WSL. macOS is untested, and native Windows is not supported yet.

```bash
python3 -m venv ovl
ovl/bin/pip install "git+https://github.com/vidar808/OpenVehicleLab"
ovl/bin/toyotascan serve
```

Open the address it prints and try one example from the hybrid simulator.

1. In **Sessions**, choose the `full_trip` scenario, set the speed to **20×** and the duration to **300** seconds, then start it. It should finish in under a minute.
2. In **Drive review**, select the recording and choose **Analyze drive**.
3. Set the connection epoch to **2** and choose **Investigate battery**.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/block-heatmap-light.png">
  <img src="docs/assets/block-heatmap-dark.png" alt="Heatmap of 17 hybrid battery blocks over 135 seconds. Block 9 turns bright for about a minute, reading 401 millivolts below the others.">
</picture>

*A simulated hybrid battery with 17 blocks. Block 9 drops 0.4 V below the rest late in the drive.*

The command is still called `toyotascan`, the project's original name.

## What you can do

**Find gaps in a drive.** Follow the engine, battery and vehicle as the connection drops and returns.

![Timeline of a simulated drive showing engine, motion, battery and temperature states, with a hatched gap where the connection dropped.](docs/assets/drive-timeline.png)

*Five minutes of simulated driving. The hatched band marks a 15-second connection loss. The dashboard leaves the gap visible.*

**Read fault codes by module.** See which modules reported codes, which reported none and which never answered.

<img src="docs/assets/fault-codes.png" width="620" alt="Fault code table listing stored, pending and permanent results for two simulated modules.">

**Watch a simulated battery block sag under load.** The threshold is an example, so the dashboard keeps the health assessment at "unknown".

![Animation of 17 battery block voltages. Block 9 falls when the load rises and a finding appears beside the chart.](docs/assets/block-sag.gif)

You can also [compare drives under similar conditions](docs/30-drive-history.md), [log maintenance](docs/31-maintenance-history.md), and [work through competing explanations](docs/32-diagnostic-investigations.md) for a fault. From the [command line](docs/command-line.md) you can create reports, redacted exports and backups.

## Where the project stands

- **Available offline** — Simulate a drive, replay a recording, investigate battery behavior, inspect fault codes and create reports.
- **Field evidence** — A separate recorder captured [four basic readings](docs/36-recorded-vehicle.md) from one parked 2010 Camry Hybrid through a WiCAN Pro adapter.
- **Vehicle support** — No vehicle is qualified for a live dashboard connection yet.
- **Read-only scope** — Clearing codes, changing settings and other writes are outside the first release.

The [first coverage study](docs/39-diagnostic-capability-research.md#vehicle-coverage) compares the research questions for a gasoline Camry, a Camry Hybrid and a Ford Explorer. Each feature needs independent evidence for the exact vehicle configuration. See the [roadmap](docs/06-roadmap-and-backlog.md) for what comes next.

This is a research project and does not replace warning lights or a qualified technician.

## Help build it

[Ask for help, suggest an idea or discuss a vehicle](COMMUNITY.md). You can contribute without a scanner or any programming experience. Share only text with identifying details removed. Keep recordings and screenshots private.

Have a result from another make or model? Copy the [blank worksheet](docs/community/vehicle-observation.txt) outside the repository and describe one feature privately. The [offline contributor guide](docs/community/contributor-guide.html) also lets you compare two simulated scans. Download the raw HTML file and open it locally.

| If you are | You could |
| --- | --- |
| A car owner or technician | [Share one observation](docs/40-community-validation.md) from any make, such as a coolant reading compared with a gauge |
| Someone with service documentation | Point to the page that confirms or corrects one signal |
| A Python developer | Work on the simulator, OBD decoding or analysis in `src/toyotascan/` |
| A React developer or designer | Make the charts and workflows in `apps/web/` clearer |
| New here | Follow the steps above and [tell us where you got stuck](https://github.com/vidar808/OpenVehicleLab/discussions/categories/q-a) |

Start with the [contributing guide](CONTRIBUTING.md), or browse the [open issues](https://github.com/vidar808/OpenVehicleLab/issues).

## How it works

```mermaid
flowchart LR
    SIM[Simulator] --> POLICY[Read-only request policy]
    POLICY --> DECODE[Decoders and quality checks]
    DECODE --> REC[(Recordings on your disk)]
    REC --> ANALYSIS[Drive and battery analysis]
    DECODE --> UI[Dashboard in your browser]
    ANALYSIS --> UI
    CAR[Your car, planned] -.-> POLICY
```

The backend is Python and FastAPI, and the dashboard is React and TypeScript. The server only accepts connections from your own computer. Original recordings are never changed by analysis. Read the [architecture](docs/04-architecture.md) or browse [all documentation](docs/README.md).

## License

[MIT](LICENSE). Bundled dashboard libraries keep their own [notices](THIRD_PARTY_NOTICES).
