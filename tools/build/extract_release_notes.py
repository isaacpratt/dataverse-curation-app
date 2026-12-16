"""Extract the CHANGELOG section for one version as release notes.

The release workflow needs the curated description of one version: the
``## [VERSION]`` section of CHANGELOG.md (the heading may carry a date
suffix, and the version may be given with or without a leading ``v``).
Usage:

    uv run python tools/build/extract_release_notes.py 0.2.0
    uv run python tools/build/extract_release_notes.py --tag v0.2.0-rc.2
    uv run python tools/build/extract_release_notes.py 0.2.0 --output notes.md

The version may be a positional argument or come from ``--tag``. The
changelog defaults to the repository's CHANGELOG.md; ``--changelog`` reads
another. The section is the content between the heading and the next
heading, trailing blank lines are dropped, and reference-style link
definitions are stripped. Output goes to stdout, or to ``--output``.
Exit codes: 0 the section was found and printed, 1 the version has no
section (or the section is empty), 2 usage/IO error.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

HEADING_RE = re.compile(r"^##\s*\[(?P<version>[^\]]+)\]\s*(?:-\s*(?P<date>.+))?$")
REFERENCE_LINK_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*\S+")


class ReleaseNotesError(Exception):
    """Raised when the changelog has no usable section for the version."""


def normalize_version(version: str) -> str:
    """Strip the optional leading v/V from a version or tag."""
    version = version.strip()
    if version[:1] in ("v", "V"):
        version = version[1:]
    return version


def heading_version(line: str) -> str | None:
    """Return the version of a ``## [VERSION]`` heading line, else None."""
    match = HEADING_RE.match(line)
    if match is None:
        return None
    return normalize_version(match.group("version"))


def find_section(lines: list[str], version: str) -> int | None:
    """Return the index of the ``## [VERSION]`` heading, or None."""
    target = normalize_version(version)
    for index, line in enumerate(lines):
        if not line.startswith("#"):
            continue
        found = heading_version(line)
        if found is not None and found == target:
            return index
    return None


def extract_section(lines: list[str], version: str) -> str:
    """Return the changelog section for ``version`` (heading excluded)."""
    start = find_section(lines, version)
    if start is None:
        raise ReleaseNotesError(f"no CHANGELOG section for version {version}")
    content: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("#") and not line.startswith("###"):
            break
        content.append(line)
    while content and not content[-1].strip():
        content.pop()
    content = [line for line in content if REFERENCE_LINK_RE.match(line) is None]
    body = "\n".join(content)
    if not body.strip():
        raise ReleaseNotesError(f"CHANGELOG section for version {version} is empty")
    return body + "\n"


def extract_release_notes(changelog: str, version: str) -> str:
    """Extract the section for ``version`` from the changelog text."""
    lines = changelog.splitlines()
    return extract_section(lines, version)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="extract_release_notes.py",
        description="Extract the CHANGELOG section for one version.",
    )
    parser.add_argument(
        "version",
        nargs="?",
        help="release version, e.g. 0.2.0 or 0.2.0-rc.2",
    )
    parser.add_argument(
        "--tag",
        help="release tag, e.g. v0.2.0-rc.2 (alternative to the version argument)",
    )
    parser.add_argument(
        "--changelog",
        default=None,
        help="path to CHANGELOG.md (default: the repository's CHANGELOG.md)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="write the notes to this file instead of stdout",
    )
    args = parser.parse_args(argv)

    if args.version is not None:
        version = args.version
    elif args.tag is not None:
        version = normalize_version(args.tag)
    else:
        parser.error("a version or --tag is required")
    version = normalize_version(version)

    changelog_path = pathlib.Path(args.changelog) if args.changelog else ROOT / "CHANGELOG.md"
    try:
        changelog = changelog_path.read_text(encoding="utf-8")
    except OSError as error:
        print(f"extract_release_notes: cannot read {changelog_path}: {error}", file=sys.stderr)
        return 2
    try:
        notes = extract_release_notes(changelog, version)
    except ReleaseNotesError as error:
        print(f"extract_release_notes: {error}", file=sys.stderr)
        return 1
    if args.output is not None:
        pathlib.Path(args.output).write_text(notes, encoding="utf-8")
    else:
        sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
