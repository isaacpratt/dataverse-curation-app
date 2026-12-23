"""Check commit subjects against this repo's Conventional Commits vocabulary.

The repo pins the vocabulary (no commitizen/git-cliff/release-please): the
subject must be ``<type>(<scope>)!: <description>`` where the type is one of
feat, fix, docs, refactor, test, chore, ci, build, perf, style, revert and
the optional scope is one of ui, dataset, response, dashboard, client,
engine, build, ci, docs, test, beads, deps, probes, tools. The description
is 1-72 characters. The body may carry bead ids (``dv-[a-z0-9.]+``).

Usage:

    uv run python tools/build/check_commit_msg.py "fix(ui): retries (dv-ct1u)"
    uv run python tools/build/check_commit_msg.py            # message on stdin
    uv run python tools/build/check_commit_msg.py --range base..head

With no argument the message is read from stdin. An argument that is a path
to an existing file (the pre-commit commit-msg hook passes the message file)
is read as the message. In range mode merge commits and revert commits are
exempt; every other commit's full message is checked. Exit codes: 0 the
message passes, 1 a violation, 2 usage/IO error.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys

TYPES = (
    "feat",
    "fix",
    "docs",
    "refactor",
    "test",
    "chore",
    "ci",
    "build",
    "perf",
    "style",
    "revert",
)
SCOPES = (
    "ui",
    "dataset",
    "response",
    "dashboard",
    "client",
    "engine",
    "build",
    "ci",
    "docs",
    "test",
    "beads",
    "deps",
    "probes",
    "tools",
)
MAX_SUBJECT = 72
BEAD_ID_RE = re.compile(r"dv-[a-z0-9.]+")
BEAD_TOKEN_RE = re.compile(r"\bdv-[A-Za-z0-9_.-]*")
SUBJECT_RE = re.compile(
    r"^(?P<type>" + "|".join(TYPES) + r")"
    r"(?:\((?P<scope>" + "|".join(SCOPES) + r")\))?"
    r"(?P<bang>!)?: (?P<desc>.+)$"
)


class UsageError(Exception):
    """Raised for a bad command line or an unusable git range."""


def subject_problems(subject: str) -> list[str]:
    """Return the subject violations for one commit subject line."""
    if SUBJECT_RE.match(subject) is None:
        return [
            "subject must be '<type>(<scope>)!: <description>' with type in "
            + "|".join(TYPES)
            + " and optional scope in "
            + "|".join(SCOPES)
            + f"; got {subject!r}"
        ]
    problems: list[str] = []
    if len(subject) > MAX_SUBJECT:
        problems.append(f"subject is {len(subject)} characters, max is {MAX_SUBJECT}")
    return problems


def bead_problems(message: str) -> list[str]:
    """Return violations for malformed dv-... bead id tokens in a message."""
    problems: list[str] = []
    for match in BEAD_TOKEN_RE.finditer(message):
        token = match.group(0)
        if BEAD_ID_RE.fullmatch(token) is None:
            problems.append(f"malformed bead id {token!r} (expected dv-[a-z0-9.]+)")
    return problems


def check_message(message: str) -> list[str]:
    """Check one full commit message (subject line plus body)."""
    if not message.strip():
        return ["commit message is empty"]
    subject = message.split("\n", 1)[0].strip()
    problems = subject_problems(subject)
    problems.extend(bead_problems(message))
    return problems


def range_problems(spec: str) -> list[str]:
    """Check every commit in ``base..head``; merge and revert commits are exempt."""
    base, sep, head = spec.partition("..")
    if not sep or not base or not head:
        raise UsageError(f"bad range {spec!r}: expected base..head")
    proc = subprocess.run(
        ["git", "log", "--format=%H%x1f%P%x1f%B%x1e", f"{base}..{head}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise UsageError(f"git log failed for {spec}: {proc.stderr.strip()}")
    problems: list[str] = []
    for record in proc.stdout.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f", 2)
        if len(parts) != 3:
            continue
        sha, parents, message = parts
        if len(parents.split()) > 1:
            continue  # merge commit: exempt
        subject = message.split("\n", 1)[0].strip()
        if subject.startswith("Revert"):
            continue  # revert commit: exempt
        for problem in check_message(message):
            problems.append(f"{sha}: {problem}")
    return problems


def read_message(argument: str) -> str:
    """Read a commit message from a file path, or treat the argument as text."""
    path = pathlib.Path(argument)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return argument


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_commit_msg.py",
        description="Check commit subjects against the repo's Conventional Commits vocabulary.",
    )
    parser.add_argument(
        "message",
        nargs="?",
        help="commit message, or a path to the file holding it; read stdin when omitted",
    )
    parser.add_argument(
        "--range",
        metavar="BASE..HEAD",
        help="check the commits in this git range (merge and revert commits are exempt)",
    )
    args = parser.parse_args(argv)

    if args.range is not None:
        try:
            problems = range_problems(args.range)
        except UsageError as error:
            print(f"check_commit_msg: {error}", file=sys.stderr)
            return 2
        if problems:
            for problem in problems:
                print(f"check_commit_msg: {problem}", file=sys.stderr)
            return 1
        print(f"check_commit_msg: range {args.range} has no violations")
        return 0

    message = read_message(args.message) if args.message is not None else sys.stdin.read()
    problems = check_message(message)
    if problems:
        for problem in problems:
            print(f"check_commit_msg: {problem}", file=sys.stderr)
        return 1
    subject = message.split("\n", 1)[0].strip()
    print(f"check_commit_msg: ok: {subject}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
