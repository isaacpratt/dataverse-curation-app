"""The commit message checker: single-message mode and range mode."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build import check_commit_msg  # noqa: E402

SCRIPT = ROOT / "tools" / "build" / "check_commit_msg.py"


def test_a_conventional_subject_has_no_problems() -> None:
    assert check_commit_msg.check_message("fix(ui): handle retries (dv-ct1u)") == []


def test_a_subject_without_a_type_fails() -> None:
    assert check_commit_msg.check_message("handle retries")


def test_an_unknown_scope_fails() -> None:
    assert check_commit_msg.check_message("fix(ui2): x")


def test_a_subject_longer_than_72_characters_fails() -> None:
    subject = "fix(ui): " + "x" * 70
    problems = check_commit_msg.check_message(subject)
    assert any("max is 72" in problem for problem in problems)


def test_a_malformed_bead_id_fails() -> None:
    assert check_commit_msg.check_message("fix(ui): x (dv-BAD)")


def test_a_bead_id_in_the_body_passes() -> None:
    assert check_commit_msg.check_message("fix(ui): x\n\ndv-ct1u") == []


def test_an_empty_message_fails() -> None:
    assert check_commit_msg.check_message("")


def test_a_missing_colon_fails() -> None:
    assert check_commit_msg.check_message("fix ui x")


def test_the_bang_and_the_scope_are_optional() -> None:
    assert check_commit_msg.check_message("feat!: drop the legacy parser") == []
    assert check_commit_msg.check_message("docs: note the gate") == []
    assert check_commit_msg.check_message("chore(deps): refresh the lock") == []


def test_a_wrong_type_word_fails() -> None:
    assert check_commit_msg.check_message("wibble(ui): x")


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    (repo / "file.txt").write_text("one\n", encoding="utf-8")
    git(repo, "add", "file.txt")
    git(repo, "commit", "-q", "-m", "chore: base")
    base = git(repo, "rev-parse", "HEAD")
    return repo, base, base


def run_script(
    *args: str, stdin: str | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        input=stdin,
        cwd=cwd,
    )


def test_range_reports_offending_commits(tmp_path: Path) -> None:
    repo, base, _ = make_repo(tmp_path)
    (repo / "file.txt").write_text("two\n", encoding="utf-8")
    git(repo, "add", "file.txt")
    git(repo, "commit", "-q", "-m", "not conventional")
    head = git(repo, "rev-parse", "HEAD")
    result = run_script("--range", f"{base}..{head}", cwd=repo)
    assert result.returncode == 1
    assert "not conventional" in result.stderr


def test_range_passes_when_every_commit_conventional(tmp_path: Path) -> None:
    repo, base, _ = make_repo(tmp_path)
    (repo / "file.txt").write_text("two\n", encoding="utf-8")
    git(repo, "add", "file.txt")
    git(repo, "commit", "-q", "-m", "fix(ui): add a second line (dv-v4rh)")
    head = git(repo, "rev-parse", "HEAD")
    result = run_script("--range", f"{base}..{head}", cwd=repo)
    assert result.returncode == 0, result.stderr
    assert "no violations" in result.stdout


def test_range_skips_revert_commits(tmp_path: Path) -> None:
    repo, base, _ = make_repo(tmp_path)
    (repo / "file.txt").write_text("two\n", encoding="utf-8")
    git(repo, "add", "file.txt")
    git(repo, "commit", "-q", "-m", "fix(ui): add a second line (dv-v4rh)")
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "revert", "--no-edit", sha)
    head = git(repo, "rev-parse", "HEAD")
    result = run_script("--range", f"{base}..{head}", cwd=repo)
    assert result.returncode == 0, result.stderr


def test_range_skips_merge_commits(tmp_path: Path) -> None:
    repo, base, _ = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "side")
    (repo / "side.txt").write_text("side\n", encoding="utf-8")
    git(repo, "add", "side.txt")
    git(repo, "commit", "-q", "-m", "fix(ui): side work (dv-v4rh)")
    git(repo, "checkout", "-q", "-")
    git(repo, "merge", "--no-ff", "-q", "-m", "merge side", "side")
    result = run_script("--range", f"{base}..HEAD", cwd=repo)
    assert result.returncode == 0, result.stderr


def test_cli_accepts_a_message_argument() -> None:
    result = run_script("fix(ui): add the checker (dv-v4rh)")
    assert result.returncode == 0
    assert "ok: fix(ui): add the checker (dv-v4rh)" in result.stdout


def test_cli_reports_a_bad_subject() -> None:
    result = run_script("not conventional")
    assert result.returncode == 1
    assert "subject must be" in result.stderr


def test_cli_reads_the_message_from_stdin() -> None:
    result = run_script(stdin="docs: note the gate\n")
    assert result.returncode == 0
    assert "ok: docs: note the gate" in result.stdout
