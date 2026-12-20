# Expanded research records

These are planning/research artifacts, **not executable vehicle profiles, diagnostic rules, permissions or supported capabilities**. Review date: 2026-11-29. The first vehicle remains an untested US-market 2010 Toyota Camry Hybrid with a future WiCAN Pro.

| File | Purpose |
| --- | --- |
| [advanced-capabilities.csv](advanced-capabilities.csv) | Proposed native features, external-tool workflows and research candidates; inputs, source IDs and qualification dependencies |
| [experiments.csv](experiments.csv) | Eighteen planned investigations with success/failure criteria; none is reported as executed |
| [repository-review.json](repository-review.json) | Fifteen pinned repository metadata and README/license records with review decisions |
| [method-feasibility-results.json](method-feasibility-results.json) | Five executed synthetic arithmetic demonstrations; no real vehicle data or health claims |
| [validation.json](validation.json) | Structural/provenance validation performed on this research package |

`P0` is foundational/high-priority work; `P1` follows the evidence contracts; `P2` is a bounded later integration or service study. `native` means proposed original platform behavior, `external_handoff` means workflow support for a separately qualified tool, and `research` means feasibility is unresolved. None of those labels grants vehicle authority.

Sources resolve through [RD01–RD29](../23-expanded-research-sources.md), [GH01–GH15](../18-tools-and-project-landscape.md), and the original [S source register](../09-sources.md). `DESIGN` denotes an original engineering proposal, not independently validated evidence. Semicolon-separated identifiers are references, not dependency execution instructions.

Reproduce the arithmetic output from the repository root:

```bash
python3 research/diagnostic-methods/feasibility.py
```

Implementation work is [AR01–AR30](../22-advanced-research-roadmap.md). Hardware gates are retained from [the original validation plan](../07-validation-and-hardware.md). Amend these records when evidence changes; retain rejected experiments and their reasons.
