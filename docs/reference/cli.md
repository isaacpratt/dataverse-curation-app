---
page_type: reference
tgdp_template: Reference     # Reference | Glossary
audience: all                # curator | developer | contributor | all
---
# Command-line reference

The CLI is defined by `main.build_parser()` (`argparse`; description from `t("app.cli.description")` = "Dataverse Docent"). The help text and flag table below are generated from that parser by `poe docs-gen-cli`; do not edit the marked block. Headless rules are in [Headless mode](#headless-mode).

## Arguments and flags

<!-- BEGIN GENERATED CLI REFERENCE -->

```text
usage: main.py [-h] [--headless] [--gallery] [--doctor] [--out OUT]
               [--format {json,md,both}] [--persistent-id PERSISTENT_ID]
               [--export-record] [--config CONFIG] [--dataverse DATAVERSE]
               [--trace-popups]
               [dataset_dir]

Dataverse Docent

positional arguments:
  dataset_dir           staged dataset directory (headless mode)

options:
  -h, --help            show this help message and exit
  --headless            run checks on a local directory and write a JSON
                        report
  --gallery             open the component gallery (every kit component on one
                        page)
  --doctor              check config, API token, workspace and format
                        libraries, then exit
  --out OUT             output report path
  --format {json,md,both}
                        report format: json, md, or both (default: json)
  --persistent-id PERSISTENT_ID
                        dataset persistent ID
  --export-record       also write a dated curation-record folder beside the
                        report
  --config CONFIG       path to config.json (default: ./config.json)
  --dataverse DATAVERSE
                        override dataverse base URL (e.g.
                        https://demo.borealisdata.ca)
  --trace-popups        log top-level windows beside the executable, for the
                        popup-flicker hunt (dv-9kbg)
```

| Argument | Form | Default | Help |
| --- | --- | --- | --- |
| `-h`, `--help` | flag | — | show this help message and exit |
| `--headless` | flag | `False` | run checks on a local directory and write a JSON report |
| `--gallery` | flag | `False` | open the component gallery (every kit component on one page) |
| `--doctor` | flag | `False` | check config, API token, workspace and format libraries, then exit |
| `dataset_dir` | optional positional | — | staged dataset directory (headless mode) |
| `--out` | value | `curation_report.json` | output report path |
| `--format` | choice (json|md|both) | `json` | report format: json, md, or both (default: json) |
| `--persistent-id` | value | `""` | dataset persistent ID |
| `--export-record` | flag | `False` | also write a dated curation-record folder beside the report |
| `--config` | value | `config.json` | path to config.json (default: ./config.json) |
| `--dataverse` | value | None | override dataverse base URL (e.g. https://demo.borealisdata.ca) |
| `--trace-popups` | flag | `False` | log top-level windows beside the executable, for the popup-flicker hunt (dv-9kbg) |

<!-- END GENERATED CLI REFERENCE -->

## Headless mode

Headless mode runs the check engine on a local staged directory and writes the [DatasetReport](report-contract.md). It performs no network calls and uses no API token.

| Rule | Behaviour |
| --- | --- |
| Directory required | Missing `dataset_dir` is an argparse error |
| GUI-only flags | Passing `--dataverse` or a non-default `--config` under `--headless` is an argparse error |
| Directory validation | A missing path or a path that is not a directory is an argparse error |
| Output directory | Created before the run; an `OSError` is an argparse error |
| Run failure | Any exception in `run_report_to_file`, or in the optional curation-record export, prints to stderr and returns exit 2 |
| Output summary | Prints a report-written line (written paths, file count, warning count), a synthesized verdict line, and, with `--export-record`, the record folder path |
| Format `both` | Writes JSON and Markdown side-by-side; the second path has the opposite suffix of `--out` |

## Doctor

`--doctor` checks an installation without opening the GUI. It reads the same
`--config`/`--dataverse` values as the desktop app and prints one pass/fail row
for each of:

| Check | Passes when |
| --- | --- |
| Configuration | `config.json` (or the built-in defaults) loads with a usable `https://` base URL |
| Authentication | one authenticated GET to `/api/users/:me` answers 200 with a Dataverse JSON body |
| Workspace | the configured workspace exists, is a folder and accepts a write probe |
| Optional libraries | every format library in the Settings Extensions list resolves |

A failure prints a named reason and a next action, such as replacing a refused
token or fixing the workspace path. The API token is never printed.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Clean — no error-level findings, or every `--doctor` check passed |
| 1 | Headless: one or more error-level findings (`level == "error"` with `passed: false`) in `dataset_checks` or any `files[].checks`; warnings alone do not fail the run. Doctor: at least one named check failed |
| 2 | Usage or IO failure — invalid/missing directory, GUI-only flag under headless, uncreatable output directory, or a run/export exception |

## See also

- [Report contract](report-contract.md)
- [Configuration reference](configuration.md)
- [Glossary](glossary.md)
