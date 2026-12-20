# Licensing and data review (B34)

Review date: 2026-11-29. Scope: everything that ships in this repository or in a built package (`pip install .` including `src/toyotascan/web/`). The project owner subsequently approved the [MIT License](../LICENSE) for public distribution. The current [third-party notices](../THIRD_PARTY_NOTICES) accompany the bundled dashboard.

## Project-original material

| Material | Location | Status |
| --- | --- | --- |
| Backend code, simulator, scenarios, rules engine | `src/toyotascan/` | Written for this project |
| Simulation profile and invented identifiers (`7E6/7EE`, `22 FD01–FD03`, `SIMCAL-*`, VIN `SYNTHVN0000000001`) | `profiles/simulation/` | Invented. The profile's `sources` entries are all `project-original`. Never a vehicle definition |
| Demonstration rule set and its thresholds | `profiles/rules/demonstration.rules.json` | Invented, marked `illustrative`. Not taken from Toyota service data |
| Dashboard source and styles | `apps/web/src/` | Written for this project. Visual language follows the project's own concept (`output/toyota-health-dashboard.html`) |
| ELM emulator | `src/toyotascan/simulator/elm_emulator.py` | Written from public ELM327 command behaviour. Ircama/ELM327-emulator (CC BY-NC-SA 4.0, S28) was **not** copied or imported |
| JSON Schemas | `schemas/` | Generated from the project's own models |

## Runtime dependencies

The 2026-11-29 [expanded repository review](research/repository-review.json) is a research-only screening of 15 additional projects. No runtime dependency was added. Its top-level license findings and proposed integration choices appear in [the landscape assessment](18-tools-and-project-landscape.md); actual reuse still needs version-specific notices, dependencies and distribution review.

All are permissive licenses that allow redistribution with notice. Versions are those installed at review time.

| Package | Version | License | Shipped how |
| --- | --- | --- | --- |
| pydantic / pydantic-core | 2.14.4 / 2.50.5 | MIT | pip dependency |
| fastapi | 0.165.0 | MIT | pip dependency |
| starlette | 1.10.0 | BSD-3-Clause | via fastapi |
| uvicorn | 0.55.0 | BSD-3-Clause | pip dependency |
| websockets | 17.4 | BSD-3-Clause | pip dependency (live stream under uvicorn) |
| anyio, h11, annotated-types, idna, click, typing-extensions | — | MIT / BSD-3-Clause / PSF-2.0 | transitive |
| react, react-dom | 18.3.1 | MIT | **bundled** into `src/toyotascan/web/assets/*.js` |
| uplot | 1.6.32 | MIT | **bundled** into the same files |

Development-only tools (pytest, httpx, Vite, TypeScript, Vitest, jsdom, Testing Library, Playwright, @axe-core/playwright, json-schema-to-typescript) are not shipped. @axe-core/playwright and axe-core are MPL-2.0; they run only in the rubric checks and are never bundled, so they add no notice obligation to the app.

The [third-party notices](../THIRD_PARTY_NOTICES) cover React, React DOM, Scheduler and uPlot in the bundled dashboard. A pip-installed package pulls its Python dependencies with their own notices. Any future frozen bundle will need to carry those dependency notices with it.

## Reference material that must stay out of the runtime

| Source | License / status | Rule |
| --- | --- | --- |
| OBDb Toyota-Camry(-Hybrid) signal sets (S26, S27) | Repository license (check before any import) | Used only as research leads. No signal definition is copied into a profile. Any future import needs attribution and a per-signal provenance entry |
| python-OBD (S29) | GPL-2.0 | Not used. Importing it would impose GPL on distribution |
| python-can (S30) | LGPL-3.0 | Not used. Acceptable later as an unmodified dynamic dependency if raw CAN is needed |
| Ircama ELM327-emulator (S28) | CC BY-NC-SA 4.0 | Not used; non-commercial and share-alike terms are incompatible with an unrestricted release |
| Toyota TIS / repair manual / Techstream | Proprietary, licensed | Commissioning reference only. No tables, formulas or screenshots are stored in the repository |
| WiCAN documentation (S1–S5) | Manufacturer documentation | Referenced by link only |

## Vehicle data and privacy

- Session files can contain a VIN (mode 09 PID 02). The writer records this in the footer (`identifiers_recorded`), the header must declare it, and `sessions/` is git-ignored.
- Exports and shared session files are redacted by default. Redaction removes the VIN from the header, identity reports, raw payload hex and adapter text, then fails closed if any form (ASCII, hex, spaced hex, either case) survives.
- Unredacted export is CLI-only (`toyotascan export --no-redact`) and prints a warning. The web API refuses it for sessions containing a VIN.
- Backups contain unredacted session files and are written with mode 0600 members; the manifest says so.
- No location data is collected. No data leaves the computer: the dashboard loads no external assets, the backend binds to loopback only, and the content security policy blocks other origins.

## Open decisions for the owner

1. Before importing any third-party signal definition, record its license and attribution in the profile's `sources`.
2. Decide whether captured real-vehicle sessions may be shared. Use `toyotascan redact` for any approved sharing.
