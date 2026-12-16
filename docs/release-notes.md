---
page_type: governance
tgdp_template: Release notes
audience: all
---

# Release notes

The authoritative list of releases, with every published asset and checksum, is [GitHub Releases](https://github.com/isaacpratt/dataverse-curation-app/releases). This page summarises the channels and the most recent changes; it does not replace the release pages. Each GitHub release carries the `CHANGELOG.md` section for its version as its description; the release workflow sets it from the promoted heading.

## Channels

| Channel | Tags | What you get |
| --- | --- | --- |
| Stable (`win`) | `vX.Y.Z` | Published release and the in-app updater's stable feed. |
| Prerelease (`win-beta`) | `vX.Y.Z-rc.N` or `vX.Y.Z-beta.N` | Marked pre-release, with separately named assets and feed so prereleases never reach the stable updater. |

Every release includes a Windows Setup executable, a portable zip, and `SHA256SUMS.txt`. A delta package is built against the previous release of the same channel when one exists; otherwise a full package is published. Current builds are unsigned — verify the checksum before running the installer. Signing through a managed service is planned, not yet shipped.

## Unreleased and 0.2.0

The entries below are condensed from `CHANGELOG.md`; see that file for the full list.

### Unreleased

- **The Response page is a composer** — the findings list sits in a collapsible sidebar on the right and the letter is one editable page: switch a finding off to drop its paragraph, edit any paragraph in place, follow the connector line from each recommendation to its text, filter by severity, hide the sidebar for a full-width letter, and move a finding with its up/down arrows. Regenerate, Copy, Export and Reset templates stay on the letter, and the letter, its switches and its order are saved per dataset.
- **Dataset header rebuilt** in three bands from the approved mockups, with a compact status widget and rail actions that only navigate.
- **Checks declare their scope** — all 24 checks now state whether their findings are dataset-level or file-level, and the dispatcher routes on that declaration.
- **The application core moved to `curation/`**, and the dataset detail page was split into sections under `ui/dataset/`.
- **All application code is type-checked under full `--strict`** (ADR 0008); only the four test packages relax the "annotate everything" rules.
- **Documentation is built from Markdown by Zensical** (ADR 0009) and [published on GitHub Pages](https://isaacpratt.github.io/dataverse-curation-app/); CI builds it strictly on every pull request and deploys on master pushes.
- **Dark mode ships** — Settings → **General** offers Light, Dark and Auto (follow system), with auto-switching driven by the operating system. The theme has separate light/dark role and contrast tables, the app mark and taskbar icon have dark variants, and the component gallery can show both themes side by side.
- **UI fixes** cover check-box appearance, unclassified Qt warnings failing the build, review-rule selection by click, two review rule cards, entry-check parameter layout, and the split into Dataset checks and File checks sections.
- **Typography is bundled** — Inter for 12/13px body text, Fraunces for all 16/22px display styles and JetBrains Mono only for the raw metadata field; each face ships with its OFL licence, so the app no longer depends on host fonts. The type scale has four steps (12/13/16/22px) and monospace is opt-in.
- **The review UI was tightened** — one tabbed sidebar replaces the stacked log column, the two check sections share one progress/verdict vocabulary, and fixes cover the rail, sidebar tabs, header scroll, card tools, version reset, dashboard fit, settings responsiveness and authentication, check filters and summary, the warning face, disposition logging, note button, combo popups and fractional display scaling.

### 0.2.0 (2026-11-16)

- **uv is the package manager** and poe is the task runner; the committed lockfile is enforced in CI and pre-commit.
- **pre-commit is the local gate**, with codespell, a `config.json` guard, ruff, actionlint, and EOF/whitespace fixers.
- **Token storage moved to the OS credential store** (Windows Credential Manager via `keyring`); `config.json` keeps only `api_token_source`.
- **Configuration validation** reports the exact field on bad shapes and validates environment overrides.
- **The `client/` package replaced the single large client module**; the old `dataverse_client.py` compatibility shim was subsequently removed (the app is not a library).
- **CI** gained SHA-pinned actions, coverage gates, a headless smoke, UI probes, and an OSV dependency audit.
