# OpenVehicleLab

**Open-source car diagnostics that shows its evidence.** Record a drive, find the moment something changed, and keep the data behind every conclusion. Everything runs on your own computer.

You can try it now without a car or a scanner. The built-in simulator acts as a hybrid car, faults included.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/block-heatmap-light.png">
  <img src="docs/assets/block-heatmap-dark.png" alt="Heatmap of 17 hybrid battery blocks over 135 seconds. Block 9 turns bright for about a minute, reading 401 millivolts below the others.">
</picture>

*A simulated hybrid battery with 17 blocks. Block 9 drops 0.4 V below the rest late in the drive.*

## Try it in a few minutes

You need Python 3.11 or newer on Linux or WSL. macOS is untested, and native Windows is not supported yet.

```bash
python3 -m venv ovl
ovl/bin/pip install "git+https://github.com/vidar808/OpenVehicleLab"
ovl/bin/toyotascan serve
```

Open the address it prints, then find the fault in the picture above:

1. In **Sessions**, choose the `full_trip` scenario, set the speed to **20×** and the duration to **300** seconds, then start it. It should finish in under a minute.
2. In **Drive review**, select the recording and choose **Analyze drive**.
3. Set the connection epoch to **2** and choose **Investigate battery**.

The command is still called `toyotascan`, the project's original name.

## What you can do

**Watch a weak battery block sag under load.** The rule reports what it saw. It also says that its threshold is only an example, so the assessment stays "unknown".

![Animation of 17 battery block voltages. Block 9 falls when the load rises and a finding appears beside the chart.](docs/assets/block-sag.gif)

**See a whole drive, including what was missed.** The hatched band is a dropped connection. It stays a gap and is never filled in or averaged over.

![Timeline of a five-minute drive showing engine, motion, battery and temperature states, with a hatched gap where the connection dropped.](docs/assets/drive-timeline.png)

**Read fault codes by module.** A module that answered "no codes" is shown differently from one that never answered.

<img src="docs/assets/fault-codes.png" width="620" alt="Fault code table listing stored, pending and permanent results for two simulated modules.">

You can also [compare drives under similar conditions](docs/30-drive-history.md), [log maintenance](docs/31-maintenance-history.md), and [work through competing explanations](docs/32-diagnostic-investigations.md) for a fault. From the [command line](docs/command-line.md) you can create reports, redacted exports and backups.

## Where the project stands

- **Works today:** simulation with 19 scenarios, recording and replay, drive and battery analysis, fault codes and reports.
- **Tried on a real car:** four basic readings from one parked 2010 Camry Hybrid through a WiCAN Pro adapter. They were recorded separately and can be [reviewed in the dashboard](docs/36-recorded-vehicle.md).
- **Not available yet:** connecting the dashboard to a car. No vehicle is supported yet.
- **Not planned for the first release:** clearing codes, changing settings or writing anything to a vehicle.

The first target is the US-market 2010 Toyota Camry Hybrid. The [roadmap](docs/06-roadmap-and-backlog.md) covers what comes next. This is a research project and does not replace warning lights or a qualified technician.

## Help build it

You don't need the same car, and some of the most useful work needs no code.

| If you are | You could |
| --- | --- |
| A car owner or technician | [Share one observation](docs/40-community-validation.md) from any make, such as a coolant reading compared with a gauge |
| Someone with service documentation | Point to the page that confirms or corrects one signal |
| A Python developer | Work on the simulator, OBD decoding or analysis in `src/toyotascan/` |
| A React developer or designer | Make the charts and workflows in `apps/web/` clearer |
| New here | Follow the steps above and [tell us where you got stuck](https://github.com/vidar808/OpenVehicleLab/issues/new/choose) |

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
