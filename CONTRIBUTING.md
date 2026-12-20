# Contributing to OpenVehicleLab

## Vehicle observations and technical references

You can help without a development setup. [Report a vehicle observation](docs/40-community-validation.md) using an existing result or review a source for one feature. Share a de-identified text summary and keep raw files private. Maintainers use these reports to propose scoped review and implementation tickets.

## Code and contracts

Read [AGENTS.md](AGENTS.md), the assigned [ticket](.tickets/), and the relevant evidence contract before editing. The project serves owners and independent mechanics, initially with synthetic evidence for a US-market 2010 Camry Hybrid. No vehicle profile currently enables acquisition.

Use the exact tool versions in `.python-version`, `.node-version`, `.npm-version` and `.uv-version`. The supported development workflow currently requires a POSIX filesystem with local `flock` support. Windows contributors should use WSL; native Windows locking is not implemented.

```bash
./dev bootstrap                  # own .venv, locked Python/npm dependencies, Chromium
./dev doctor                     # verify this checkout's tools and dependencies
./dev tickets ready
./dev board                      # output/tickets/index.html; no service/account required
./dev check                      # fast automated checks with evidence
./dev qa                         # complete automated gate, clean revision required
```

`uv.lock` and `apps/web/package-lock.json` are dependency sources. Bootstrap never refreshes either lock. The uv installer itself is explicitly version-pinned; subsequent Python installs use the lock. Dependency upgrades require their own ticket, lock changes and review. Run `./dev bootstrap --skip-browser` for backend/unit work; full QA needs Chromium from a complete bootstrap.

An integrator creates or assigns tickets and registers one isolated worktree per implementation task. Workers claim before editing and release after handoff. Use the [collaboration and QA guide](docs/26-collaboration-and-qa.md) for exact commands, recovery and evidence requirements. Only the integrator incorporates commits or regenerates shared artifacts.

Before handing off, run focused checks for changed behavior, include failure and boundary controls when relevant, and report the commit, actual commands, evidence paths and remaining limitations. Require a reviewer other than the author for acquisition, evidence, coordination and QA changes. Agent reports are review leads; inspect actual diffs and command evidence.

Regenerate contracts and packaged assets deliberately:

```bash
.venv/bin/toyotascan export-schemas schemas
npm --prefix apps/web run gen:types
npm --prefix apps/web run build
```

Commit source and generated results together. QA generates temporary copies and compares every file; it cannot silently update a baseline. A successful fast run is development evidence. Full automated acceptance requires every required check to pass against the same clean Git revision. U1 comprehension and real vehicle qualification are separate gates, recorded honestly when absent.

Preserve original recordings, source hashes, unknown states and epoch boundaries. A visually attractive chart cannot imply a health judgment beyond its validated inputs. Event triggers in this slice are synthetic demonstrations. Keep new vehicle operations out of ordinary analysis and dashboard tickets.
