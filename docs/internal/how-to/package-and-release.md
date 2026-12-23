---
page_type: how-to
tgdp_template: How-to
audience: developer
---

# Package and release

Build the Windows artefacts, verify them locally, then publish from CI. For the authoritative list of published versions, see [the release notes](../../release-notes.md).

## Prerequisites

- A green CI run on `master`.
- Python 3.11+, uv, and the committed lockfile.
- The .NET 10 SDK and the `vpk` tool, installed once per machine:

  ```powershell
  dotnet tool install -g vpk
  ```

- The release version set in `engine/__init__.py` **before** building: `poe pack` reads that literal, so artefacts built before the bump carry the old version.

## Steps

1. Build the onedir app folder:

   ```powershell
   uv run poe build
   ```

   This writes `dist/DataverseDocent/DataverseDocent.exe` and copies `config.example.json` beside it. PyInstaller flags live in `tools/build/build_app.py`.

2. Pack the folder into a Velopack release:

   ```powershell
   uv run poe pack
   ```

   This writes `dist/releases/`: the Setup executable, the portable zip, the `.nupkg`, and the update feed.

3. Verify the release directory without rebuilding:

   ```powershell
   uv run poe check-pack
   ```

4. Smoke-test the frozen executable:

   ```powershell
   uv run poe smoke
   ```

   Set `DOCENT_SMOKE_EXE` to inspect a different executable.

5. Confirm the release version. `__version__` in `engine/__init__.py` (for example `"0.2.0"`) was set before step 1 and committed; the wheel metadata, About pane, and updater read this literal, and the release job refuses a tag that disagrees with it. Locally packed artefacts are for verification only — CI rebuilds from the tagged source.

6. Promote the changelog:

   Rename the `## [Unreleased]` heading to the release version with its
   date, for example `## [0.2.0] - 2026-12-16`, in `CHANGELOG.md`, and
   commit that change. The release workflow extracts the release notes
   from that version's section (tools/build/extract_release_notes.py);
   a missing or empty section fails the release before anything is
   published.

7. Release by tag push:

   ```powershell
   git tag v0.2.0
   git push origin v0.2.0
   ```

   The workflow runs the full gate, checks the tag against `engine.__version__`, builds, packs, and publishes. `vpk` uploads the setup executable, the portable zip, the packages, and the feed as a draft; the workflow then attaches `SHA256SUMS.txt`, sets the release body from the version's `CHANGELOG.md` section (step 6), and publishes that draft. Nothing is publicly visible until every asset is attached.

8. Choose the channel with the tag. A plain `v0.2.0` publishes the stable `win` channel. A prerelease tag such as `v0.2.0-rc.1` or `v0.2.0-beta.1` packs the `win-beta` channel and publishes a pre-release; its assets and feed are named separately so prereleases never reach the stable updater.

9. Or dispatch the release instead: in GitHub, open Actions → Release → Run workflow and supply the version (for example `0.2.0`). It reuses an existing tag when present, so a failed release can be re-run without creating a second tag.

10. Yank a bad release by deleting its GitHub release (and, when appropriate, its tag). Installed copies stop seeing that version as an update once the feed regenerates; users reinstall the previous Setup executable from the release page. An aborted publish leaves a draft release, never a half-published one.

## Signing

Released Windows binaries carry an Authenticode signature from **SignPath Foundation** once the repository has its SignPath secrets. SignPath is a managed signing service: it holds the signing key and signs on request, so no certificate or key material lives in this repository, and each release is approved by hand in the SignPath dashboard. The publisher name Windows shows is *SignPath Foundation*, not an individual maintainer.

Signing is **not live yet**: this repository has no `SIGNPATH_*` secrets, so a release run logs `signing skipped` and publishes unsigned artefacts (see [When the secrets are absent](#when-the-secrets-are-absent)).

### What is signed, and in what order

1. `dist/DataverseDocent/DataverseDocent.exe`, signed right after the build and **before** the pack. `vpk pack` builds the `.nupkg` from that folder, so packing first would embed an unsigned executable in a package whose hash could never cover the later signature. Signing first means the package hash covers the signed binary.
2. `dist/releases/DataverseDocent-<channel>-Setup.exe`, signed after packing and after the `Verify the pack` step. The update feed hashes the `.nupkg`, not the installer, so signing the installer afterwards leaves the feed's hashes and its delta base untouched. `SHA256SUMS.txt` is written after this signature, so the published digest covers the signed installer.

The full and delta `.nupkg` files are not signed: the feed hashes them and the in-app updater checks those hashes.

After each signature the workflow runs `signtool verify /pa /v` on the signed file and fails the release if it does not verify. The signed file replaces the unsigned one at the path the later steps read — the exe before the pack, the installer before the checksums — so no step sees the unsigned copy.

### Secrets

Every signing step is gated on these repository secrets (Settings → Secrets and variables → Actions):

| Secret | Use |
| --- | --- |
| `SIGNPATH_API_TOKEN` | Authenticates the request. Its presence is the gate for the whole signing block. |
| `SIGNPATH_ORGANIZATION_ID` | The SignPath organization that owns the project. |
| `SIGNPATH_PROJECT_SLUG` | The SignPath project for this application. |
| `SIGNPATH_SIGNING_POLICY_SLUG` | The signing policy each release is approved under. |
| `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG` | The artifact configuration that says which file inside the upload is signed. |

The first signed release waits for manual approval in the SignPath dashboard; the workflow waits up to 30 minutes for that approval before it fails.

### When the secrets are absent

A fork, a local build, or this repository today has no SignPath secrets. The workflow then:

- logs `signing skipped: SIGNPATH_API_TOKEN is not set - publishing unsigned artefacts`,
- skips both signing steps and both `signtool verify` steps,
- and otherwise runs exactly as before: same build, same pack, same draft-then-publish order, same `SHA256SUMS.txt`, same unsigned assets.

A token that is present while the project or policy is not configured fails the run at the signing step instead of skipping, so a half-configured signing setup cannot publish quietly.

### Verify a signed artefact

Use `signtool` from a Windows SDK prompt, or any PowerShell window on a machine where `signtool` is on `PATH`:

```powershell
signtool verify /pa /v .\DataverseDocent-win-Setup.exe
```

It exits 0 and prints `Successfully verified` only for a valid signature. The same check without the SDK:

```powershell
Get-AuthenticodeSignature .\DataverseDocent-win-Setup.exe | Format-List Status, SignerCertificate
```

Expect `Status` to be `Valid` and `SignerCertificate.Subject` to contain `SignPath Foundation`. Run the same commands on `DataverseDocent.exe` from the installed folder: the executable inside the package is signed too, and its Properties dialog shows a Digital Signatures tab.
