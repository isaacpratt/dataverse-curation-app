# Agent Instructions

Design decisions: native PySide6 desktop app (single process), API-token authentication against the Dataverse Native/Search API, SQLite for local state, PyInstaller packaging. See `docs/internal/explanation/architecture.md`.

## Repository layout

```
dataverse-curation-app/
├── docs/                 # Zensical Markdown docs (published source of truth): zensical.toml at repo root
│   ├── index.md          # home: quadrant map; one page, one quadrant everywhere
│   ├── tutorials/        # learning-oriented (TGDP Tutorial)
│   ├── how-to/           # task-oriented (TGDP How-to / Installation guide)
│   ├── reference/        # lookup-only (TGDP Reference / Glossary)
│   ├── explanation/      # understanding-oriented (TGDP Concept)
│   ├── proposals/        # frozen historical design records (out of nav)
│   ├── reports/          # tracked historical reports (audit, proposal snapshots)
│   └── adr/              # architecture decision records
├── engine/               # Python check engine (ports of the R inspectors)
│   ├── checks/           # one module per format (25), plus base.py/_util.py
│   ├── report.py         # DatasetReport JSON contract
│   ├── dispatcher.py     # extension -> check mapping
│   ├── runner.py         # run_report / list_planned_checks
│   └── tests/            # engine suites (Qt-free; run --collect-only -q for the current count)
├── ui/                   # PySide6 views (main window, dashboard, detail, settings/about panes, log page, workers, dialogs, theme, widgets incl. AppTable content-fit, progress ring)
│   ├── dataset/          # the dataset detail page: page.py facade + one module per section, over the shared contract state.py (DetailState)
│   ├── theme.py          # palette -> semantic roles -> contrast contract -> one button system
│   ├── widgets.py        # the component kit (every view builds its controls through it)
│   ├── gallery.py        # the component gallery: every kit component on one page
│   ├── table_layout.py   # one layout controller per table header (persists user gestures only)
│   └── tests/            # view suites (pytest-qt, offscreen)
├── tools/                  # operational helpers, grouped by function (run outside the app; see tools/README.md)
│   ├── build/              # PyInstaller build, Velopack pack/check, version tag, frozen smoke, clean
│   ├── audit/              # OSV scan, SBOM, license inventory, NOTICE, complexity report
│   ├── docs/               # offline Markdown link check + scheduled external-link check
│   ├── perf/               # benchmarks for measured performance constants
│   ├── probes/             # offscreen UI probes (queue columns, manifest columns, page headings, card corner, buttons, gallery)
│   └── tests/              # tool-script suites (pack checks, SBOM/NOTICE, complexity report)
├── curation/             # the app core: no Qt, no view imports (import-linter enforces both)
│   ├── client/           # Native/Search API client (constants/errors/http/parsers/caches/downloads/errors/refusals/access/DataverseClient; total-driven paginated search + pooled inventory enrichment, versions/compare/timestamps/notifications/curation labels)
│   ├── staged_scan.py    # one walk of the staged tree (files, relative paths, names, bytes, newest mtime) shared by the header card, the file manifest and the content rules
│   ├── download_manager.py # approval-gated downloads, originals, skip-if-staged, verify (ok/problems/warnings)
│   ├── dashboard_cache.py  # Qt-free dashboard cache helpers (slot keys, fingerprints, diffing, load/save)
│   ├── metadata_check.py   # citation-block completeness (McMaster / Minimal profiles)
│   ├── response_draft.py   # depositor response assembler
│   ├── review_rules.py     # rule-driven completeness evaluation
│   ├── applog.py           # in-memory request log (Log page)
│   ├── storage.py          # SQLite local state + JSON caches (sizes, labels, table layout)
│   ├── startup_probe.py    # opt-in DOCENT_STARTUP_LOG phase timings (runtime; imported by main.py)
│   └── tests/              # curation core suites (Qt-free; fixtures under tests/fixtures/)
├── main.py               # entry point (GUI + --headless)
└── config.example.json   # configuration template (copy to config.json)
```

## Quick start (development)

```bash
uv sync                   # create .venv and install everything incl. dev group (from uv.lock; no pip needed)
copy config.example.json config.json   # Windows cmd (PowerShell: Copy-Item config.example.json config.json); default is the Borealis demo (demo.borealisdata.ca); edit base_url/api_token for your instance
uv run pytest             # full suite; current count: uv run pytest --collect-only -q
# UI suite in parallel: uv run pytest ui/tests/ -q -n 4 (QT_QPA_PLATFORM=offscreen)
pre-commit run --all-files # optional local gate (CI runs it too); needs uv on PATH. core.hooksPath is beads-managed, so hooks are not auto-installed — run it manually or rely on CI
uv run python main.py                # launch the desktop GUI — pick the Dataverse in the top-nav Settings page (demo preset included)
uv run python main.py --gallery      # the component gallery: every kit component on one page
# headless against a staged directory (--dataverse/--config are GUI-only):
uv run python main.py --headless <staged_dir> --out report.json --format json --persistent-id doi:10.5072/FK2/EXAMPLE
```

Requirements: Python 3.11+ (Windows recommended); builds pin Python 3.11 via `.python-version` and `uv.lock`. Earlier `pip install -r requirements.txt` workflow is gone — dependencies live only in `pyproject.toml` + `uv.lock` (pip escape hatch: `uv export --format requirements-txt`). Headless exit codes: 0 clean, 1 error-level findings, 2 usage/IO failure. R is only needed for parity verification against the original scripts during the port phase, not at runtime.

## Packaging (portable)

```bash
poe build          # dist/DataverseDocent/DataverseDocent.exe + config.example.json (~55 s)
poe pack           # Velopack release directory in dist/releases (~15 s; needs .NET 10 SDK + vpk)
poe check-pack     # verify an existing dist/releases (same check poe pack runs)
poe smoke          # run the frozen exe: --headless --help + CSV/PII probe
```

PyInstaller flags (hidden imports, excludes, icon, assets) live in `tools/build/build_app.py`, one list, one artefact; it prints the wall time and artefact size. Do not rebuild for ordinary development - `uv run python main.py` starts in ~1.7 s and runs the same code; freeze only to verify frozen behaviour. `--clean` is deliberately absent: analysis re-runs anyway (~55 s of a ~85 s build) and wiping `.pyi-cache` only adds work.

There is one build: `dist/DataverseDocent/` is what `poe pack` turns into the installer and its portable zip, so the old `lite`/`full` pair is gone (the portable zip is the smaller download it used to offer). All build commands also work identically from bare cmd/PowerShell (no Git Bash); `make` and `build-lite.ps1` were removed when poe was adopted. poe is in the dev dependency group; run it as `uv run poe …`.

Outputs: `dist/DataverseDocent/DataverseDocent.exe` (onedir folder, fast launches, every format library bundled - JPG/PNG/PDF/XML/XLSX/TIFF offline plus pyreadstat/netCDF4/h5py for SPSS/SAS/Stata/NetCDF/HDF5/MAT), and `dist/releases/` with `DataverseDocent-win-Setup.exe`, `DataverseDocent-win-Portable.zip`, the `.nupkg` and the `releases.win.json` feed. Missing optional libs report “Missing …” in the Auto-Checks card rather than failing; JPG/PNG/GIF/BMP/WEBP fall back to a stdlib header parse when Pillow is absent.

## Documentation

Published at https://isaacpratt.github.io/dataverse-curation-app/, built from
Markdown in `docs/` by Zensical (`zensical.toml`, native config, explicit nav
grouped by quadrant). **Documentation as code:** the Markdown tree is the only
source of truth; no HTML source remains. Every page declares its quadrant and
TGDP template in front matter; `docs/internal/style-guide.md` and root `CONTRIBUTING.md`
are the rules for docs changes, and `docs/reports/diataxis-audit.md` records the
quadrant audit. Build/preview with `uv run poe docs` / `uv run poe docs-serve`;
the full docs gate is `uv run poe docs-check` (Markdown lint, offline links,
strict build) and the doc-to-code pytest checks live in `tools/tests/`. The two
proposal snapshots in `docs/proposals/` are frozen historical design records,
intentionally out of the nav; the live plan is in beads (`bd ready`/`bd list`).
External links are checked on a weekly schedule, not per PR.

- `docs/index.md` — home and quadrant map
- `docs/tutorials/first-review.md` — guided first review (TGDP Tutorial)
- `docs/how-to/` — install, configure, run checks, respond/export, headless (curator-facing only)
- `docs/reference/` — checks, report contract, configuration, CLI, Dataverse API, entry checks, glossary
- `docs/internal/` (not published) — design decisions, explanation pages, developer how-tos, project layout, tech stack, style guide
- `docs/internal/explanation/` (not published) — architecture, discovery flow, entry correctness, engine port, UI conventions, design records
- `docs/troubleshooting.md`, `docs/release-notes.md`, `docs/internal/style-guide.md` — TGDP troubleshooting/release-notes and the docs style guide

This project uses **bd** (beads) for issue tracking and project plan. Run `bd prime` for full workflow context.

> **Architecture in one line:** Issues live in a local Dolt database
> (`.beads/dolt/`); cross-machine sync uses `bd dolt push/pull` (a
> git-compatible protocol), stored under `refs/dolt/data` on your git
> remote — separate from `refs/heads/*` where your code lives.
> `.beads/issues.jsonl` is a passive export, not the wire protocol.
>
> See [sync-concepts](https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md)
> for the one-screen overview and anti-patterns (don't treat JSONL as the
> source of truth; don't `bd import` during normal operation; don't
> reach for third-party Dolt hosting before trying the default).

## Quick Reference

```bash
# Install bd first: https://github.com/gastownhall/beads (a separate CLI, not part of the Python toolchain)
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work atomically
bd close <id>         # Complete work
bd dolt push          # Push beads data to remote
```

## Testing

Gate before handoff; run from the repository root when code (not docs-only) changed. The
local gate must match the CI `gate / test` job (`.github/workflows/gate.yml`) — every
blocking step below is enforced there, so a step skipped locally fails in CI:

- `uv lock --check` — the lockfile is current; `uv sync --locked --group dev` installs from it
- `uv run --group dev pre-commit run --all-files` (or `uv run poe hooks`) — commit hygiene: end-of-file, trailing whitespace, merge markers, codespell, ruff. `core.hooksPath` is beads-managed, so hooks are not auto-installed — run this manually or rely on CI
- `uv run poe format-check` — `ruff format --check`; `uv run poe fmt` applies it
- `uv run --group dev python -m ruff check .` (or `uv run poe lint`) — lint
- `uv run --group dev actionlint` — GitHub workflow lint
- `uv run --group dev python tools/audit/audit_deps.py` — dependency vulnerability scan (OSV over `uv.lock`)
- `uv run pytest -q` — must exit 0. The default run is the repository's own suite: the parity tests that read the sibling `CUR_Res_CurationTools` clone carry the `samples` marker and are deselected, so the same tests run on every machine. `addopts` already contains `-q`, so this prints no `N passed` summary line: judge the run by its exit code and the dot output, and add `-v` (or `--tb=short`) when you need the tail
- Live-theme coverage is split: `ui/tests/test_dark_mode.py` makes one light→dark→light switch over a small harness holding one of each scoped sheet kind, while `python tools/probes/probe_theme_switch.py` is the real-window check (page backgrounds, cards, bands, badges, item glyphs, ring). Both are gates — pytest alone does not exercise every view's scoped sheet. Keep the harness in step when a view gains a new sheet kind
- `uv run poe samples` — the opt-in parity run against that sample data (skipped when the clone is absent). Not part of the gate: CI has no such clone, and a gate whose result depends on a developer's disk is not a gate
- `uv run poe cover` — engine coverage, compared against the floor in `[tool.coverage.report]` (65). The measure omits `*/tests/*`: test modules used to sit inside the measured packages and counted as covered source, which is how `83%` was reported while the production number was ~65%
- `uv run poe cover-ui` — UI-only coverage on `ui/tests/` with four workers, against its own ratcheting floor (currently 71; see `pyproject.toml`). Raise the floor with real view tests, never by widening the measure; the CI Gate runs the same task
- `uv run poe typecheck` — must report `Success: no issues found`; the scope is `[tool.mypy] files` (`engine/`, `curation/`, `tools/tests`, `ui/`, `main.py`), so run bare `uv run mypy`. Every application module — `ui.*` included — is checked under full `--strict`; only the four test packages relax three "you must annotate" rules (`disallow_untyped_defs`, `disallow_incomplete_defs`, `disallow_untyped_decorators`), while `check_untyped_defs` and every shape check stay on (ADR 0008)
- `uv run poe contracts` — import-linter contracts must stay green: `engine/` and `curation/` may not import `ui/` or `PySide6`, and the operational helpers in `tools/` may not import `ui/` (the UI probes are the documented exception)
- `uv run --group dev python -m compileall -q engine curation ui main.py` — compile check
- `uv run --group dev python main.py --headless --help` — headless smoke (the Linux job also runs a staged CSV/PII probe)
- `python tools/probes/run_all.py` — must end with `all N probes passed` (currently 27); mandatory for UI/theme changes, and cheap enough to always run
- headless box? set `QT_QPA_PLATFORM=offscreen` first, or the probes fail for the wrong reason
- probes run against a throwaway temp workspace (see `tools/probes/README.md`) — never against the configured instance or the real `workspace/table_layout.json`
- probe screenshots land in `reports/probes/` (ad-hoc shots can go to `%TEMP%\opencode`). A text-only agent cannot read an image: assert the geometry in the probe itself (see the header assertion in `tools/probes/probe_dataset_header.py`) and ask the user for the visual pass, rather than treating a saved PNG as verification
- `uv run poe complexity` is advisory in CI (uploaded as an artefact, non-blocking); run it when touching hot paths
- docs-only changes need neither

## Non-Interactive Shell Commands

**ALWAYS use non-interactive flags** with file operations to avoid hanging on confirmation prompts.

Shell commands like `cp`, `mv`, and `rm` may be aliased to include `-i` (interactive) mode on some systems, causing the agent to hang indefinitely waiting for y/n input.

**Use these forms instead:**
```bash
# Force overwrite without prompting
cp -f source dest           # NOT: cp source dest
mv -f source dest           # NOT: mv source dest
rm -f file                  # NOT: rm file

# For recursive operations
rm -rf directory            # NOT: rm -r directory
cp -rf source dest          # NOT: cp -r source dest
```

**Other commands that may prompt:**
- `scp` - use `-o BatchMode=yes` for non-interactive
- `ssh` - use `-o BatchMode=yes` to fail instead of prompting
- `apt-get` - use `-y` flag
- `brew` - use `HOMEBREW_NO_AUTO_UPDATE=1` env var

**PowerShell 5.1 (the Windows shell here):**
- no `&&` — chain with `;` and check `$LASTEXITCODE` (a non-zero exit from `uv`/`poe` is normal noise on an otherwise green run)
- `bd create --description` with backticks in the markdown fails with `unknown shorthand flag`; pass multi-line descriptions with `--body-file <file>` (or `-` for stdin)
- the read tool caches images by path: copy a screenshot to a new filename before reading it again, or you get the stale picture

<!-- BEGIN BEADS INTEGRATION v:1 profile:full hash:bacef91e -->
## Issue Tracking with bd (beads)

**IMPORTANT**: This project uses **bd (beads)** for ALL issue tracking. Do NOT use markdown TODOs, task lists, or other tracking methods.

### Why bd?

- Dependency-aware: Track blockers and relationships between issues
- Git-friendly: Dolt-powered version control with native sync
- Agent-optimized: JSON output, ready work detection, discovered-from links
- Prevents duplicate tracking systems and confusion

### Quick Start

**Check for ready work:**

```bash
bd ready --json
```

**Create new issues:**

```bash
bd create "Issue title" --description="Detailed context" -t bug|feature|task -p 0-4 --json
bd create "Issue title" --description="What this issue is about" -p 1 --deps discovered-from:bd-123 --json
```

**Claim and update:**

```bash
bd update <id> --claim --json
bd update bd-42 --priority 1 --json
```

**Complete work:**

```bash
bd close bd-42 --reason "Completed" --json
```

### Issue Types

- `bug` - Something broken
- `feature` - New functionality
- `task` - Work item (tests, docs, refactoring)
- `epic` - Large feature with subtasks
- `chore` - Maintenance (dependencies, tooling)

### Priorities

- `0` - Critical (security, data loss, broken builds)
- `1` - High (major features, important bugs)
- `2` - Medium (default, nice-to-have)
- `3` - Low (polish, optimization)
- `4` - Backlog (future ideas)

### Workflow for AI Agents

1. **Check ready work**: `bd ready` shows unblocked issues
2. **Claim your task atomically**: `bd update <id> --claim`
3. **Work on it**: Implement, test, document
4. **Discover new work?** Create linked issue:
   - `bd create "Found bug" --description="Details about what was found" -p 1 --deps discovered-from:<parent-id>`
5. **Complete**: `bd close <id> --reason "Done"`

### Quality
- Use `--acceptance` and `--design` fields when creating issues
- Use `--validate` to check description completeness

### Lifecycle
- `bd defer <id>` / `bd supersede <id>` for issue management
- `bd stale` / `bd orphans` / `bd lint` for hygiene
- `bd human <id>` to flag for human decisions
- `bd formula list` / `bd mol pour <name>` for structured workflows

### Sync

bd stores issue history in Dolt:

- Each write auto-commits to Dolt history
- Use `bd dolt push`/`bd dolt pull` for remote sync
- Do not treat `.beads/issues.jsonl` as the sync protocol

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.

### Important Rules

- ✅ Use bd for ALL task tracking
- ✅ Always use `--json` flag for programmatic use
- ✅ Link discovered work with `discovered-from` dependencies
- ✅ Check `bd ready` before asking "what should I work on?"
- ❌ Do NOT create markdown TODO lists
- ❌ Do NOT use external issue trackers
- ❌ Do NOT duplicate tracking systems

For more details, see README.md and https://github.com/gastownhall/beads/blob/main/docs/getting-started/quickstart.md.

<!-- END BEADS INTEGRATION -->

## Agent commits and pull requests

One logical change per commit; never `git add -A`. Commit subjects follow
Conventional Commits with this repo's fixed vocabulary: type
`feat|fix|docs|refactor|test|chore|ci|build|perf|style|revert`, optional
scope from `ui, dataset, response, dashboard, client, engine, build, ci,
docs, test, beads, deps, probes, tools`, optional `!`, and a 1-72
character description; each change references its bead id in the subject
or the body (`dv-[a-z0-9.]+`).

Pull requests mirror [`.github/pull_request_template.md`](.github/pull_request_template.md):
Summary / Why (bead id) / Evidence (tests run + probes) / Risk & rollback /
Gates. Fill the Evidence section with the tests, probes and gates run for
the change.

### Commit message template

```text
<!-- commit-message-template: begin -->
type(scope): <short summary> (<bead id>)

<optional body: explain what and why>
<!-- commit-message-template: end -->
```

### PR body template

```markdown
<!-- Replace brackets, delete unused sections -->

## Summary

Replace with a short statement of what changed.

## Why (bead id)

Replace with the bead id(s) this PR addresses (dv-xxxx).

## Evidence (tests run + probes)

Replace with the tests run (commands) and the probes.

## Risk & rollback

Replace with the risk and how to roll back.

## Gates

Replace with the required gates for this change.
```

## Repository profile & overrides

The Beads block is generated by `bd setup codex` and governs only `bd` mechanics — it is re-generated on every run. This section and every other section in this file *outside* the Beads markers (`## Testing`, `## Git rules`, repository layout, quick start) are user-owned and govern project policy; where they conflict with the block, they win. Explicit user or orchestrator instructions override everything.

## Agent Context Profiles

- **Conservative**: Use `bd` for task tracking. Do not run git commits, git pushes, or Dolt remote sync unless explicitly asked. At handoff, report changed files, validation, and suggested next commands.
- **Standard (default)**: Use `bd` for task tracking. At handoff, report changed files, validation, and next commands. When the user's request is satisfied: run the gates (if code changed — pytest + tools/probes/run_all.py), git commit only the files changed for the task (never git add -A), and bd dolt push. Do not git push without being asked. Do not commit unrelated modifications or untracked files. Close the bead for the work with `bd close --reason`
- **Minimal**: Keep tool instruction files as pointers to `bd prime`; use the same conservative git policy unless active instructions say otherwise.
- **Team-maintainer**: Only when the repository explicitly opts in, agents may close beads, run quality gates, and commit as part of session close. A current "do not commit" or "do not push" instruction still wins.

## Session Completion

This protocol applies when ending a Beads implementation workflow. It is subordinate to explicit user, repository, and orchestrator instructions.

1. **File issues for remaining work** - Create beads for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **Handle git/sync by active profile**:
   ```bash
   # Conservative/minimal: report status and proposed commands; wait for approval.
   git status

   # Standard/Team-maintainer: report status and proposed commands, and unless current instructions forbid it:
   git pull --rebase
   bd dolt push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this repository profile.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.

## Git rules

- ❌ Do NOT `git push` without being asked. No profile authorizes it; only an explicit user request or orchestrator instruction does.

## Bead creation

Use `.beads/templates/bead-creation.md` for every new bead. Before creating: `bd list` + `bd search` for dedup, confirm the item is still open (closed items are in beads, not `docs/internal/explanation/design-records/index.md` — never re-create them), set type/priority, and order children with `bd dep add` so `bv` shows the work order. Descriptions are self-contained markdown: Outcome → Context (with file/section anchors) → Hooks → Tests (unit + e2e/probe, with what passing looks like). One bead, one outcome — split sequencing into separate beads. After creating, `bd show <id>` and fix anything that needs context you had to remember.

For agent-written beads, identity goes in the Dolt audit trail: pass `--actor <session id>` (the `ses_…` id of the session doing the work) when creating or claiming a bead, e.g. `bd create … --actor ses_… --json` and `bd update <id> --claim --actor ses_… --json`. Without it the actor defaults to the git user name, which cannot tell which session claimed the work. A description with backticks or newlines goes in a file passed with `--body-file`, not in `--description` (PowerShell mangles it).

When closing a bead, name the worktree the work happened in at the start of `--reason`: `bd close <id> --reason "Done in fix/ui-build-polish: <what landed>" --actor ses_…`. Use `Done in …:` rather than a bare `Done:` so a future reader can find the branch/worktree that carried the change, even after it is pruned. For work done in the main checkout, name it explicitly (`Done in master: …`) rather than leaving the worktree out.

## License

MIT — see [LICENSE](LICENSE). The engine checks are ported from the MIT-licensed `CUR_Res_CurationTools` (© 2026 Curation Services Team, Digital Research Alliance of Canada); see LICENSE for full third-party attributions.
