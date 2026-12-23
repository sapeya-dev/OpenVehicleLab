# Contributing to OpenVehicleLab

Thanks for helping. Questions, corrections and small fixes are all welcome.

## Without writing code

- **Share a vehicle observation.** [Describe one feature](docs/40-community-validation.md) on any make of car, using a result you already have. Post a short text summary with personal details removed, and keep raw files private.
- **Check a source.** Tell us if a manual, bulletin or standard confirms or contradicts something in the docs.
- **Try the app.** Follow the [README](README.md#try-it-in-a-few-minutes) and [report anything confusing or broken](https://github.com/vidar808/OpenVehicleLab/issues/new/choose).

## Your first pull request

1. For anything larger than a small fix, open an issue first so we can agree on the approach.
2. Fork the repository and create a branch.
3. [Set up](#set-up) your checkout and make the change, with a test if behavior changes.
4. Run the tests for what you changed, then `./dev check`. The full check can take 15 minutes or more.
5. Open a pull request. Say what you changed and what you ran.

You can ignore `.tickets/`, claims and worktrees. A maintainer handles those for outside contributions. Pull requests that add vehicle requests or health claims need separate evidence and review, so please discuss them first.

## Set up

Development needs Linux or WSL and the exact versions in `.python-version`, `.node-version` and `.npm-version`. Setup stops if they differ. Node often ships with another npm version, so you may need to install the right one beside it:

```bash
git clone https://github.com/vidar808/OpenVehicleLab && cd OpenVehicleLab
npm install --prefix ~/.local/ovl-npm "npm@$(cat .npm-version)"
export PATH="$HOME/.local/ovl-npm/node_modules/.bin:$PATH"
./dev bootstrap                  # installs into this checkout only
.venv/bin/toyotascan serve
```

For live reload while working on the dashboard, run these in two terminals. Open `http://localhost:5173/?token=<token>` with the token printed by `serve`.

```bash
.venv/bin/toyotascan serve --allow-origin http://localhost:5173
npm --prefix apps/web run dev
```

The built dashboard in `src/toyotascan/web/` is committed. Rebuild it with `npm --prefix apps/web run build` after changing `apps/web/`. If the README images no longer match, run `node apps/web/scripts/readme-media.mjs`, which also needs Pillow. Only use simulated data in screenshots.

The rest of this page is the detailed workflow for maintainers and regular contributors.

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
