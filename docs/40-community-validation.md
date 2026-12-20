# Help validate a vehicle feature

A useful contribution can be as small as one recorded observation of coolant temperature, a missing response from a named module, or a reference showing which years a bulletin covers. You can contribute without owning the project's first Camry, writing code, or connecting an adapter.

## Choose one contribution

| What you have | What to share |
| --- | --- |
| An existing report or gauge comparison you have permission to discuss | Describe one feature, the vehicle variant and the observed result. Include units, operating conditions and uncertainty. |
| Technical documentation | Link the publisher, edition and relevant page. Identify the exact model, module and limits. Leave licensed tables and procedures with the publisher. |
| A computer and a checkout | Run the synthetic example below. Report whether the result matches, including the revision and any errors. |
| Experience with the same system | Review an existing report against an independent reference. State which parts you verified, which disagree and which remain unknown. |

Search [existing issues](https://github.com/vidar808/OpenVehicleLab/issues) for the vehicle and feature first. Add a comparison or correction there, or [open a vehicle observation](https://github.com/vidar808/OpenVehicleLab/issues/new?template=vehicle-observation.md). The [template](../.github/ISSUE_TEMPLATE/vehicle-observation.md) can also be copied into a comment.

**Keep the source private.** Submit a de-identified text summary. Omit full VINs, plates, owner details, precise locations and times, serial numbers, network addresses, customer documents and key material. Raw files, screenshots and backups can expose those details. Keep originals intact locally. If a reviewer needs a fixture, offer a short, independently written synthetic example or a link to a public source you are allowed to share.

Use existing evidence. This workflow requires no new scan, road test, vehicle write or service procedure. The current dashboard supports simulation and review of approved recordings. Only the designated acquisition owner can run a separately approved vehicle test for the project.

## Example you can reproduce offline

After [developer setup](../CONTRIBUTING.md), run the following from the project root in a POSIX shell. It uses the built-in simulator and a fresh directory each time.

```bash
git rev-parse HEAD
mkdir -p output/qa
study_dir=$(mktemp -d output/qa/observation.XXXXXXXX)
.venv/bin/toyotascan simulate --scenario stored_dtcs --framing elm --seed 1 --duration 30 --scan-at 5 --out "$study_dir/demo.jsonl.gz"
.venv/bin/toyotascan inspect "$study_dir/demo.jsonl.gz"
```

Expect verified integrity. The simulated engine reports stored P0128 and pending P0171. The simulated hybrid module reports P0A80 as both stored and permanent. Two statuses for that code describe one module and one scan. For a control, run the example again with `readiness_incomplete` in place of `stored_dtcs` and a fresh directory. The returned code lists should be empty even though two readiness monitors are incomplete. The [API experiment](39-diagnostic-capability-research.md#reproduce-the-offline-check) checks those monitors.

An example submission could read as follows.

> **Synthetic replay · stored vs permanent status**
>
> I ran the documented ELM simulation at the revision in my report. SIM-HV returned P0A80 in both the stored and permanent lists. SIM-ENGINE showed P0128 stored and P0171 pending. I verified the recording integrity. This reproduces the display inputs. Vehicle coverage and repair guidance are still untested.

For a physical observation, identify the year, market, powertrain, transmission, ECU, adapter model, firmware, protocol and independent reference where known. Express time relative to the observation. For example, two temperatures recorded several minutes apart during warm-up cannot establish agreement at a single instant. A failed connection is useful too. State whether the adapter was reachable, whether the module replied and whether its response decoded.

## How reports become coverage

The proposed unit of support is **one operation on a defined vehicle configuration**. A successful RPM comparison leaves brake codes, tire pressures and other operations open. One report can start a review. The project can publish a narrow verified result when another reviewer can evaluate sufficient evidence, even if the maintainer lacks the same vehicle.

| Stage | Evidence needed | What the project can say |
| --- | --- | --- |
| Candidate | A documented feature or a contributor report with scope and source | A lead exists, with limitations shown. |
| Reproduced offline | A reviewed synthetic fixture or permitted derived example, expected output, failure case and reproducible command | The specified decoder or UI behavior reproduced under those conditions. |
| Observed on vehicle | A scoped observation with consent, acquisition context, tool versions and quality | A contributor observed the reported result on that configuration. |
| Independently verified | A non-author checked the exact configuration, an independent reference, predeclared tolerances, timing and failure controls against the applicable [qualification criteria](07-validation-and-hardware.md). The integration owner accepted the review. | Name the operation, tested scope, revision and remaining limitations. |

These are proposed labels for future coverage records. Track evidence types independently. A bench or offline test cannot promote a vehicle claim. A second copy of the same source adds no independent confirmation. If a reviewer cannot assess the private evidence, keep the result at the level the shared material supports.

**When results conflict**, link both reports. Check region, trim, calibration, adapter firmware, responder, units, time alignment and signal age. Preserve prior results and mark the disputed scope for review. A timeout, an unscanned system, a valid empty code list and an explicitly unsupported function have different meanings. Publish a correction with its reason and recheck any dependent coverage after a decoder or firmware change.

## How a new vehicle fits the architecture

The current code has a typed [vehicle profile](../src/toyotascan/contracts/profile.py), [request policy](../src/toyotascan/policy/), [session coordinator](../src/toyotascan/session/coordinator.py), [recording format](../src/toyotascan/recording/session_file.py) and [dashboard](../apps/web/src/). The community coverage catalog and promotion process below are proposed additions.

1. **Index a claim.** Store market, model year, powertrain, transmission, ECU, software applicability, feature and operation. Include a source revision, rights disposition, issue link and evidence level. Keep vehicle-specific exceptions out of generic display code.
2. **Describe the measurement.** Record responder, transport, adapter firmware, decoder version, units, timing, quality and expected behavior. Require a separate reviewed profile proposal for any new request. Community submissions stay outside executable profiles.
3. **Keep the reference independent.** Retain the original observation and a separately identified reference with method, uncertainty and acceptable difference. For codes, compare module, status and subcode. For continuous measurements, compare aligned values and preserve gaps and epochs.
4. **Verify with fixtures.** An assigned developer can propose an original offline fixture with a positive example, a different vehicle or calibration, a missing reply, and invalid or stale data. Review expected outputs independently. The [project workflow](../CONTRIBUTING.md) governs changes to contracts, code and generated assets.
5. **Publish a scoped result.** Link the tested revision, method, reviewer decision, date, limitations and superseded entries. Windows, Android and future case-scoped API clients should read the same coverage record. A diagnostic read, a setting change and a service procedure require separate decisions.

The [first coverage study](39-diagnostic-capability-research.md#vehicle-coverage) shows where comparisons would help. A report on a different make is welcome. Keep an unknown field explicit so another contributor can fill it in.
