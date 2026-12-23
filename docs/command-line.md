# Command line

These examples use a [developer checkout](../CONTRIBUTING.md#set-up). If you installed with `pip`, replace `.venv/bin/toyotascan` with the path to your own `toyotascan`. The `scripts/` demos need a checkout.

## Simulate, inspect and share

```bash
.venv/bin/toyotascan scenarios                     # list simulator scenarios
.venv/bin/toyotascan simulate --scenario stored_dtcs --framing elm --scan-at 5 --out sessions/demo.jsonl.gz
.venv/bin/toyotascan inspect sessions/demo.jsonl.gz
.venv/bin/toyotascan report sessions/demo.jsonl.gz --out reports/demo.html
.venv/bin/toyotascan export sessions/demo.jsonl.gz --format csv --out exports/demo.csv   # redacted by default
.venv/bin/toyotascan redact sessions/demo.jsonl.gz --out shared/demo-redacted.jsonl.gz
.venv/bin/toyotascan backup --sessions sessions --out backups/sessions.tar.gz
.venv/bin/toyotascan restore backups/sessions.tar.gz --sessions restored/
```

`sessions/` is ignored by Git because real recordings can contain identifying data.

## Analyze recordings

```bash
.venv/bin/toyotascan trip sessions/a.jsonl.gz sessions/b.jsonl.gz --out sessions/derived
.venv/bin/toyotascan battery-pack sessions/a.jsonl.gz --epoch 1 --out battery.json
.venv/bin/toyotascan emulator --port 35000         # ELM-style TCP emulator, this computer only
```

## Load a ready-made example

Each script writes to a new directory and refuses to reuse an existing one. Serve its `sessions` folder to explore the result.

| Script | Then open |
| --- | --- |
| `scripts/demo_event_case.py --out output/demos/event` | Drive review |
| `scripts/demo_battery_case.py --out output/demos/battery` | Drive review |
| `scripts/demo_drive_history.py --out output/demos/history` | Drive history |
| `scripts/demo_maintenance_history.py --out output/demos/maintenance` | Maintenance and Drive history |
| `scripts/demo_investigation_case.py --out output/demos/investigation` | Investigations and Workspace |

```bash
.venv/bin/python scripts/demo_investigation_case.py --out output/demos/investigation
.venv/bin/toyotascan serve --sessions output/demos/investigation/sessions
```

## Use the API

`serve` prints an API token for scripts. Send it in the `X-ToyotaScan-Token` header.
