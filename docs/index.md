---
page_type: home
tgdp_template: Home
audience: all
---

# Dataverse Docent

A desktop curation assistant for Alliance Dataverse. It pulls datasets
submitted for review, gates downloads behind curator approval, runs automated
format checks on the files, checks metadata completeness against a
configurable ruleset, and turns the findings into an exportable curation
report and a response draft.

## Find your way

| I want to… | Go to | What you get |
| --- | --- | --- |
| Learn by doing — complete one review from start to finish | [Tutorial: your first review](tutorials/first-review.md) | A guided first experience |
| Get something done — install, configure, download, respond, run checks headlessly | [How-to guides](how-to/install.md) | Task-focused steps |
| Look something up — a check ID, a config key, an endpoint, a CLI flag | [Reference](reference/checks.md) | Factual, lookup-only details |
| Fix a problem | [Troubleshooting](troubleshooting.md) | Symptoms, causes and remedies |
| See what changed between versions | [Release notes](release-notes.md) | A summary of shipped changes |

## Install at a glance

1. Download the latest release from [GitHub Releases](https://github.com/isaacpratt/dataverse-curation-app/releases).
2. Run `DataverseDocent-win-Setup.exe` — or unzip `DataverseDocent-win-Portable.zip` and run `DataverseDocent.exe`.
3. Optional: before running it, verify the download by comparing its SHA-256 hash with the line for that file in `SHA256SUMS.txt` — the [installation guide](how-to/install.md) shows the one command.

The released build is unsigned, so Windows SmartScreen warns on first run; [verify the checksum](how-to/install.md), then choose **More info → Run anyway**. Building from source is a developer task, covered in the installation guide's [Run from source](how-to/install.md#run-from-source) section.
