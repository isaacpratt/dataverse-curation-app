---
page_type: explanation
tgdp_template: Concept       # Concept | Explanation
audience: developer          # curator | developer | contributor | all
---
# Architecture

Dataverse Docent is a single PySide6 desktop process: the Dataverse API feeds approved downloads, the downloads feed a Python check engine, and the engine's report plus metadata completeness feed the GUI and a live request log. This page explains where the boundaries sit, what runs where, and the trade-offs behind those choices. It is background for changing the app, not a sequence of tasks.

## One process, strict boundaries

The app keeps one process so the views can share state cheaply, but it separates the work that is slow or failure-prone from the work that draws pixels. Network and engine work runs on parented `QThread` workers; the GUI thread only renders. The engine never touches the network, and `curation/` and `engine/` never import `ui/` or PySide6 — a rule enforced by import-linter rather than by review.

```mermaid
flowchart LR
    DS[Dataverse Native/Search API] -->|token auth, paginated search| C[Dataverse client]
    C -->|approved downloads| DM[Download manager]
    DM -->|staged files| E[Python check engine]
    E -->|DatasetReport JSON| UI[PySide6 GUI]
    MC[Metadata completeness] --> UI
    C -.->|request log| LOG[Live log page]
    UI -->|curation labels, decisions| C
```

The diagram is the dependency direction, not a call graph: solid arrows are the main data flow, the dashed arrow is an observational side channel (the request log), and the unlabelled arrow from metadata completeness means the GUI consumes its results. The client owns Dataverse, the download manager owns bytes on disk, the engine owns judgements about local files, and the GUI owns presentation. A change that crosses one of these lines is a design decision, not a refactor.

## The layers and why they are separate

| Layer | Owns | Why it is its own layer |
| --- | --- | --- |
| Dataverse client (`curation/client/`) | Token auth, total-driven paginated Search, pooled inventory enrichment, metadata, file inventory, downloads, versions, timestamps, notifications, curation labels | The only layer that knows API shapes, retries and expected refusals. Keeping it alone means the engine stays headless and testable. |
| Download manager (`curation/download_manager.py`) | Size quotes, the approval gate, skip-if-staged, streaming, originals, verification, staging | Moves bytes and makes a promise about what is on disk. The engine consumes that promise without knowing how it was kept. |
| Check engine (`engine/`) | Per-format checks, registry-driven dispatch, `DatasetReport`, badge taxonomy, scan caps | Pure functions of local files. The same code runs in the GUI and in headless mode. |
| Metadata completeness (`curation/metadata_check.py`, `curation/review_rules.py`) | Versioned rulesets, field and text rules, response templates | Curation judgement about description, not file bytes; shares the report vocabulary without being a file check. |
| Local state (`curation/storage.py`, `curation/dashboard_cache.py`) | SQLite state and JSON caches | A disposable, rebuildable view of remote state, so a cold start can paint before the network answers. |
| GUI (`ui/`) | Dashboard, dataset detail, settings, review configuration, log, the kit and the theme | The only layer allowed to paint. It renders report structures without knowing individual checks. |

The engine's purity buys the headless entry point: `main.py --headless` exercises the same report contract without a window. It also buys a hard architectural contract — because the engine cannot import the view layer, a check can never acquire a hidden dependency on a widget or a screen.

## Threading: the GUI thread never blocks

Long work is moved off the GUI thread rather than made interruptible there. Workers are parented to their views and chain `deleteLater` on completion. When a detail view is discarded while its workers are still live, the main window adopts them; a live `QThread` is never destroyed, because Qt aborts the process if one is. Registration and interruption checks live in `ui/workers.py`, with hooks on `aboutToQuit` and at exit.

A dataset runs one check at a time, and each result is persisted as a `DatasetReport`, so a crash during a long review loses nothing that cannot be recomputed. The Log page polls the in-memory application log on an 800 ms timer, gated to page visibility, with a 200 ms search debounce. The log itself is a 2,000-line ring with token redaction; it is a diagnostic surface, never a store of secrets.

## How a review moves through the system

A dashboard refresh pages the Search API at `per_page=1000`, driven by the first response's `total_count`, deduplicates by persistent ID, and enriches drafts first with a small pooled batch of version fetches. That pass writes the cache and the queue. The first paint comes from the cache; a background diff reports what is new, updated or removed. Very large collections are painted through a bounded row window so the filter and sort stay responsive while the visible set is capped.

Opening a dataset schedules a metadata load: citation blocks, inventory, curation state, version comparison and timestamps arrive on a worker, and the detail page fills in as they land. **Download Dataset** quotes the transfer first, using original size for tabular files, and waits for approval. Once approved, the bundle streams to a partial file and is renamed atomically; originals are fetched and `.tab` siblings removed for an originals-only deposit; `verify()` returns `(ok, problems, warnings)` rather than a single pass/fail, because a checksum mismatch and a recoverable warning are different curator facts. Both streaming loops poll a cancellation flag so the detail page's Cancel is real.

Checks then dispatch per file and at dataset level, writing reports under the staged dataset's workspace folder. The curator's attention lands on the main column — the page header, metadata completeness, dataset checks and file checks — and on a sidebar that is one tabbed panel (Preview, Version log, Dataset log) rather than a stacked column. A verdict and per-finding dispositions live alongside the report, and the label push travels back through the client to Dataverse. The workflow rail only navigates between these sections; it deliberately never starts a download or an export.

## Local state is a cache, not the source of truth

`workspace/state.db` holds datasets, files, check results, the append-only curation timeline, per-finding dispositions, sensitivity reviews and follow-ups. Dispositions are keyed by a stable hash of check ID, path and message, so a re-run that reproduces a finding re-attaches the curator's decision instead of creating a new unresolved row.

Alongside it, JSON caches hold summed sizes, per-instance label sets, the last dashboard crawl for instant paint and change-only refresh, and per-table column layouts. Layout entries are versioned; an entry for a different column shape or a newer schema is ignored rather than half-applied.

Two files are user-editable and therefore follow a location policy rather than living in the workspace: `config.json` and `requirements_profiles.json`. Installed builds keep them under `%APPDATA%\Dataverse Docent\`, where an update or uninstall cannot reach them; portable builds keep them beside the executable; development runs use the working directory. One resolver, `config.resolve_user_file`, owns that rule, with a one-time copy from the old location. The portable package is recognised by a marker at its root, because it shares the `current/` and `Update.exe` layout with an installed copy.

## UI layering: palette → role → component

Every pixel comes from one place, and there are exactly three layers. A view composes them; it never paints.

The palette in `ui/theme.py` says what a colour is — `PRIMARY`, `SURFACE_CONTAINER_LOW`, `ERROR` — with no meaning attached. The role layer says what a colour is for — `ACCENT_PRIMARY`, `SURFACE_CARD`, `TEXT_DANGER` — as a mapping over the palette, one table per theme, so a theme swap is a table edit. The kit in `ui/widgets.py` builds what the user touches: `make_action_button()`, `make_badge()`, `make_list()`.

Only `ui/theme.py` and `ui/widgets.py` may name a palette entry. A view names a role, the kit builds the component, and the theme owns the rules. This is checked, not reviewed: `ui/tests/test_theme_conformance.py` fails the build when a view paints for itself, names a raw colour, builds a raw input widget or writes a button sheet by hand. The guards parse source with `ast`, so they are cheap, exact and need no window.

The role names are stable; what they resolve to is not. `ui/theme.py` holds one table per theme — `LIGHT_ROLE_TABLE` and `DARK_ROLE_TABLE` over the same role names — plus a resolver and `set_active_theme()`. **Settings → General** selects Light, Dark or Auto (follow system), so a theme change swaps tables instead of repainting views. The role groups give an idea of the vocabulary:

| Group | Purpose |
| --- | --- |
| Text | Copy on a known surface; each role names the surface it sits on, which makes the pairing checkable. |
| Surface | The plane a component sits on — page, card, header band, disabled face. |
| Border | An edge that separates, an edge that carries meaning, an edge of an unusable control. |
| Accent | The brand fill and its states; a component asks for "the accent", not for blue. |
| State | How an error, a pass and a caution look: a face (surface, border), an ink that sits on it, and a mark. Text and graphic roles are separate because their contrast floors differ. |

Legibility is data too. `theme.CONTRAST_PAIRS` and `theme.BADGE_CONTRAST_PAIRS` list every painted foreground/background pair with its floor, and `ui/tests/test_contrast.py` reads that table:

| Kind | Floor | Why |
| --- | --- | --- |
| text | 4.5:1 | WCAG 2.1 AA for normal-size text. |
| graphic | 3:1 | WCAG 2.1 AA for icons and other non-text marks. |
| disabled | 3:1 | Disabled controls are exempt from WCAG 1.4.3; the app still holds them to 3:1 so an unusable control reads as present. |

That table caught three real defects: a disabled primary button at 2.35:1, muted text at 2.54:1 and a green badge fill at 3.30:1. Each now clears its floor. The same single-source idea shapes the button system — `theme.button_qss(kind)` generates both the app-level rule and the widget-level copy, so the two cannot drift. Labels wear object-name tokens, and a label whose text changes at runtime changes its token and re-polishes rather than painting itself.

The deeper rationale, including the Qt behaviours that forced these rules, is in [UI conventions](ui-conventions.md).

## One table, one layout owner

Every table and tree is built from `ui/widgets.py` and persists its layout through one `TableLayout` controller per header. `AppTable`, `AppTree` and `AppTreeWidget` share the header chrome and the same user-gesture signal; a view that needs a different table subclasses one of them.

The controller owns the construction snapshot, restore, persistence and reset, so no view repeats the wiring. The central rule is that only user gestures are persisted:

```python
self._layout = TableLayout(workspace, "dataset_files", tree.header(), view=tree)
self._layout.restore()  # the saved layout wins over the content fit

with self._layout.suppressed():  # the app's own change: not persisted
    tree.fit_columns_to_contents(floors={0: 260})

self._layout.reset()  # clears the saved entry, restores the snapshot
```

Programmatic resizes run inside `suppressed()` because a content fit, a viewport refit or a state restore must never overwrite a width the user chose. Four copies of wiring `sectionResized` straight to a save are how the file manifest once lost its widths on every refresh. The kit reports a gesture only when the user could have caused it, since Qt reports layout-owned and stretched sections the same way it reports a drag.

Geometry is part of the contract. The queue has no horizontal scrollbar, so its visible widths must add up to the viewport exactly; the fit shaves the difference off the widest sections. The queue uses the table's own header as its column bar — an older split header needed two-way size and order sync and produced clipped columns and an off-centre label. A table flush inside a card paints square end caps and transparent scrollbar lanes, because Qt never clips a child to a parent's border radius and a filled lane paints over the card's rounded corner. All text sizes come from the theme's four `FONT_*` constants (12/13/16/22px) and object-name tokens; a raw `font-size: Npx` anywhere fails the type-scale test.

## Reports and extensibility

The engine and the GUI communicate through `DatasetReport` JSON, implemented in `engine/report.py` and specified in the [report contract](../../reference/report-contract.md). The GUI renders that structure directly, without knowing individual checks; headless mode exercises the same contract. A format check is a new module in `engine/checks/` implementing `Check`, registered in the registry. The Automated checks card and `list_planned_checks()` pick it up automatically, and missing optional libraries surface as "Missing …" rather than errors.

Scope is now declared, not inferred: every check states whether its findings are about the dataset or a file, the registry refuses a class that omits the declaration, and routing follows it. Extensions only say which files a check reads, so a cross-file check can still report once for the dataset. All 24 registered checks declare a scope. Human-readable names come from one `TITLES` registry, so a check is never shown to a curator by its raw ID. See the [checks reference](../../reference/checks.md) for what each check examines.

## Startup and first paint

The window paints its shell before the cached dashboard, local state reads or any network call. `main.py` shows the window, processes the first frame, paints it synchronously and reveals it, then starts the background load. Until that reveal the window is cloaked out of DWM composition, so neither an empty client nor a native title bar can flash on screen. Settings (with Help and About as entries in its left navigation), Review configuration and Log are built on first navigation, keeping the initial widget tree small. Pointing `DOCENT_STARTUP_LOG` at a file records one row per phase; the probe is inert when the variable is unset.

## Packaging and deployment

There is one build artefact. `poe build` produces `dist/DataverseDocent/DataverseDocent.exe` in onedir form, with safe trims only — every format library stays in. The folder launches in about two seconds because nothing is re-extracted and re-scanned on each run; the earlier onefile layout paid that cost on every launch. `poe pack` turns the same folder into a Velopack release: a per-user `Setup.exe`, a portable zip, a `nupkg` and the update feed.

Keeping one build is a deliberate simplification. The portable zip is the small download the old `lite` variant existed to provide, so a second build bought cost without buying choice. Every format library ships in both the installer and the zip, and a frozen run that lacks a library names a reinstall rather than a second download.

Install identity is fixed in `tools/build/check_pack.py`: the pack ID names the install directory and the update feed, so changing it would orphan existing installs instead of updating them. Updates are deltas when a previous release of the same channel is available; a full package is built otherwise. The .NET SDK is required only to run the packer, never by the shipped app. Signing through a managed service (SignPath Foundation) is wired into the release workflow and gated on the `SIGNPATH_*` secrets: the built exe is signed before packing and the packed installer after, and with the secrets absent the steps skip and the build is published unsigned. No secrets are configured yet, so current Windows builds are unsigned and checksums are published for verification. No R runtime ships: R was needed only during the port for parity verification. macOS is deferred, because an unnotarised app is blocked by Gatekeeper and notarisation needs a paid developer program.

The update check lives in `ui/updater.py`, split into a Qt-free core and thin `QThread` wrappers. The installed app asks the repo's public GitHub releases feed through Velopack's `GithubSource` with no token, so the automatic check is recorded in `ui_prefs.json` and runs at most once a day; the About button forces a check but waits out a sixty-second manual cooldown, so repeated clicks cost nothing. The check and the download run off the GUI thread as workers registered with `ui.workers.register_worker`, progress reaches the pane by signal, and the update is queued with `wait_exit_then_apply_updates` so it installs on the restart the curator approves. A portable zip or a source checkout has no Velopack locator and reports updates as unavailable, and every failure is classified into one Log line rather than a dialog or traceback.

## Decision log

The dated decision log and the rationale collected from the public pages are kept in [Design decisions](../design-decisions.md). The proposal snapshots that produced several of those decisions are described in [Design records](design-records/index.md).
