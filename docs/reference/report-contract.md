---
page_type: reference
tgdp_template: Reference     # Reference | Glossary
audience: all                # curator | developer | contributor | all
---
# Report contract

`DatasetReport` (`engine/report.py`) is one JSON structure shared by the engine, the GUI and headless export. The GUI renders it directly and never learns individual checks.

## Shape of a report

`engine/checks/base.py:CheckResult` serializes with `to_dict()`/`from_dict()` (identity round-trip). `FileEntry` validates on load (`path`, `size_bytes` required).

```json
{
  "persistent_id": "doi:10.5072/FK2/EXAMPLE",
  "label": "Example dataset title",
  "engine_version": "0.2.0-rc.1",
  "timestamp": "2026-08-26T12:00:00+00:00",
  "dataset_checks": [
    {"check_id": "inventory.extensions", "level": "info", "passed": true,
     "message": "3 files; .csv: 2, .xlsx: 1", "details": {"counts": {".csv": 2, ".xlsx": 1}}},
    {"check_id": "inventory.unchecked_types", "level": "warning", "passed": false,
     "message": "1 file(s) with no automated check (.mat) — manual review required",
     "details": {"extensions": [".mat"]}}
  ],
  "files": [
    {"path": "data/raw.csv", "size_bytes": 12345, "mime_type": "text/csv",
     "checks": [
       {"check_id": "format.text.line_endings", "level": "warning", "passed": false,
        "message": "Mixed line endings detected", "details": {"line_endings": {"LF": 900, "CRLF": 3}}},
       {"check_id": "format.xlsx.openable", "level": "warning", "passed": true,
        "message": "Missing: pip install openpyxl — check not executed", "details": {"skipped": true}}
     ]},
    {"path": "DataDictionary.xlsx", "size_bytes": 100203,
     "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "checks": []}
  ]
}
```

## DatasetReport fields

| Field | Type | Semantics |
| --- | --- | --- |
| `persistent_id` | string | Dataset identity, from the inventory / detail header |
| `label` | string | Dataset title, from the inventory / detail header |
| `engine_version` | string | Engine package version (`engine.__version__`) recorded when the report was produced; a schema change is not guarded separately |
| `timestamp` | string | ISO-8601 UTC production time (`datetime.now(UTC).isoformat()`) |
| `dataset_checks` | list of `CheckResult` | Whole-dataset findings: extension census (`inventory.extensions` + `zero_byte`/`executables`/`system_junk`), access restrictions (`inventory.restricted_files` / `inventory.embargoed_files` — file names and embargo dates), the terms-of-access assessments (`sensitivity.restricted-terms` / `sensitivity.embargoed-files`) and the no-automated-check hint (`inventory.unchecked_types`) |
| `files` | list of `FileEntry` | One entry per staged file (path relative POSIX, size_bytes, mime_type). Empty `checks` = no check applied or file skipped. Which list a finding lands in follows the check's declared scope (`dataset` → `dataset_checks`, `file` → that file's `checks`), never its extensions. `files[]` feeds the File checks section (folder → file → check tree); `dataset_checks` feeds Dataset checks. The two sections never repeat a finding, and each summary counts its own list only. |

## FileEntry and CheckResult fields

`FileEntry` (`engine/report.py`) and `CheckResult` (`engine/checks/base.py`) are dataclasses with `to_dict()`/`from_dict()`.

| Object | Field | Type | Semantics |
| --- | --- | --- | --- |
| `FileEntry` | `path` | string | Required on load; file path relative to the staged directory, POSIX separators |
| `FileEntry` | `size_bytes` | integer | Required on load |
| `FileEntry` | `mime_type` | string | Optional; defaults to `""` |
| `FileEntry` | `checks` | list of `CheckResult` | Optional; defaults to `[]` |
| `CheckResult` | `check_id` | string | Registry ID of the check that produced the result |
| `CheckResult` | `level` | string | `info`, `warning` or `error` |
| `CheckResult` | `passed` | boolean | Whether the policy held |
| `CheckResult` | `message` | string | Human-readable finding text |
| `CheckResult` | `details` | object | Structured payload; optional keys include `skipped`, `count`, redacted samples/findings (see Finding-list caps), and `evidence` (assessment indicators) |
| `CheckResult` | `rationale` | string | Optional; omitted when empty. Bespoke "why this matters" text; falls back to the guidance registry |
| `CheckResult` | `remediation` | string | Optional; omitted when empty. Bespoke "how to fix" text |
| `CheckResult` | `score` | integer | Optional; omitted when `null`. Assessment score 0–100 (sensitivity questions) |
| `CheckResult` | `band` | string | Optional; omitted when `null`. Score bands `likely-no` (0–39), `maybe` (40–74), `likely-yes` (75–100), plus `not-scanned` (no source could be read) and `incomplete` (a structural state reported instead of a score, e.g. restricted/embargoed files without custom terms) |
| `CheckResult` | `basis` | integer | Optional; omitted when `null`. Reliability of the score, 0–100 (coverage × source authority) |

Load validation raises `ValueError` on a non-object payload, a missing required field, or a non-dict/non-list container. Scalar fields are coerced (`str()`, `int()`, `bool()`), so a value of the wrong scalar type is converted rather than rejected.

## Levels and badges

The GUI badge and the Markdown `Result` column use different words for the same classification (`engine.status.classify()`):

| GUI badge | Markdown `Result` | Level | Meaning |
| --- | --- | --- | --- |
| Complete | PASS | passed:true (not skipped) | Policy held; no action (e.g. "NetCDF variables: 12") |
| Warning | WARN | warning level + passed:false | Review; likely a fix or a note to the researcher |
| Error | FAIL | error + passed:false | Integrity problem (unparseable, corrupt) |
| Skipped | SKIPPED | `details.skipped: true` at any level | Could not run (missing lib, encrypted, size caps, legacy, unreadable) via `_util.skipped()`; classification keys off the flag alone, so an info-level skip is still Skipped/SKIPPED |

Checksum mismatch is not a check result and never carries one of these badges: it is reported by the download-verification gate before checks run (see [Checks reference](checks.md#download-verification-a-gate-not-a-check)).

A "check not executed" result from `_util.missing_library()` is `warning + passed:true + details.skipped`, so it renders as Skipped (GUI) / SKIPPED (Markdown), not Warning/WARN.

Sensitivity not-scanned rows (`band: not-scanned`) are `warning + passed:false + details.skipped:true` (for example `reason: "inventory not loaded"` in a headless run). Classification keys off the flag alone, so they count as Skipped — never as findings and never as passes — on every surface (headless findings and exit code, the verdict, Markdown, the GUI all count through `engine.status`). The `sensitivity.identifier-risk` row additionally carries `details.small_cell: {checked: false, reason}` because small-cell (k<5) counting is not run (no per-cell frequencies reach the engine); absence of a small-cell signal must be read as "not counted", not "none found". That record is unconditional: every identifier-risk emission path — scored, not-scanned and hidden follow-up — carries the same `details.small_cell` shape, together with the zero-weight `small-cell (k<5) not checked` evidence entry. Accepted risk, stated explicitly so the pass is never misread: when Q5 is scored, a `likely-no` result remains a pass (`passed:true`) on the identifier-risk signal alone, even though small-cell counting is unchecked — the pass covers identifier risk only. Small-cell risk is explicitly not counted and is not a pass or fail signal for Q5: it neither downgrades a `likely-no` pass nor raises one, and pass/fail counts, the verdict and the headless exit code are unchanged by it. Curators count cell sizes themselves.

Always-emit: when a module runs, it emits exactly one `CheckResult` per owned (specific/sub-)check_id — passes included. (The module's family ID itself is emitted only where it is the sole owned ID, alongside sub-IDs for `inventory.extensions`, or as a crash fallback; see [Checks reference](checks.md#registry-guidance).) Absent IDs mean "never ran", never a silent pass. `status.summarize()` aggregates passed / failed-error / failed-warning / skipped / total; `file_status()` rolls a file row up to one label.

## Finding-list caps

`details` may cap long lists while `details.count` keeps the full total; the message always discloses it — e.g. `analysis.py: 115 potential secret(s) — showing first 20 of 115`, `data.csv: 47 possible PII value(s) — showing first 10 of 47 sample(s)`.

Value-bearing samples never carry the raw matched value. PII samples (`details.samples[]`, from `_util.pii_result`) keep `type` and replace `value` with the redaction marker `***`, with the matched value's `length` kept alongside; secret findings (`details.findings[]`, from `format.secrets`) keep `rule_id`, `description`, `severity` and `line`, replace `secret` with `***`, and keep its `length`. Redaction happens when the `CheckResult` is built (and again on load for reports saved before it, via `CheckResult.__post_init__`), so JSON, Markdown and the GUI all see only the marker — opening the staged file at the reported line/row is how the value itself is inspected. Verdicts, counts, types and labels are unchanged.

## Check-ID namespaces

| Namespace | Examples | Scope |
| --- | --- | --- |
| `inventory.*` | `inventory.extensions`, `inventory.zero_byte`, `inventory.executables`, `inventory.system_junk`, `inventory.restricted_files`, `inventory.embargoed_files`, `inventory.unchecked_types` | dataset-level |
| `format.<format>.*` | `format.csv.structure`, `format.gpkg.layers`, `format.pdf.text`, `format.secrets` | per-file |
| `metadata.*` | `metadata.var_coverage`, `metadata.readme_sections` | dataset-level |
| `sensitivity.*` | `sensitivity.human-participants`, `sensitivity.indigenous-data`, `sensitivity.restricted-terms`, `sensitivity.embargoed-files`, `sensitivity.consent-reb`, `sensitivity.identifier-risk` | dataset-level |

Registered checks live in `engine/checks/__init__.py:registry` (25 modules, one family ID each). `engine/runner.py:list_planned_checks` enumerates IDs before execution — shown in the **Automated checks** card as planned badges, then as results. The literal registry index, with module and scope for each family ID, is in [Checks reference](checks.md#check-id-index).

## Serialization and export

| Operation | Implementation | Behaviour |
| --- | --- | --- |
| JSON round-trip | `DatasetReport.to_dict()`/`from_dict()`, `FileEntry` likewise | Identity round-trip for reports this version produced; a legacy payload holding raw sampled values is redacted on load (see Finding-list caps) |
| JSON save/load | `save(path)`/`load(path)` | Pretty-printed JSON (indent 2), atomic temp-file + `os.replace` |
| Markdown | `to_markdown()`/`save_markdown(path)` via `engine/report_md.py` | Header, Summary, Dataset-checks table, Files grouped by directory, Skipped (missing libraries) section; Markdown save is also atomic |
| GUI export | `ui/dataset/actions_section.py:_on_export` | Save dialog defaulting to `workspace/downloads/<dataset>/reports/`; JSON + Markdown side-by-side (JSON canonical, Markdown derived). Export is logged to `curation_actions`; the manifest tree (`ui/checks_tree.py`: folder › file › check) renders from `report.files[].checks` |
| Headless | `engine/runner.py:run_report_to_file(dir, out, pid, fmt)` | `--format json|md|both` (default json) |

## See also

- [Checks reference](checks.md)
- [Command-line reference](cli.md)
- [Glossary](glossary.md)
