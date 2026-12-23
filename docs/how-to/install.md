---
page_type: how-to
tgdp_template: Installation guide
audience: all
---

# Install Dataverse Docent

Dataverse Docent is a Windows desktop app for curating datasets in a [Dataverse instance](../reference/glossary.md). Choose one installation method below, then [configure your instance](configure-instance.md).

## Before you begin

- Windows is recommended. A released build needs no Python installation.
- Get the release assets from [GitHub Releases](https://github.com/isaacpratt/dataverse-curation-app/releases).

## Install with Setup.exe

1. Download `DataverseDocent-win-Setup.exe` from the latest release.

2. Run `DataverseDocent-win-Setup.exe`. The install is per-user: it does not ask for administrator rights and adds Start menu and desktop shortcuts. Remove it later through **Apps & Features**.

3. On first launch, Windows SmartScreen may show **Windows protected your PC**. The current build is unsigned, so choose **More info → Run anyway** only after you have verified the download (see *Verify the download* below). Releases will be signed once the SignPath secrets are configured; until a signed release ships, Windows shows an unknown publisher.

4. Open the app and follow [configure your instance](configure-instance.md).

### Verify the download (optional)

If you want to check the installer before running it, open PowerShell in the folder that holds it and run:

```powershell
Get-FileHash -Algorithm SHA256 .\DataverseDocent-win-Setup.exe
```

Compare the hash with the line for `DataverseDocent-win-Setup.exe` in `SHA256SUMS.txt` (also from the release). Do not run the installer if they differ.

## Install the portable build

1. Download `DataverseDocent-win-Portable.zip` and `SHA256SUMS.txt` from the latest release.

2. Verify the archive. In PowerShell, run `Get-FileHash -Algorithm SHA256 .\DataverseDocent-win-Portable.zip` and compare the result with `SHA256SUMS.txt`.

3. Unzip the archive and run `DataverseDocent.exe` from the extracted folder. Nothing is installed; the app creates `config.json` in the portable folder's root (the executable's parent), as described in the [configuration reference](../reference/configuration.md).

## Run from source

To run from source you need Python 3.11+ and [uv](https://docs.astral.sh/uv/), a Python package and environment manager.

1. Clone the repository and open PowerShell in its root.

2. Create the environment and install the locked dependencies:

   ```powershell
   uv sync
   ```

3. Launch the app:

   ```powershell
   uv run python main.py
   ```

4. Open **Settings** (or press `Ctrl+,`) and [configure your instance](configure-instance.md).

## Apply updates

1. Open **Settings** (or press `Ctrl+,`), then choose **About** in the left navigation.

2. The app checks the release feed once a day. When an update is published, accept the offer to restart and apply it. You do not download an installer again.

3. If you installed the portable build, download the new release and use its extracted folder instead.
