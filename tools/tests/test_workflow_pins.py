"""Every external GitHub Action is pinned by commit SHA (ADR 0001).

Tags are mutable: anyone who can move ``v5`` can change what CI runs.
The house style (see ``gate.yml``) is ``owner/repo@<40-char SHA> # vX.Y.Z``
where the comment records the tag the SHA was taken from. This module is
the gate that keeps that true: it scans the workflows and the composite
actions and fails on any external ``uses:`` that is not pinned to a full
commit SHA. Local actions (``./...``, including reusable-workflow calls
such as ``./.github/workflows/gate.yml``) are allowed by design - they are
this repository, reviewed in the same commit. The trailing version comment
is convention, not gate: a SHA with no comment still passes.

No ``docker://`` refs exist under ``.github/`` today (verified when this
test landed). If one is ever added, the only acceptable form is
digest-pinned (``docker://image@sha256:<digest>``); a docker tag is mutable
exactly like an action tag, so it fails here too.

The logic is deliberately line-based and network-free: no YAML parsing, no
tag resolution, no looking anything up. Deterministic in, deterministic out.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)")
SHA_RE = re.compile(r"[0-9a-f]{40}")
DOCKER_DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")


def uses_refs(text: str) -> list[str]:
    """Return every ``uses:`` ref in *text*, one per matching line."""
    refs: list[str] = []
    for line in text.splitlines():
        match = USES_RE.match(line)
        if match:
            refs.append(match.group(1).strip("\"'").split("#", 1)[0])
    return refs


def is_pinned(ref: str) -> bool:
    """Return True when *ref* is local, SHA-pinned, or docker-digest-pinned."""
    if ref.startswith("./"):
        return True
    if ref.startswith("docker://"):
        return bool(DOCKER_DIGEST_RE.search(ref))
    _, at, revision = ref.rpartition("@")
    return bool(at) and bool(SHA_RE.fullmatch(revision))


def find_unpinned(text: str, source: str = "<text>") -> list[str]:
    """List ``source:line: ref`` for each external ref that is not pinned."""
    violations: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        match = USES_RE.match(line)
        if not match:
            continue
        ref = match.group(1).strip("\"'").split("#", 1)[0]
        if not is_pinned(ref):
            violations.append(f"{source}:{lineno}: {ref} is not pinned to a 40-char commit SHA")
    return violations


def workflow_files(root: Path) -> list[Path]:
    """List the workflow and composite-action files the gate scans."""
    github = root / ".github"
    files = sorted((github / "workflows").glob("*.yml"))
    files += sorted((github / "workflows").glob("*.yaml"))
    files += sorted((github / "actions").glob("*/action.yml"))
    files += sorted((github / "actions").glob("*/action.yaml"))
    return files


def scan_tree(root: Path) -> tuple[list[Path], list[str]]:
    """Scan every workflow/action file under *root*; return (files, violations)."""
    files = workflow_files(root)
    violations: list[str] = []
    for path in files:
        violations += find_unpinned(
            path.read_text(encoding="utf-8"), source=str(path.relative_to(root))
        )
    return files, violations


SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"  # actions/checkout v7.0.1
DOCKER_DIGEST = "a" * 64


@pytest.mark.parametrize(
    ("text", "pinned"),
    [
        ("      - uses: actions/checkout@v7.0.1\n", False),
        (f"      - uses: actions/checkout@{SHA} # v7.0.1\n", True),
        (f"      - uses: actions/checkout@{SHA}\n", True),
        ("      - uses: actions/checkout\n", False),
        ("      - uses: actions/checkout@3d3c42e\n", False),
        ("      - uses: ./.github/actions/python-env\n", True),
        ("    uses: ./.github/workflows/gate.yml\n", True),
        (f"        uses: owner/repo/.github/workflows/build.yml@{SHA} # v1\n", True),
        ("        uses: owner/repo/.github/workflows/build.yml@v1\n", False),
        ("        uses: docker://alpine:3.19\n", False),
        (f"        uses: docker://alpine@sha256:{DOCKER_DIGEST}\n", True),
        ("#      - uses: actions/checkout@v1 (commented out)\n", True),
        ("        run: echo 'uses: actions/checkout@v1'\n", True),
    ],
)
def test_uses_pin_classification(text: str, pinned: bool) -> None:
    """Tags, missing refs and short SHAs fail; SHAs and locals pass."""
    assert (find_unpinned(text) == []) is pinned


def test_find_unpinned_reports_source_line_and_ref() -> None:
    """A violation names its file, line and ref so the fix is obvious."""
    text = "steps:\n  - uses: actions/checkout@v4\n  - uses: ./local\n"
    violations = find_unpinned(text, source="ci.yml")
    assert len(violations) == 1
    assert violations[0].startswith("ci.yml:2:")
    assert "actions/checkout@v4" in violations[0]


def test_every_workflow_action_in_this_repo_is_sha_pinned() -> None:
    """The real tree: no unpinned external uses, and the scan is not vacuous."""
    files, violations = scan_tree(ROOT)
    assert files, "no workflow files found - the glob must not pass vacuously"
    external = [
        ref
        for path in files
        for ref in uses_refs(path.read_text(encoding="utf-8"))
        if not ref.startswith("./")
    ]
    assert external, "no external uses found - the scan must not pass vacuously"
    assert all(is_pinned(ref) for ref in external)
    assert not violations, "unpinned external uses:\n" + "\n".join(violations)
