"""The release notes extractor: CHANGELOG section to release body."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build import extract_release_notes as extract_release_notes_module  # noqa: E402

SCRIPT = ROOT / "tools" / "build" / "extract_release_notes.py"

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- something unreleased

## [0.2.0] - 2026-11-16

### Changed

- first change

## [0.1.0] - 2026-10

### Added

- old change

[0.1.0]: https://example.com/0.1.0
"""


def extract(changelog: str, version: str) -> str:
    return extract_release_notes_module.extract_release_notes(changelog, version)


def test_extracts_the_section_for_a_version() -> None:
    notes = extract(CHANGELOG, "0.2.0")
    assert "### Changed" in notes
    assert "- first change" in notes
    assert "old change" not in notes
    assert "[0.1.0]:" not in notes


def test_the_version_may_carry_a_v_prefix() -> None:
    assert extract(CHANGELOG, "v0.2.0") == extract(CHANGELOG, "0.2.0")


def test_a_missing_version_raises() -> None:
    with pytest.raises(extract_release_notes_module.ReleaseNotesError) as error:
        extract(CHANGELOG, "9.9.9")
    assert "9.9.9" in str(error.value)


def test_an_empty_section_raises() -> None:
    changelog = "# Changelog\n\n## [1.0.0] - 2026-01-01\n\n## [0.9.0] - 2026-01-01\n"
    with pytest.raises(extract_release_notes_module.ReleaseNotesError) as error:
        extract(changelog, "1.0.0")
    assert "empty" in str(error.value)


def test_crlf_changelogs_are_handled() -> None:
    crlf = CHANGELOG.replace("\n", "\r\n")
    notes = extract(crlf, "0.2.0")
    assert "- first change" in notes


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
    )


def test_cli_extracts_for_a_tag(tmp_path: Path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    result = run_script("--tag", "v0.2.0", "--changelog", str(changelog))
    assert result.returncode == 0, result.stderr
    assert "- first change" in result.stdout


def test_cli_reports_a_missing_version() -> None:
    result = run_script("--tag", "9.9.9")
    assert result.returncode == 1
    assert "no CHANGELOG section for version 9.9.9" in result.stderr


def test_cli_writes_to_an_output_file(tmp_path: Path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    output = tmp_path / "notes.md"
    result = run_script("0.2.0", "--changelog", str(changelog), "--output", str(output))
    assert result.returncode == 0, result.stderr
    assert "- first change" in output.read_text(encoding="utf-8")
